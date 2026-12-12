//! Bobo, the duck's voice call.
//!
//! R3 / Guide still raise `robot.voice` in this process. The microphone, speaker
//! and Xiaozhi websocket live in `xiaozhi-bobotd` (py-xiaozhi). This crate
//! forwards the button and mirrors call status for the console and head motion.

#[allow(dead_code)]
mod audio;
mod expression;
mod identity;
mod keywords;
mod machine;
#[allow(dead_code)]
mod ota;
mod python_bridge;
#[allow(dead_code)]
mod protocol;
#[allow(dead_code)]
mod session;

pub use expression::{
    clamp_expression_amp, head_offsets, parse_emotion, Emotion, EXPRESSION_AMP_MAX,
    EXPRESSION_OFFSET_LIMIT,
};
pub use identity::device_id;
pub use keywords::{
    load_json_file, match_keyword, parse_json, preset_offsets, rules_to_json, KeywordRule,
    PresetGesture, PRESET_OFFSET_LIMIT,
};
pub use machine::Phase;
pub use python_bridge::{phase_code, run, SessionConfig};
