// Row-major 8x8. Learn only while standing still, never during autonomous motion.
use std::time::Instant;

#[derive(Default)]
pub struct Edge {
    last: Option<Instant>,
    frames: [u64; 12],
    index: usize,
    count: usize,
    mask: u64,
}

impl Edge {
    pub fn observe(&mut self, at: Instant, mm: &[i16], status: &[u8]) {
        if self.last == Some(at) {
            return;
        }
        if self
            .last
            .is_some_and(|last| at.saturating_duration_since(last).as_millis() > 250)
        {
            *self = Self::default();
        }
        self.last = Some(at);
        // Do not learn a nearby surface extending into the central field.
        let mut halves = [0; 2];
        for i in 0..64 {
            if !(2..6).contains(&(i % 8)) || !matches!(status[i], 4 | 5 | 6 | 9 | 10 | 12 | 13) {
                continue;
            }
            if (1..180).contains(&mm[i]) {
                *self = Self::default();
                return;
            }
            if (1..6).contains(&(i / 8)) && (180..=4000).contains(&mm[i]) {
                halves[(i % 8) / 4] += 1;
            }
        }
        if halves.iter().any(|&n| n < 2) {
            *self = Self::default();
            return;
        }
        let mut pattern = 0u64;
        for i in 0..64 {
            if i % 8 < 2 && status[i] == 5 && (21..=42).contains(&mm[i]) {
                pattern |= 1 << i;
            }
        }
        self.frames[self.index] = pattern;
        self.index = (self.index + 1) % 12;
        self.count = (self.count + 1).min(12);
        if self.count < 12 {
            return;
        }
        self.mask = 0;
        for i in 0..64 {
            let bit = 1u64 << i;
            if self.frames.iter().filter(|&&m| m & bit != 0).count() >= 10 {
                self.mask |= bit;
            }
        }
        let coherent = [16, 24, 25, 32, 33, 40, 41]
            .iter()
            .filter(|&&i| self.mask & (1u64 << i) != 0)
            .count();
        const CORE: u64 = (1 << 24) | (1 << 25) | (1 << 32) | (1 << 33);
        if coherent < 6 {
            self.mask = if self.mask & CORE == CORE { CORE } else { 0 };
        }
    }
    pub fn noise(&self, i: usize, mm: i16, status: u8) -> bool {
        self.mask & (1 << i) != 0 && status == 5 && (21..=42).contains(&mm)
    }
}

#[derive(Default)]
pub struct View {
    coverage: [u8; 2],
    front: Option<u16>,
    side: [Option<u16>; 2],
}
impl View {
    pub fn add(&mut self, i: usize, mm: u16, floor: bool) {
        let col = i % 8;
        let half = col / 4;
        let central = (2..6).contains(&col);
        if central && (1..6).contains(&(i / 8)) && !floor {
            self.coverage[half] += 1;
        }
        if floor && mm >= 100 {
            return;
        }
        let slot = if central {
            &mut self.front
        } else {
            &mut self.side[half]
        };
        *slot = Some(slot.unwrap_or(u16::MAX).min(mm));
    }
    pub fn result(self) -> Option<(u16, f64)> {
        let left = self.side[0].unwrap_or(u16::MAX);
        let right = self.side[1].unwrap_or(u16::MAX);
        let near = self.front.unwrap_or(u16::MAX).min(left).min(right);
        if near < 180 {
            return Some((near, 0.0));
        }
        if self.coverage.iter().any(|&n| n < 2) {
            return None;
        }
        let away = if left < right {
            -1.0
        } else if right < left {
            1.0
        } else {
            0.0
        };
        Some((near, away))
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn standing_core_only() {
        let now = Instant::now();
        let mut edge = Edge::default();
        let mut mm = [800; 64];
        for (i, d) in [(24, 30), (25, 30), (32, 29), (33, 27)] {
            mm[i] = d;
        }
        for j in 0..12 {
            edge.observe(
                now + std::time::Duration::from_millis(60 * j),
                &mm,
                &[5; 64],
            );
        }
        for i in [24, 25, 32, 33] {
            assert!(edge.noise(i, mm[i], 5));
            assert!(!edge.noise(i, 20, 5));
            assert!(!edge.noise(i, 60, 5));
        }
        assert!(!edge.noise(26, 30, 5));
        mm[26] = 30;
        edge.observe(now + std::time::Duration::from_millis(720), &mm, &[5; 64]);
        assert!(!edge.noise(24, 30, 5));
    }
    #[test]
    fn intermittent_left_strip() {
        let mut edge = Edge::default();
        let t = Instant::now();
        let mut mm = [900; 64];
        let mut st = [5; 64];
        for i in [16, 24, 25, 32, 33, 40, 41] {
            mm[i] = 32;
        }
        for i in 0..45 {
            mm[41] = 34 + (i % 5) as i16;
            st[41] = if i == 38 { 0 } else { 5 };
            edge.observe(t + std::time::Duration::from_millis(i * 65), &mm, &st);
            if i >= 11 {
                assert!(edge.noise(41, mm[41], 5));
            }
        }
        assert!(!edge.noise(42, 32, 5));
        assert!(!edge.noise(41, 50, 5));
        assert!(!edge.noise(17, 30, 5));
        edge.observe(t + std::time::Duration::from_secs(5), &mm, &st);
        assert!(!edge.noise(41, 35, 5));
    }
    #[test]
    fn replay() {
        let mm = [
            28, 33, 2159, 2263, 32, 32, 31, 29, 29, 33, 2254, 2304, 2371, 31, 31, 31, 29, 30, 30,
            31, 31, 33, 32, 31, 24, 25, 27, 32, 762, 32, 27, 33, 26, 26, 29, 647, 563, 566, 521,
            578, 29, 32, 340, 427, 463, 448, 382, 385, 31, 169, 371, 297, 316, 379, 287, 281, 28,
            201, 300, 216, 249, 246, 202, 186,
        ];
        let status = [
            0, 0, 13, 4, 0, 0, 0, 0, 0, 0, 13, 13, 4, 0, 0, 0, 5, 0, 0, 0, 0, 0, 0, 0, 5, 5, 0, 0,
            4, 0, 0, 0, 5, 5, 0, 13, 13, 5, 13, 13, 5, 5, 13, 5, 5, 5, 5, 5, 0, 13, 5, 5, 5, 5, 5,
            5, 5, 5, 5, 5, 5, 4, 5, 5,
        ];
        let mut e = Edge::default();
        let now = Instant::now();
        for i in 0..12 {
            e.observe(now + std::time::Duration::from_millis(i * 60), &mm, &status);
        }
        assert!(e.noise(24, 24, 5));
        assert!(!e.noise(24, 60, 5));
        assert!(!e.noise(27, 24, 5));
        let mut v = View::default();
        for i in 0..64 {
            if status[i] != 0 && !e.noise(i, mm[i], status[i]) {
                v.add(i, mm[i] as u16, i >= 48);
            }
        }
        assert_eq!(v.result().unwrap().0, 340);
        let mut v = View::default();
        for i in [26, 27, 28, 29] {
            v.add(i, 900, false);
        }
        v.add(49, 169, false);
        assert_eq!(v.result(), Some((169, 0.0)));
        let mut v = View::default();
        for i in [26, 27, 28, 29] {
            v.add(i, 900, false);
        }
        v.add(24, 320, false);
        assert_eq!(v.result(), Some((320, -1.0)));
        assert_eq!(View::default().result(), None);
        let mut v = View::default();
        v.add(28, 25, false);
        assert_eq!(v.result().unwrap().0, 25);
    }
}
