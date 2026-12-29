//! BoBo `padd` mapping, driven by a UDP pad frame instead of gilrs.

use std::time::{Duration, Instant};

use duck_ipc_proto as proto;
use pad_map::{Buttons, PadFrame, SOUND_THRESHOLD};
use robotd_params::PadParams;

const SHUTDOWN_HOLD: Duration = Duration::from_secs(2);
const MODE_HOLD: Duration = Duration::from_secs(3);
const ROLLER_ACTION_HOLD: Duration = Duration::from_secs(2);
const BODY_MAX_Z_UP: f64 = 0.010;
const BODY_MAX_Z_DOWN: f64 = 0.025;
const BODY_MAX_ANGLE: f64 = 0.2618;
const ROLLER_PUSH: f64 = 0.6;
const ROLLER_BRAKE: f64 = 0.5;
const ROLLER_YAW: f64 = 0.3;
const DEADZONE: f64 = 0.1;
const MAX_LINEAR: f64 = 0.3;
const MAX_LINEAR_BACK: f64 = 0.3;
const MAX_ANGULAR: f64 = 1.5;
const MAX_HEAD: f64 = 2.5;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Mode {
    Drive,
    Head,
    BodyPose,
}

pub struct Mapper {
    pub bindings: PadParams,
    mode: Mode,
    up: bool,
    roller: bool,
    roller_spin: bool,
    select_since: Option<Instant>,
    shutdown_sent: bool,
    dpad_up_since: Option<Instant>,
    mode_switch_sent: bool,
    dpad_left_since: Option<Instant>,
    roller_action_sent: bool,
    prev_rt: f64,
    prev_lt: f64,
}

impl Mapper {
    pub fn new(roller: bool, roller_spin: bool, bindings: PadParams) -> Self {
        Self {
            bindings,
            mode: Mode::Drive,
            up: false,
            roller,
            roller_spin,
            select_since: None,
            shutdown_sent: false,
            dpad_up_since: None,
            mode_switch_sent: false,
            dpad_left_since: None,
            roller_action_sent: false,
            prev_rt: 0.0,
            prev_lt: 0.0,
        }
    }

    pub fn reset(&mut self) {
        self.mode = Mode::Drive;
        self.select_since = None;
        self.shutdown_sent = false;
        self.dpad_up_since = None;
        self.mode_switch_sent = false;
        self.dpad_left_since = None;
        self.roller_action_sent = false;
        self.prev_rt = 0.0;
        self.prev_lt = 0.0;
    }

