// Entry checks run on the control tick, including requests from physical pads.
// Same axes as Studio: gravity Z is -1 upright, +1 inverted.
pub fn guarded(name: &str) -> bool {
    matches!(name, "handstand" | "hop_stable" | "crouch" | "idle_chest")
}

pub fn ready(name: &str, gravity_z: Option<f64>, fallen: bool, requested: [f64;3], filtered: [f64;3]) -> bool {
    let Some(z) = gravity_z else { return false };
    let still = requested.iter().chain(&filtered).all(|v| v.abs() <= 0.05);
    still && match name {
        "handstand" => (0.85..=1.05).contains(&z),
        "hop_stable" | "crouch" | "idle_chest" => !fallen && (-1.05..=-0.95).contains(&z),
        _ => false,
    }
}

#[test]
fn check_entry() {
    let zero = [0.;3];
    for name in ["hop_stable", "handstand", "crouch", "idle_chest"] {
        let inverted = name == "handstand";
        let z = if inverted {1.} else {-1.};
        assert!(ready(name, Some(z), inverted, zero, zero));
        assert!(!ready(name, Some(-z), false, zero, zero));
        assert!(!ready(name, None, false, zero, zero));
        assert!(!ready(name, Some(f64::NAN), false, zero, zero));
        assert!(!ready(name, Some(z), false, [0.1;3], zero));
        assert!(!ready(name, Some(z), false, zero, [0.1;3]));
    }
    assert!(!ready("hop_stable", Some(-1.), true, zero, zero));
}
