class PCMPlayer extends AudioWorkletProcessor {
  constructor() {
    super();
    this.queue = [];
    this.port.onmessage = (e) => {
      if (e.data instanceof Float32Array) this.queue.push(e.data);
    };
  }

  process(_inputs, outputs) {
    const out = outputs[0][0];
    let i = 0;
    while (i < out.length && this.queue.length) {
      const head = this.queue[0];
      const take = Math.min(out.length - i, head.length);
      for (let k = 0; k < take; k++) out[i + k] = head[k];
      i += take;
      if (take === head.length) this.queue.shift();
      else this.queue[0] = head.subarray(take);
    }
    while (i < out.length) out[i++] = 0;
    return true;
  }
}

registerProcessor("pcm-player", PCMPlayer);
