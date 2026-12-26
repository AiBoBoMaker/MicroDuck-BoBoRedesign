export function planner(module) {
  const x = new WebAssembly.Instance(module).exports;
  const encoder = new TextEncoder(), decoder = new TextDecoder();
  return (fn, args = {}) => {
    const bytes = encoder.encode(JSON.stringify({fn, ...args}));
    const p = x.chimera_alloc(bytes.length);
    new Uint8Array(x.memory.buffer, p, bytes.length).set(bytes);
    const error = x.chimera_call(p, bytes.length);
    x.chimera_free(p, bytes.length);
    const result = JSON.parse(decoder.decode(new Uint8Array(x.memory.buffer,
      x.chimera_result_ptr(), x.chimera_result_len())));
    if (error) throw Error(result.error);
    return result;
  };
}