    pub fn tick(&mut self, frame: &PadFrame, now: Instant) -> Vec<proto::Call> {
        let mut out = Vec::new();
        let dz = |v: f64| if v.abs() < DEADZONE { 0.0 } else { v };
        let lx = dz(frame.left_x);
        let ly = dz(frame.left_y);
        let rx = dz(frame.right_x);
        let ry = dz(frame.right_y);

        if frame.pressed.contains(Buttons::Y) {
            self.mode = if self.mode == Mode::Head {
                Mode::Drive
            } else {
                Mode::Head
            };
        }
        if frame.pressed.contains(Buttons::B) {
            let leaving = self.mode == Mode::BodyPose;
            self.mode = if leaving { Mode::Drive } else { Mode::BodyPose };
            if leaving {
                out.push(proto::Call::RobotPose(proto::PoseParams {
                    active: false,
                    ..Default::default()
                }));
            }
        }
        if frame.pressed.contains(Buttons::START) {
            if !self.up {
                out.push(proto::Call::RobotInit);
            } else {
                out.push(proto::Call::RobotEnable(proto::EnableParams {
                    on: false,
                    toggle: true,
                }));
            }
        }
        if frame.pressed.contains(Buttons::R3) || frame.pressed.contains(Buttons::HOME) {
            out.push(proto::Call::RobotVoice);
        }
        if self.bindings.dpad_right.is_empty() && frame.pressed.contains(Buttons::RIGHT) {
            self.up = false;
            out.push(proto::Call::RobotRebootMotors(
                proto::RebootMotorsParams::default(),
            ));
        }

        for (bit, name) in [
            (Buttons::A, "a"),
            (Buttons::X, "x"),
            (Buttons::LB, "lb"),
            (Buttons::RB, "rb"),
            (Buttons::UP, "dpad_up"),
            (Buttons::DOWN, "dpad_down"),
            (Buttons::LEFT, "dpad_left"),
            (Buttons::RIGHT, "dpad_right"),
        ] {
            if frame.pressed.contains(bit) {
                let skill = self.bindings.skill(name).unwrap_or_default();
                if !skill.is_empty() {
                    out.push(proto::Call::RobotDo(proto::DoParams {
                        skill: skill.to_owned(),
                    }));
                }
            }
        }
        let held_x = self.bindings.skill("x").unwrap_or_default();
        if frame.held.contains(Buttons::X) && !frame.pressed.contains(Buttons::X) && held_x == "roulade"
        {
            out.push(proto::Call::RobotDo(proto::DoParams {
                skill: held_x.to_owned(),
            }));
        }

        let select_down = frame.held.contains(Buttons::SELECT);
        if select_down {
            let since = *self.select_since.get_or_insert(now);
            if now.duration_since(since) >= SHUTDOWN_HOLD && !self.shutdown_sent {
                self.shutdown_sent = true;
                self.up = false;
                out.push(proto::Call::RobotShutdown);
            }
        } else if frame.released.contains(Buttons::SELECT) {
            let was_shutdown = self.shutdown_sent;
            self.select_since = None;
            self.shutdown_sent = false;
            if !was_shutdown {
                self.up = false;
                out.push(proto::Call::RobotRelax);
            }
        } else {
            self.select_since = None;
            self.shutdown_sent = false;
        }

        if self.bindings.dpad_up.is_empty() && frame.held.contains(Buttons::UP) {
            let since = *self.dpad_up_since.get_or_insert(now);
            if now.duration_since(since) >= MODE_HOLD && !self.mode_switch_sent {
                self.mode_switch_sent = true;
                let target = if self.roller { "walk" } else { "roller" };
                out.push(proto::Call::RobotSetMode(proto::SetModeParams {
                    mode: target.to_owned(),
                }));
            }
        } else {
            self.dpad_up_since = None;
            self.mode_switch_sent = false;
        }

        if self.bindings.dpad_left.is_empty() && self.roller && frame.held.contains(Buttons::LEFT) {
            let since = *self.dpad_left_since.get_or_insert(now);
            if now.duration_since(since) >= ROLLER_ACTION_HOLD && !self.roller_action_sent {
                self.roller_action_sent = true;
                let requested = if self.roller_spin {
                    "roller_crouch"
                } else {
                    "roller_spin"
                };
                out.push(proto::Call::RobotSetMode(proto::SetModeParams {
                    mode: requested.to_owned(),
                }));
            }
        } else {
            self.dpad_left_since = None;
            self.roller_action_sent = false;
        }

        let mouth = frame.rt.max(frame.lt);
        out.push(proto::Call::RobotMouth(proto::MouthParams { open: mouth }));
        if self.prev_rt < SOUND_THRESHOLD && frame.rt >= SOUND_THRESHOLD {
            out.push(proto::Call::RobotSound(proto::SoundParams {
                tag: proto::SoundTag::Chirp,
                hold: None,
            }));
        }
        if frame.lt >= SOUND_THRESHOLD {
            out.push(proto::Call::RobotSound(proto::SoundParams {
                tag: proto::SoundTag::Wheee,
                hold: Some(true),
            }));
        } else if self.prev_lt >= SOUND_THRESHOLD {
            out.push(proto::Call::RobotSound(proto::SoundParams {
                tag: proto::SoundTag::Wheee,
                hold: Some(false),
            }));
        }
        self.prev_rt = frame.rt;
        self.prev_lt = frame.lt;

        match self.mode {
            Mode::Drive if self.roller => out.push(proto::Call::RobotMove(proto::MoveParams {
                vx: ly * if ly >= 0.0 { ROLLER_PUSH } else { ROLLER_BRAKE },
                vy: 0.0,
                vyaw: -rx * ROLLER_YAW,
            })),
            Mode::Drive => out.push(proto::Call::RobotMove(proto::MoveParams {
                vx: ly * if ly >= 0.0 { MAX_LINEAR } else { MAX_LINEAR_BACK },
                vy: -lx * MAX_LINEAR,
                vyaw: -rx * MAX_ANGULAR,
            })),
            Mode::Head => {
                out.push(proto::Call::RobotMove(proto::MoveParams::default()));
                out.push(proto::Call::RobotHead(proto::HeadParams {
                    neck_pitch: ry * MAX_HEAD,
                    head_pitch: -ly * MAX_HEAD,
                    head_yaw: -lx * MAX_HEAD,
                    head_roll: rx * MAX_HEAD,
                }));
            }
            Mode::BodyPose => {
                out.push(proto::Call::RobotMove(proto::MoveParams::default()));
                out.push(proto::Call::RobotPose(proto::PoseParams {
                    z: ly * if ly >= 0.0 { BODY_MAX_Z_UP } else { BODY_MAX_Z_DOWN },
                    pitch: ry * BODY_MAX_ANGLE,
                    roll: rx * BODY_MAX_ANGLE,
                    active: true,
                }));
            }
        }
        out
    }

    pub fn note_init_ok(&mut self) {
        self.up = true;
    }

    pub fn note_mode(&mut self, mode: &str, roller_spin: bool) {
        self.roller = mode == "roller";
        self.roller_spin = roller_spin;
    }
}

pub fn still_calls() -> Vec<proto::Call> {
    vec![proto::Call::RobotMove(proto::MoveParams::default())]
}

#[cfg(test)]
mod binding_tests {
    use super::*;

    #[test]
    fn direction_skills_replace_native_actions_even_when_held() {
        for (key, bit) in [
            ("a", Buttons::A), ("x", Buttons::X), ("lb", Buttons::LB), ("rb", Buttons::RB),
            ("dpad_up", Buttons::UP), ("dpad_down", Buttons::DOWN),
            ("dpad_left", Buttons::LEFT), ("dpad_right", Buttons::RIGHT),
        ] {
            let mut pad = PadParams::default();
            assert!(pad.bind(key, "sit_toggle"));
            let mut mapper = Mapper::new(true, false, pad);
            let now = Instant::now();
            let mut frame = PadFrame { pressed: bit, held: bit, ..Default::default() };
            let mut calls = mapper.tick(&frame, now);
            frame.pressed = Buttons::NONE;
            calls.extend(mapper.tick(&frame, now + Duration::from_secs(4)));
            assert_eq!(calls.iter().filter(|c| matches!(c, proto::Call::RobotDo(p) if p.skill == "sit_toggle")).count(), 1);
            assert!(!calls.iter().any(|c| matches!(c, proto::Call::RobotSetMode(_) | proto::Call::RobotRebootMotors(_))));
        }
    }

    #[test]
    fn defaults_keep_y_and_right() {
        let mut mapper = Mapper::new(false, false, PadParams::default());
        let frame = PadFrame { pressed: Buttons::Y | Buttons::RIGHT, ..Default::default() };
        let calls = mapper.tick(&frame, Instant::now());
        assert!(mapper.mode == Mode::Head);
        assert!(calls.iter().any(|c| matches!(c, proto::Call::RobotRebootMotors(_))));
    }
}
