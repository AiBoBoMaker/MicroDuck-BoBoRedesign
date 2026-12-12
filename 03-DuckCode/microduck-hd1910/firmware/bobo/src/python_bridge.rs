//! R3 / Guide still lands in `robotd`; the call itself is py-xiaozhi (`xiaozhi-bobotd`).
//!
//! This process only: (1) forwards the button to `/run/xiaozhi-bobotd.sock`,
//! (2) mirrors `/run/xiaozhi-bobotd/status.json` into the same atomics the console
//! and head-expression loop already read, (3) yields the exclusive AIC3104 to
//! Python while a call is up (`duckmix-capture` stop/start).

use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU8, Ordering};
use std::sync::Arc;
use std::time::Duration;

#[cfg(unix)]
use tokio::io::AsyncWriteExt;
use tokio::time::timeout;

use crate::expression::{parse_emotion, Emotion};
use crate::keywords::{match_keyword, KeywordRule};
use crate::machine::Phase;

const SYSTEMCTL_TIMEOUT: Duration = Duration::from_secs(10);
const SOCK: &str = "/run/xiaozhi-bobotd/control.sock";
const STATUS: &str = "/run/xiaozhi-bobotd/status.json";

pub struct SessionConfig {
    pub enabled: bool,
    pub url: String,
    pub token: String,
    pub client_id_path: String,
    pub capture_device: String,
    pub playback_device: String,
    pub keywords: Vec<KeywordRule>,
}

pub fn phase_code(phase: &AtomicU8) -> u8 {
    phase.load(Ordering::Relaxed)
}

pub async fn run(
    mut toggles: tokio::sync::mpsc::Receiver<()>,
    speaker: Arc<AtomicBool>,
    talking: Arc<AtomicBool>,
    mouth_open: Arc<AtomicU32>,
    phase: Arc<AtomicU8>,
    emotion: Arc<AtomicU8>,
    expression_seed: Arc<AtomicU32>,
    keyword_tx: tokio::sync::mpsc::Sender<String>,
    keywords_live: Arc<std::sync::RwLock<Vec<KeywordRule>>>,
    cfg: SessionConfig,
) {
    tracing::warn!(
        sock = SOCK,
        "语音对话改由 py-xiaozhi（xiaozhi-bobotd）；R3 / 菜单键仍经 robotd 切换"
    );
    let opi = uses_opi_pipeline(&cfg.capture_device);
    let mut last_stt_seq = 0u64;
    let mut duckmix_held = false;
    let mut call_was_active = false;
    let mut tick = tokio::time::interval(Duration::from_millis(200));
    loop {
        tokio::select! {
            biased;
            msg = toggles.recv() => {
                if msg.is_none() {
                    if duckmix_held && opi {
                        systemctl_duckmix("start").await;
                    }
                    return;
                }
                if !cfg.enabled {
                    tracing::warn!("语音对话已在配置里关闭");
                    continue;
                }
                if cfg.url.trim().is_empty() {
                    tracing::warn!("还没有配置 [bobo] url，右摇杆和菜单键暂时不能通话");
                    continue;
                }
                if opi && !duckmix_held {
                    systemctl_duckmix("stop").await;
                    duckmix_held = true;
                }
                if let Err(error) = send_toggle().await {
                    tracing::warn!(%error, "xiaozhi-bobotd 没接到按键（服务在跑吗？）");
                    if duckmix_held && opi {
                        systemctl_duckmix("start").await;
                        duckmix_held = false;
                    }
                }
            }
            _ = tick.tick() => {
                let Some(status) = read_status() else { continue };
                apply_status(
                    &status,
                    &speaker,
                    &talking,
                    &mouth_open,
                    &phase,
                    &emotion,
                    &expression_seed,
                    &keyword_tx,
                    &keywords_live,
                    &mut last_stt_seq,
                );
                let active = speaker.load(Ordering::Relaxed);
                if opi && duckmix_held && call_was_active && !active {
                    systemctl_duckmix("start").await;
                    duckmix_held = false;
                }
                call_was_active = active;
            }
        }
    }
}

struct Status {
    phase: Phase,
    call_active: bool,
    talking: bool,
    emotion: Emotion,
    stt: String,
    stt_seq: u64,
    /// Playback meter 0..=1000. Absent when this bobotd does not publish one.
    mouth: Option<u32>,
}

fn read_status() -> Option<Status> {
    let raw = std::fs::read_to_string(STATUS).ok()?;
    let value: serde_json::Value = serde_json::from_str(&raw).ok()?;
    let phase = match value.get("phase").and_then(|v| v.as_str()).unwrap_or("idle") {
        "connecting" => Phase::Connecting,
        "listening" => Phase::Listening,
        "speaking" => Phase::Speaking,
        _ => Phase::Idle,
    };
    Some(Status {
        phase,
        call_active: value.get("call_active").and_then(|v| v.as_bool()).unwrap_or(false),
        talking: value.get("talking").and_then(|v| v.as_bool()).unwrap_or(false),
        emotion: parse_emotion(value.get("emotion").and_then(|v| v.as_str()).unwrap_or("")),
        stt: value
            .get("stt")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_owned(),
        stt_seq: value.get("stt_seq").and_then(|v| v.as_u64()).unwrap_or(0),
        mouth: value.get("mouth").and_then(|v| v.as_u64()).map(|n| n.min(1000) as u32),
    })
}

