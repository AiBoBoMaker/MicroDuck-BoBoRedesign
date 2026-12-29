// HD1910 ground_pick training-config.json: hold_end = 0.425 of the full cycle.
// The controller has advanced phase by one tick when the mouth target is written.
pub fn next(previous: f64, sensed: Option<f64>, cycle: Option<(f64, f64)>, dt: f64) -> f64 {
    let Some(open) = sensed else { return 0.0 };
    if let Some((phase, period)) = cycle {
        let elapsed = (phase - 0.425) * period;
        if elapsed >= -1e-9 {
            // Close from the actual opening at lift-off. A nearby object must not
            // reopen the beak, even if manual control was released on the way up.
            let remaining = (0.24 - elapsed.max(0.0)).max(0.0);
            return previous * remaining / (remaining + dt);
        }
    }
    previous + (open - previous) * 0.3
}

#[test]
fn closes_while_rising_even_with_a_near_object() {
    let mut open = 0.8;
    for i in 1..=12 {
        let old = open;
        open = next(open, Some(1.0), Some((0.425 + i as f64 * 0.005, 4.0)), 0.02);
        assert!(open < old);
        assert!((open - 0.8 * (1.0 - i as f64 / 12.0)).abs() < 1e-8);
    }
    assert_eq!(next(0.0, Some(1.0), Some((0.6, 4.0)), 0.02), 0.0);
}

#[test]
fn tracks_depth_before_lift_and_in_manual_bends() {
    for cycle in [Some((0.4, 4.0)), None] {
        assert_eq!(next(0.0, Some(1.0), cycle, 0.02), 0.3);
        assert_eq!(next(0.7, None, cycle, 0.02), 0.0);
    }
    assert_eq!(next(0.0, Some(1.0), Some((0.45, 3.0)), 0.02), 0.0);
}
