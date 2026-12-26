import {scheduleRecords, GESTURE_RECORD} from './wire.js';

class Singer extends AudioWorkletProcessor {
  constructor({processorOptions}) {
    super();
    const x = this.x = new WebAssembly.Instance(processorOptions).exports;
    if (x.chimera_gesture_record_size() !== GESTURE_RECORD) throw Error('引擎版本不兼容');
    const h = this.h = x.engine_new(sampleRate);
    this.remaining = 0;
    this.port.onmessage = ({data}) => {
      if (data.stop) {
        x.engine_stop_speech(h);
        this.remaining = sampleRate / 4;
      } else if (data.body) {
        x.engine_set_body(h, data.body.female, data.body.child);
        scheduleRecords(x, h, data.plan, 0, true);
        this.remaining = Infinity;
      } else {
        x.engine_release(h, data.tag);
        x.engine_release(h, data.tag + 1);
        if (data.plan.length) scheduleRecords(x, h, data.plan, 0, false);
        this.remaining = sampleRate;
      }
    };
    this.port.postMessage('ready');
  }

  process(_, outputs) {
    if (this.remaining > 0) {
      const out = outputs[0][0];
      const ptr = this.x.engine_render(this.h, out.length);
      out.set(new Float32Array(this.x.memory.buffer, ptr, out.length));
      this.remaining -= out.length;
    }
    return true;
  }
}
registerProcessor('bobo-singer', Singer);
