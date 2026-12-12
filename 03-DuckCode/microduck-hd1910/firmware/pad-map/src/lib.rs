//! Shared pad wire format. Mapping for UDP lives in `netpadd` and follows BoBo `padd`.

mod buttons;
pub mod wire;

pub use buttons::Buttons;

use std::time::Duration;

pub const HEARTBEAT: Duration = Duration::from_millis(100);
pub const BINDINGS_POLL: Duration = Duration::from_secs(1);
pub const SOUND_THRESHOLD: f64 = 0.3;

#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct PadFrame {
    pub left_x: f64,
    pub left_y: f64,
    pub right_x: f64,
    pub right_y: f64,
    pub lt: f64,
    pub rt: f64,
    pub held: Buttons,
    pub pressed: Buttons,
    pub released: Buttons,
}

/// Whether `[netpad] enabled` hands the pad to `netpadd`. Unreadable config keeps Bluetooth.
pub fn udp_selected(config: &std::path::Path) -> bool {
    match robotd_params::Params::load(config, false) {
        Ok(params) => params.netpad.enabled,
        Err(e) => {
            tracing::warn!(error = %e, "cannot read the config; the Bluetooth pad keeps the robot");
            false
        }
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn the_selector_reads_netpad_enabled_and_a_bad_file_keeps_bluetooth() {
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("robotd.toml");
        std::fs::write(&p, "[netpad]\nenabled = true\n").unwrap();
        assert!(super::udp_selected(&p));
        std::fs::write(&p, "[netpad]\nenabled = false\n").unwrap();
        assert!(!super::udp_selected(&p));
        std::fs::write(&p, "[netpad\n").unwrap();
        assert!(!super::udp_selected(&p));
        assert!(!super::udp_selected(&dir.path().join("missing.toml")));
    }
}
