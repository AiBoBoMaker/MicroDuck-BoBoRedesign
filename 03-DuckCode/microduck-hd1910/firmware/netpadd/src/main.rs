//! `netpadd` — a gamepad over UDP, as an intent client.

mod map;
mod receiver;
mod robotd;

use std::path::PathBuf;
use std::time::{Duration, Instant};

use clap::Parser;
use duck_ipc_proto as proto;
use pad_map::wire::{Status, Verdict};
use pad_map::{HEARTBEAT, udp_selected};
use receiver::{Accept, Receiver, Step, Timing};

use crate::map::Mapper;

#[derive(Parser, Debug)]
#[command(
    name = "netpadd",
    about = "Drive the robot from gamepad state sent over UDP",
    version
)]
struct Args {
    #[arg(long, default_value = "/run/robotd.sock")]
    socket: PathBuf,
    #[arg(long, default_value = robotd_params::DEFAULT_PATH)]
    config: PathBuf,
    #[arg(long)]
    should_run: bool,
}

fn main() -> std::process::ExitCode {
    let args = Args::parse();
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| tracing_subscriber::EnvFilter::new("info")),
        )
        .with_writer(std::io::stderr)
        .init();

    if args.should_run {
        return if udp_selected(&args.config) {
            std::process::ExitCode::SUCCESS
        } else {
            std::process::ExitCode::from(1)
        };
    }

    duck_ipc_proto::log_startup_identity!("netpadd");

    let params = match robotd_params::Params::load(&args.config, false) {
        Ok(p) => p,
        Err(e) => {
            tracing::error!(error = %e, "cannot read the config");
            return std::process::ExitCode::FAILURE;
        }
    };
    let runtime = match tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
    {
        Ok(r) => r,
        Err(e) => {
            tracing::error!(error = %e, "no runtime");
            return std::process::ExitCode::FAILURE;
        }
    };
    runtime.block_on(serve(args, params))
}

fn answered(call: &proto::Call) -> bool {
    matches!(
        call,
        proto::Call::RobotInit
            | proto::Call::RobotEnable(_)
            | proto::Call::RobotVoice
            | proto::Call::RobotRelax
            | proto::Call::RobotShutdown
            | proto::Call::RobotRebootMotors(_)
            | proto::Call::RobotSetMode(_)
    )
}

