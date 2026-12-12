//! One UDP datagram per pad state, 28 bytes, little-endian. Official `docs/robot/udp-pad.md`.

use crate::{Buttons, PadFrame};

pub const MAGIC: [u8; 4] = *b"DKPD";
pub const VERSION: u8 = 1;
pub const LEN: usize = 28;
pub const DEFAULT_PORT: u16 = 4210;
pub const TOS: u32 = 46 << 2;
const FULL: f64 = 32767.0;
pub const SENDER_SOUNDS: u8 = 1 << 0;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct Packet {
    pub seq: u32,
    pub t_ms: u32,
    pub axes: [i16; 6],
    pub buttons: u16,
    pub flags: u8,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WireError {
    Short(usize),
    Magic,
    Version(u8),
}

impl std::fmt::Display for WireError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Short(n) => write!(f, "{n} bytes, a pad datagram is {LEN}"),
            Self::Magic => write!(f, "not a pad datagram (magic)"),
            Self::Version(v) => write!(f, "pad datagram version {v}, this build reads {VERSION}"),
        }
    }
}

impl Packet {
    pub fn encode(&self) -> [u8; LEN] {
        let mut b = [0u8; LEN];
        b[..4].copy_from_slice(&MAGIC);
        b[4] = VERSION;
        b[5] = self.flags;
        b[6..10].copy_from_slice(&self.seq.to_le_bytes());
        b[10..14].copy_from_slice(&self.t_ms.to_le_bytes());
        for (i, a) in self.axes.iter().enumerate() {
            b[14 + 2 * i..16 + 2 * i].copy_from_slice(&a.to_le_bytes());
        }
        b[26..28].copy_from_slice(&self.buttons.to_le_bytes());
        b
    }

    pub fn decode(b: &[u8]) -> Result<Self, WireError> {
        if b.len() < LEN {
            return Err(WireError::Short(b.len()));
        }
        if b[..4] != MAGIC {
            return Err(WireError::Magic);
        }
        if b[4] != VERSION {
            return Err(WireError::Version(b[4]));
        }
        let u32_at = |i: usize| u32::from_le_bytes([b[i], b[i + 1], b[i + 2], b[i + 3]]);
        let mut axes = [0i16; 6];
        for (i, a) in axes.iter_mut().enumerate() {
            *a = i16::from_le_bytes([b[14 + 2 * i], b[15 + 2 * i]]);
        }
        Ok(Self {
            seq: u32_at(6),
            t_ms: u32_at(10),
            axes,
            buttons: u16::from_le_bytes([b[26], b[27]]),
            flags: b[5],
        })
    }

    pub fn sender_sounds(&self) -> bool {
        self.flags & SENDER_SOUNDS != 0
    }

    pub fn held(&self) -> Buttons {
        Buttons(self.buttons & Buttons::KNOWN)
    }

    pub fn reserved(&self) -> u16 {
        self.buttons & !Buttons::KNOWN
    }

    pub fn from_axes(
        seq: u32,
        t_ms: u32,
        sticks: [f64; 4],
        triggers: [f64; 2],
        held: Buttons,
    ) -> Self {
        let q = |v: f64, lo: f64| (v.clamp(lo, 1.0) * FULL).round() as i16;
        Self {
            seq,
            t_ms,
            axes: [
                q(sticks[0], -1.0),
                q(sticks[1], -1.0),
                q(sticks[2], -1.0),
                q(sticks[3], -1.0),
                q(triggers[0], 0.0),
                q(triggers[1], 0.0),
            ],
            buttons: held.0,
            flags: 0,
        }
    }

    pub fn frame(&self, pressed: Buttons, released: Buttons) -> PadFrame {
        let stick = |v: i16| (f64::from(v) / FULL).clamp(-1.0, 1.0);
        let trigger = |v: i16| (f64::from(v) / FULL).clamp(0.0, 1.0);
        let a = self.axes;
        PadFrame {
            left_x: stick(a[0]),
            left_y: stick(a[1]),
            right_x: stick(a[2]),
            right_y: stick(a[3]),
            lt: trigger(a[4]),
            rt: trigger(a[5]),
            held: self.held(),
            pressed,
            released,
        }
    }
}

pub const STATUS_MAGIC: [u8; 4] = *b"DKST";
pub const STATUS_VERSION: u8 = 1;
pub const STATUS_LEN: usize = 24;
pub const BUSY_EVERY: std::time::Duration = std::time::Duration::from_secs(1);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Verdict {
    Driving,
    Busy,
    Other(u8),
}

impl Verdict {
    fn code(self) -> u8 {
        match self {
            Self::Driving => 1,
            Self::Busy => 2,
            Self::Other(c) => c,
        }
    }

    fn from_code(c: u8) -> Self {
        match c {
            1 => Self::Driving,
            2 => Self::Busy,
            c => Self::Other(c),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Status {
    pub verdict: Verdict,
    pub seq: u32,
    pub accepted: u32,
    pub stale: u32,
    pub malformed: u32,
}

impl Status {
    pub fn encode(&self) -> [u8; STATUS_LEN] {
        let mut b = [0u8; STATUS_LEN];
        b[..4].copy_from_slice(&STATUS_MAGIC);
        b[4] = STATUS_VERSION;
        b[5] = self.verdict.code();
        b[6..10].copy_from_slice(&self.seq.to_le_bytes());
        b[10..14].copy_from_slice(&self.accepted.to_le_bytes());
        b[14..18].copy_from_slice(&self.stale.to_le_bytes());
        b[18..22].copy_from_slice(&self.malformed.to_le_bytes());
        b
    }

    pub fn decode(b: &[u8]) -> Result<Self, WireError> {
        if b.len() < STATUS_LEN {
            return Err(WireError::Short(b.len()));
        }
        if b[..4] != STATUS_MAGIC {
            return Err(WireError::Magic);
        }
        if b[4] != STATUS_VERSION {
            return Err(WireError::Version(b[4]));
        }
        let u32_at = |i: usize| u32::from_le_bytes([b[i], b[i + 1], b[i + 2], b[i + 3]]);
        Ok(Self {
            verdict: Verdict::from_code(b[5]),
            seq: u32_at(6),
            accepted: u32_at(10),
            stale: u32_at(14),
            malformed: u32_at(18),
        })
    }
}
