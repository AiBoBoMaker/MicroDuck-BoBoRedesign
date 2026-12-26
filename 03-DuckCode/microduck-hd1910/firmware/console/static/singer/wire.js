/**
 * The engine's binary gesture records (layout version 1, crates/chimera-wasm/src/lib.rs): how
 * gestures cross into the wasm engine on the audio thread, where JSON and TextEncoder are out of
 * reach. 272 little-endian bytes per gesture; NaN marks an absent value.
 */


export const LAYOUT_VERSION = 1;
export const GESTURE_RECORD = 272;

/** Control keys in the engine's order: the 17 articulators, then the source channels. */
export const CONTROL_KEYS = [
  "jaw", "tbX", "tbY", "ttX", "ttY", "ttCurl", "root", "lipAp", "lipProt", "lipWidth", "labiodental", "velum", "larynx", "epilarynx", "ventricular", "lateral", "dorsum",
  "abduction", "closure", "breath", "f0", "vibrato",
]         ;
const KEY_INDEX                         = Object.fromEntries(CONTROL_KEYS.map((k, i) => [k, i]));
const LABEL_CAP = 24;

/** UTF-8 encode (no TextEncoder in the AudioWorkletGlobalScope). */
export function utf8(s        )           {
  const out           = [];
  for (const ch of s) {
    const c = ch.codePointAt(0) ;
    if (c < 0x80) out.push(c);
    else if (c < 0x800) out.push(0xc0 | (c >> 6), 0x80 | (c & 63));
    else if (c < 0x10000) out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    else out.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
  }
  return out;
}

/** UTF-8 decode (no TextDecoder in the AudioWorkletGlobalScope). */
export function fromUtf8(b            )         {
  let s = "";
  for (let i = 0; i < b.length; ) {
    const c = b[i];
    let cp        ;
    if (c < 0x80) (cp = c), (i += 1);
    else if (c < 0xe0) (cp = ((c & 31) << 6) | (b[i + 1] & 63)), (i += 2);
    else if (c < 0xf0) (cp = ((c & 15) << 12) | ((b[i + 1] & 63) << 6) | (b[i + 2] & 63)), (i += 3);
    else (cp = ((c & 7) << 18) | ((b[i + 1] & 63) << 12) | ((b[i + 2] & 63) << 6) | (b[i + 3] & 63)), (i += 4);
    s += String.fromCodePoint(cp);
  }
  return s;
}

/** An engine instance's exports (crates/chimera-wasm), as the worklet holds them. */


/** The records the engine's record area holds (`MAX_SCHEDULE` in `crates/chimera/src/engine.rs`). */
export const MAX_SCHEDULE = 4000;

/**
 * Schedule a plan's next piece through the engine's record area: a record area's worth from `p.i`,
 * no more than the score has room for; once it's full the rest is counted as dropped at once (it
 * would be encoded only to be dropped). The plan lands `lead` after the voice clock, and only a
 * replacing piece clears what was there. Returns the offset (the plan's time 0 on the voice clock).
 */
export function schedulePiece(x               , h        , p                                             , lead        , replace         )         {
  // a replacing piece has the whole score
  const room = replace ? MAX_SCHEDULE : x.engine_score_room(h);
  const n = writeGestures(x.memory.buffer, x.engine_records(h), p.gestures, Math.min(MAX_SCHEDULE, room), p.i);
  const off = x.engine_schedule(h, n, lead, replace ? 1 : 0);
  p.i += n;
  if (p.i < p.gestures.length && x.engine_score_room(h) === 0) {
    x.engine_refuse(h, p.gestures.length - p.i);
    p.i = p.gestures.length;
  }
  return off;
}

/**
 * Schedule a whole plan, a piece at a time (`schedulePiece`). The clock doesn't move between the
 * calls, so every piece gets the same offset, and only the first replaces (an empty plan still
 * does, so one call at least). The worklet sends a piece a render quantum instead. Returns the
 * offset.
 */
export function scheduleRecords(x               , h        , gestures                    , lead        , replace         )         {
  const p = { gestures, i: 0 };
  const off = schedulePiece(x, h, p, lead, replace);
  while (p.i < gestures.length) schedulePiece(x, h, p, lead, false);
  return off;
}

/**
 * Write gestures from index `from` as records at byte offset `at` of `buf` (as many as fit in
 * `max`). Returns the count written.
 */
export function writeGestures(buf             , at        , gestures                    , max        , from = 0)         {
  const n = Math.max(0, Math.min(gestures.length - from, max));
  const dv = new DataView(buf, at, n * GESTURE_RECORD);
  const bytes = new Uint8Array(buf, at, n * GESTURE_RECORD);
  for (let i = 0; i < n; i++) {
    const g = gestures[from + i];
    const o = i * GESTURE_RECORD;
    const head = [g.t0, g.t1, g.rampIn, g.rampOut, g.strength, g.speed ?? NaN, g.releaseHold ?? NaN, g.tag ?? NaN];
    for (let j = 0; j < 8; j++) dv.setFloat64(o + j * 8, head[j], true);
    for (let k = 0; k < CONTROL_KEYS.length; k++) dv.setFloat64(o + 64 + k * 8, NaN, true);
    for (const [key, value] of Object.entries(g.targets)) {
      const k = KEY_INDEX[key];
      if (k !== undefined && value !== undefined) dv.setFloat64(o + 64 + k * 8, value, true);
    }
    if (g.label === undefined) bytes[o + 240] = 255;
    else {
      let b = utf8(g.label);
      if (b.length > LABEL_CAP) {
        // cut at a character boundary (continuation bytes are 10xxxxxx)
        let n = LABEL_CAP;
        while (n > 0 && (b[n] & 0xc0) === 0x80) n--;
        b = b.slice(0, n);
      }
      bytes[o + 240] = b.length;
      bytes.set(b, o + 241);
    }
  }
  return n;
}

export const STEP_RECORD = 48;

/** A beatbox pattern step as the engine takes it. */






/** The longest beat pattern the engine plays (`MAX_BEAT_STEPS` in `phonetics/beatbox.rs`). */
export const MAX_BEAT_STEPS = 256;

/** Write beat steps (null: rest) as 48-byte records at byte offset `at`. Returns the count written. */
export function writeSteps(buf             , at        , steps                                    , max = MAX_BEAT_STEPS)         {
  const n = Math.min(steps.length, max);
  const dv = new DataView(buf, at, n * STEP_RECORD);
  const bytes = new Uint8Array(buf, at, n * STEP_RECORD);
  for (let i = 0; i < n; i++) {
    const s = steps[i];
    const o = i * STEP_RECORD;
    if (!s) {
      bytes[o] = 255;
      continue;
    }
    const b = utf8(s.id).slice(0, LABEL_CAP);
    bytes[o] = b.length;
    bytes.set(b, o + 1);
    dv.setFloat64(o + 32, s.note ?? NaN, true);
    dv.setFloat64(o + 40, s.accent ?? NaN, true);
  }
  return n;
}