async fn serve(args: Args, params: robotd_params::Params) -> std::process::ExitCode {
    let np = params.netpad.clone();
    let min_interval = Duration::from_secs_f64(1.0 / f64::from(np.max_hz));
    let mut robot = match robotd::Robotd::connect(&args.socket, min_interval).await {
        Ok(r) => r,
        Err(e) => {
            tracing::error!(error = %e, socket = %args.socket.display(), "cannot reach robotd");
            return std::process::ExitCode::FAILURE;
        }
    };
    let socket = match tokio::net::UdpSocket::bind(("0.0.0.0", np.port)).await {
        Ok(s) => s,
        Err(e) => {
            tracing::error!(error = %e, port = np.port, "cannot bind the pad port");
            return std::process::ExitCode::FAILURE;
        }
    };
    let mode = match robot.ask_mode().await {
        Ok(mode) => mode.unwrap_or_default(),
        Err(e) => {
            tracing::error!(error = %e, "mode request failed");
            return std::process::ExitCode::FAILURE;
        }
    };
    let roller = mode.mode == "roller";
    let roller_spin = mode.roller_action.as_deref() == Some("spin");
    let mut mapper = Mapper::new(roller, roller_spin, params.pad.clone());
    tracing::warn!(
        port = np.port,
        max_hz = np.max_hz,
        stale_ms = np.stale_ms,
        timeout_ms = np.timeout_ms,
        roller,
        "listening for a pad over UDP"
    );

    let mut rx = Receiver::new(Timing {
        min_interval,
        stale: Duration::from_millis(np.stale_ms),
        timeout: Duration::from_millis(np.timeout_ms),
        fallback: HEARTBEAT,
    });
    let mut buf = [0u8; 512];
    let mut housekeeping = Instant::now() + pad_map::BINDINGS_POLL;
    let mut config_at = std::fs::metadata(&args.config)
        .ok()
        .and_then(|m| m.modified().ok());
    let mut accepted = 0u32;
    let mut stale = 0u32;
    let mut malformed = 0u32;

    loop {
        let wake = rx
            .deadline()
            .map_or(housekeeping, |d| d.min(housekeeping));
        let wait = wake.saturating_duration_since(Instant::now());
        let recv = tokio::time::timeout(wait, socket.recv_from(&mut buf)).await;
        let now = Instant::now();
        if now >= housekeeping {
            housekeeping = now + pad_map::BINDINGS_POLL;
            let stamp = std::fs::metadata(&args.config)
                .ok()
                .and_then(|m| m.modified().ok());
            if stamp != config_at {
                config_at = stamp;
                if let Ok(p) = robotd_params::Params::load(&args.config, false) {
                    mapper.bindings = p.pad;
                    tracing::warn!("button bindings reloaded");
                }
            }
        }
        if let Ok(Ok((n, from))) = recv {
            let verdict = match rx.on_datagram(now, from, &buf[..n]) {
                Accept::Connected => {
                    tracing::warn!(%from, "UDP pad connected — driving");
                    accepted = accepted.wrapping_add(1);
                    Verdict::Driving
                }
                Accept::Taken => {
                    accepted = accepted.wrapping_add(1);
                    Verdict::Driving
                }
                Accept::Stale | Accept::Late => {
                    stale = stale.wrapping_add(1);
                    Verdict::Driving
                }
                Accept::OtherPeer => Verdict::Busy,
                Accept::Malformed(_) => {
                    malformed = malformed.wrapping_add(1);
                    Verdict::Busy
                }
            };
            let status = Status {
                verdict,
                seq: pad_map::wire::Packet::decode(&buf[..n])
                    .map(|p| p.seq)
                    .unwrap_or(0),
                accepted,
                stale,
                malformed,
            };
            let _ = socket.send_to(&status.encode(), from).await;
            if rx.reserved_bits_seen() != 0 {
                tracing::debug!(bits = rx.reserved_bits_seen(), "unknown pad button bits");
            }
        }
        match rx.poll(now) {
            Step::Tick(frame) => {
                let mut calls = mapper.tick(&frame, now);
                if rx.sender_sounds() {
                    calls.retain(|c| !matches!(c, proto::Call::RobotSound(_)));
                }
                if let Err(e) = dispatch(&mut robot, &mut mapper, &calls).await {
                    tracing::error!(error = %e, "robotd write failed");
                    return std::process::ExitCode::FAILURE;
                }
            }
            Step::Still => {
                if let Err(e) = dispatch(&mut robot, &mut mapper, &map::still_calls()).await {
                    tracing::error!(error = %e, "robotd write failed");
                    return std::process::ExitCode::FAILURE;
                }
            }
            Step::Gone => {
                tracing::warn!("UDP pad gone — sending nothing; robotd's deadman holds the robot");
                mapper.reset();
            }
            Step::Idle => {}
        }
    }
}

async fn dispatch(
    robot: &mut robotd::Robotd,
    mapper: &mut Mapper,
    calls: &[proto::Call],
) -> std::io::Result<()> {
    for call in calls {
        if answered(call) {
            let answer = robot.request(call).await?;
            if matches!(call, proto::Call::RobotInit)
                && answer
                    .as_ref()
                    .and_then(|a| a.result_as::<proto::IntentResult>().ok())
                    .is_some_and(|r| r.accepted)
            {
                mapper.note_init_ok();
            }
            if let proto::Call::RobotSetMode(p) = call
                && answer
                    .as_ref()
                    .and_then(|a| a.result_as::<proto::IntentResult>().ok())
                    .is_some_and(|r| r.accepted)
            {
                mapper.note_mode(&p.mode, p.mode == "roller_spin");
            }
        } else {
            robot.notify(call).await?;
        }
    }
    Ok(())
}