fn apply_status(
    status: &Status,
    speaker: &AtomicBool,
    talking: &AtomicBool,
    mouth_open: &AtomicU32,
    phase: &AtomicU8,
    emotion: &AtomicU8,
    expression_seed: &AtomicU32,
    keyword_tx: &tokio::sync::mpsc::Sender<String>,
    keywords_live: &Arc<std::sync::RwLock<Vec<KeywordRule>>>,
    last_stt_seq: &mut u64,
) {
    speaker.store(status.call_active, Ordering::Relaxed);
    talking.store(status.talking, Ordering::Relaxed);
    phase.store(status.phase.code(), Ordering::Relaxed);
    let next_emotion = status.emotion.code();
    if emotion.swap(next_emotion, Ordering::Relaxed) != next_emotion {
        expression_seed.store(
            expression_seed.load(Ordering::Relaxed).wrapping_add(1),
            Ordering::Relaxed,
        );
    }
    if !status.talking {
        mouth_open.store(0, Ordering::Relaxed);
    } else if let Some(level) = status.mouth {
        mouth_open.store(level, Ordering::Relaxed);
    } else {
        // No meter in this status file. The control loop treats MAX as "flap anyway".
        mouth_open.store(u32::MAX, Ordering::Relaxed);
    }
    if status.stt_seq != 0 && status.stt_seq != *last_stt_seq {
        *last_stt_seq = status.stt_seq;
        if !status.stt.is_empty() {
            tracing::info!(text = %status.stt, "语音识别");
            let rules = keywords_live.read().ok().map(|g| g.clone()).unwrap_or_default();
            if let Some(hit) = match_keyword(&status.stt, &rules) {
                tracing::info!(keyword = %hit.needle, action = %hit.action, "关键词命中");
                let _ = keyword_tx.try_send(hit.action.clone());
            }
        }
    }
}

#[cfg(unix)]
async fn send_toggle() -> Result<(), String> {
    let mut stream = tokio::net::UnixStream::connect(SOCK)
        .await
        .map_err(|error| format!("连不上 {SOCK}: {error}"))?;
    stream
        .write_all(b"toggle\n")
        .await
        .map_err(|error| format!("写按键失败: {error}"))?;
    let _ = stream.shutdown().await;
    Ok(())
}

#[cfg(not(unix))]
async fn send_toggle() -> Result<(), String> {
    Err("xiaozhi-bobotd 只在鸭子 Linux 上运行".to_owned())
}

fn uses_opi_pipeline(capture_device: &str) -> bool {
    let d = capture_device.trim();
    d == "duckmix_cap" || d == "opi_aic3104"
}

async fn systemctl_duckmix(action: &'static str) {
    tracing::warn!(%action, "通话切换 duckmix-capture");
    let hand_off = tokio::task::spawn_blocking(move || systemctl_duckmix_blocking(action));
    match timeout(SYSTEMCTL_TIMEOUT, hand_off).await {
        Ok(Ok(())) => {}
        Ok(Err(error)) => tracing::warn!(%action, %error, "duckmix 切换线程失败"),
        Err(_) => tracing::warn!(
            %action,
            timeout_s = SYSTEMCTL_TIMEOUT.as_secs(),
            "duckmix 切换超时，语音流程继续"
        ),
    }
}

fn systemctl_duckmix_blocking(action: &'static str) {
    if action == "stop" {
        let _ = std::process::Command::new("timeout")
            .args(["3s", "systemctl", "stop", "duckmix-capture"])
            .status();
        if duckmix_is_active() {
            tracing::warn!("duckmix-capture 仍在跑，SIGKILL 后再 stop（防止 Restart=always）");
            let _ = std::process::Command::new("systemctl")
                .args(["kill", "-s", "SIGKILL", "duckmix-capture"])
                .status();
            let _ = std::process::Command::new("timeout")
                .args(["2s", "systemctl", "stop", "duckmix-capture"])
                .status();
            let _ = std::process::Command::new("systemctl")
                .args(["reset-failed", "duckmix-capture"])
                .status();
        }
        return;
    }
    let _ = std::process::Command::new("timeout")
        .args(["3s", "systemctl", action, "duckmix-capture"])
        .status();
}

fn duckmix_is_active() -> bool {
    std::process::Command::new("systemctl")
        .args(["is-active", "--quiet", "duckmix-capture"])
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}
