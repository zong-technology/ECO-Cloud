// Sample Web Audio's native mono input into 20 ms signed little-endian PCM frames.
class FrameCapture extends AudioWorkletProcessor {
  constructor() { super(); this.step = sampleRate / 16000; this.cursor = 0; this.sum = 0; this.count = 0; this.frame = new Int16Array(320); this.at = 0; }
  process(inputs) {
    const channel = inputs[0]?.[0]; if(!channel) return true;
    for(const value of channel){
      this.sum += value; this.count++; this.cursor++;
      if(this.cursor < this.step) continue;
      const sample = Math.max(-1,Math.min(1,this.sum/this.count)); this.cursor-=this.step; this.count=0; this.sum=0;
      this.frame[this.at++]=Math.round(sample < 0 ? sample*32768 : sample*32767);
      if(this.at===this.frame.length){this.port.postMessage(this.frame.buffer,[this.frame.buffer]);this.frame=new Int16Array(320);this.at=0;}
    }
    return true;
  }
}
registerProcessor('eco-frame-capture', FrameCapture);
