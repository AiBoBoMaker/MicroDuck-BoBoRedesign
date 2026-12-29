//! Short console lease. No autonomous command is written back to the manual intents.
use std::time::{Duration, Instant};

const LEASE: Duration = Duration::from_millis(400);

#[derive(Clone, Copy, Debug, PartialEq)]
enum Phase {
    Look,
    Walk,
    Brake,
    Turn,
    Bend,
    Recover,
}

pub struct Session {
    pub id: u64,
    pulse: Instant,
    until: Instant,
    phase: Phase,
    seed: u64,
    direction: f64,
    blocked: bool,
    attempts: u8,
    away: f64,
    waiting: Option<Instant>,
}

#[derive(Default)]
pub struct Motion {
    pub twist: [f64; 3],
    pub yaw: f64,
    pub pitch: f64,
    pub age: Duration,
}

impl Session {
    pub fn new(id: u64, now: Instant) -> Self {
        Self {
            id,
            pulse: now,
            until: now + Duration::from_millis(900),
            phase: Phase::Look,
            seed: id,
            direction: 1.0,
            blocked: false,
            attempts: 0,
            away: 0.0,
            waiting: None,
        }
    }

    pub fn renew(&mut self, now: Instant) -> Option<&'static str> {
        if now.saturating_duration_since(self.pulse) >= LEASE {
            return None;
        }
        self.pulse = now;
        if self.waiting.is_some() {
            return Some("已停步 · 等待前方测距");
        }
        Some(match self.phase {
            Phase::Look => "停步观察",
            Phase::Walk => "慢走",
            Phase::Brake => "遇障停步",
            Phase::Turn => "原地转向",
            Phase::Bend => "弯腰觅食",
            Phase::Recover => "回正观察",
        })
    }

    fn random(&mut self) -> u64 {
        self.seed = self.seed.wrapping_mul(6364136223846793005).wrapping_add(1);
        self.seed >> 32
    }

    fn enter(&mut self, phase: Phase, now: Instant, ms: u64) {
        self.phase = phase;
        self.until = now + Duration::from_millis(ms);
    }

    pub fn update(
        &mut self,
        now: Instant,
        depth: Option<(u16, f64)>,
        deadman: Duration,
    ) -> Option<Motion> {
        let (mm, away) = match depth {
            Some(v) => v,
            None => {
                let start = *self.waiting.get_or_insert(now);
                if now.saturating_duration_since(start) >= Duration::from_millis(400)
                    || now.saturating_duration_since(self.pulse) >= LEASE.min(deadman)
                {
                    return None;
                }
                return Some(Motion::default());
            }
        };
        if self.waiting.take().is_some() {
            self.enter(Phase::Look, now, 900);
        }
        self.away = away;
        self.step(now, mm, deadman)
    }

    pub fn step(&mut self, now: Instant, mm: u16, deadman: Duration) -> Option<Motion> {
        let age = now.saturating_duration_since(self.pulse);
        if age >= LEASE.min(deadman) || mm < 80 {
            return None;
        }
        // A lowered head sees the floor. Never walk until upright and checked again.
        let upright = !matches!(self.phase, Phase::Bend | Phase::Recover);
        if upright {
            self.blocked = mm <= 420 || (self.blocked && mm < 550);
            if !self.blocked {
                self.attempts = 0;
            }
            if self.blocked && matches!(self.phase, Phase::Walk | Phase::Look) {
                self.enter(Phase::Brake, now, 550);
            }
            if mm < 180 {
                return None;
            }
        }
        if now >= self.until {
            let roll = self.random();
            match self.phase {
                Phase::Brake => {
                    if self.attempts >= 5 {
                        return None;
                    }
                    if self.away != 0.0 {
                        self.direction = self.away;
                    } else if self.attempts == 0 {
                        self.direction = if roll % 2 == 0 { 1.0 } else { -1.0 };
                    }
                    self.attempts += 1;
                    self.enter(Phase::Turn, now, 1200 + roll % 500);
                }
                Phase::Walk | Phase::Turn | Phase::Recover => {
                    self.direction = if roll % 2 == 0 { 1.0 } else { -1.0 };
                    self.enter(Phase::Look, now, 900 + roll % 1100);
                }
                Phase::Look => match roll % 10 {
                    0 if mm > 650 => self.enter(Phase::Bend, now, 1600),
                    1 | 2 => self.enter(Phase::Turn, now, 850 + roll % 800),
                    _ => self.enter(Phase::Walk, now, 1400 + roll % 1800),
                },
                Phase::Bend => self.enter(Phase::Recover, now, 850),
            }
        }
        let mut cmd = Motion {
            age,
            ..Motion::default()
        };
        match self.phase {
            Phase::Walk => cmd.twist[0] = 0.10,
            Phase::Turn => cmd.twist[2] = self.direction * 0.45,
            Phase::Look if self.until.duration_since(now) > Duration::from_millis(450) => {
                cmd.yaw = self.direction * 0.22;
            }
            Phase::Bend => cmd.pitch = 0.21,
            _ => {}
        }
        Some(cmd)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn partial_depth_interrupts_walk_and_requires_recheck() {
        let now = Instant::now();
        let limit = Duration::from_millis(500);
        let mut s = Session::new(42, now);
        s.phase = Phase::Walk;
        assert_eq!(s.update(now, None, limit).unwrap().twist, [0.0; 3]);
        assert_eq!(
            s.update(now + Duration::from_millis(60), Some((800, 0.0)), limit)
                .unwrap()
                .twist,
            [0.0; 3]
        );
        assert_eq!(s.phase, Phase::Look);
        assert!(
            s.update(now + Duration::from_millis(80), Some((25, 0.0)), limit)
                .is_none()
        );
    }

    #[test]
    fn blocked_walk_stops_before_turn_and_expired_lease_cannot_resume() {
        let t = Instant::now();
        let mut s = Session::new(7, t);
        let limit = Duration::from_millis(500);
        s.phase = Phase::Walk;
        assert_eq!(s.step(t, 900, limit).unwrap().twist[0], 0.1);
        assert_eq!(s.step(t, 350, limit).unwrap().twist, [0.0; 3]);
        for ms in [200, 400, 600] {
            s.renew(t + Duration::from_millis(ms)).unwrap();
        }
        let turn = s.step(t + Duration::from_millis(600), 350, limit).unwrap();
        assert_eq!(turn.twist[0], 0.0);
        assert!(turn.twist[2].abs() > 0.0);
        let late = t + Duration::from_secs(1);
        assert!(s.renew(late).is_none());
        assert!(s.step(late, 900, limit).is_none());
    }

    #[test]
    fn persistent_obstacle_stops_without_advancing() {
        let t = Instant::now();
        let mut s = Session::new(11, t);
        for i in 0..200 {
            let now = t + Duration::from_millis(i * 100);
            s.renew(now).unwrap();
            let Some(m) = s.step(now, 300, Duration::from_millis(500)) else {
                assert_eq!(s.attempts, 5);
                return;
            };
            assert_eq!(m.twist[0], 0.0);
        }
        panic!("blocked indefinitely");
    }

    #[test]
    fn clear_path_mixes_stationary_and_bounded_motion() {
        let t = Instant::now();
        let mut s = Session::new(1234, t);
        let mut seen = [false; 4];
        for i in 0..6000 {
            let now = t + Duration::from_millis(i * 100);
            s.renew(now).unwrap();
            let m = s.step(now, 1000, Duration::from_millis(500)).unwrap();
            assert!((0.0..=0.10).contains(&m.twist[0]));
            assert!(m.twist[2].abs() <= 0.45);
            seen[0] |= m.twist[0] > 0.0;
            seen[1] |= m.twist[2] != 0.0;
            seen[2] |= m.yaw != 0.0;
            seen[3] |= m.pitch > 0.0;
        }
        assert!(seen.into_iter().all(|v| v));
    }

    #[test]
    fn forage_is_stationary_and_recovers_before_walking() {
        let now = Instant::now();
        let mut s = Session::new(1, now);
        s.enter(Phase::Bend, now, 100);
        let limit = Duration::from_millis(500);
        let bent = s.step(now, 120, limit).unwrap();
        assert!(bent.pitch >= 0.12);
        assert_eq!(bent.twist, [0.0; 3]);
        let up = s
            .step(now + Duration::from_millis(120), 130, limit)
            .unwrap();
        assert_eq!(up.pitch, 0.0);
        assert_eq!(up.twist, [0.0; 3]);
    }
}
