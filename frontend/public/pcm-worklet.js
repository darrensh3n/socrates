class PCMWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buffer = [];
    this.bufferLength = 0;
    this.frameSize = 2400;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) return true;
    const channel = input[0];
    if (!channel) return true;

    const copy = new Float32Array(channel.length);
    copy.set(channel);
    this.buffer.push(copy);
    this.bufferLength += copy.length;

    while (this.bufferLength >= this.frameSize) {
      const out = new Float32Array(this.frameSize);
      let offset = 0;
      while (offset < this.frameSize) {
        const head = this.buffer[0];
        const need = this.frameSize - offset;
        if (head.length <= need) {
          out.set(head, offset);
          offset += head.length;
          this.buffer.shift();
        } else {
          out.set(head.subarray(0, need), offset);
          this.buffer[0] = head.subarray(need);
          offset += need;
        }
      }
      this.bufferLength -= this.frameSize;
      this.port.postMessage(out, [out.buffer]);
    }
    return true;
  }
}

registerProcessor("pcm-worklet", PCMWorklet);
