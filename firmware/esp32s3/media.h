#pragma once
#include "board_config.h"

namespace eco {
enum class State { IDLE, LISTENING, PROCESSING, SPEAKING, INTERRUPTED, OFFLINE, ERROR };

// 实板适配必须实现显式可见的采集提示、非阻塞采音/播放及即时释放动作。
class AudioInput {
public:
  virtual bool startMic(unsigned rate) = 0;
  virtual size_t readMic(int16_t *samples, size_t capacity) = 0;
  virtual void stopMic() = 0;
};
class AudioOutput {
public:
  virtual bool startSpeaker(unsigned rate) = 0;
  virtual bool writeSpeaker(const int16_t *samples, size_t count) = 0;
  virtual bool speakerDrained() = 0;
  virtual void stopSpeaker() = 0;
};
class Camera {
public:
  virtual bool singleJpeg(const uint8_t *&data, size_t &size) = 0;
  virtual void releaseJpeg() = 0;
};
class Media : public AudioInput, public AudioOutput, public Camera {
public:
  virtual bool available(bool camera) const = 0;
  virtual bool captureIndicator(bool on) = 0;
};

// 保存实际字节的有界环形队列。网络包按线序核对后才进入播放。
template<size_t Slots>
class PlaybackBuffer {
  struct Frame {
    size_t count;
    int16_t samples[AudioConfig::MaxPlaybackBytes/2];
  } frames[Slots];
  size_t head = 0, used = 0;
  uint32_t next = 0;
public:
  void clear() { head = 0; used = 0; next = 0; }
  bool empty() const { return used == 0; }
  bool push(const uint8_t *packet, size_t bytes) {
    if (used == Slots || bytes <= 4 || (bytes-4)%2 || bytes-4 > AudioConfig::MaxPlaybackBytes) return false;
    uint32_t seq = (uint32_t(packet[0])<<24) | (uint32_t(packet[1])<<16) |
                   (uint32_t(packet[2])<<8) | packet[3];
    if (seq != next) return false;
    Frame &frame = frames[(head+used)%Slots];
    frame.count = (bytes-4)/2;
    for (size_t i=0; i<frame.count; ++i) {
      int16_t sample = static_cast<int16_t>(packet[4+2*i] | (uint16_t(packet[5+2*i]) << 8));
      frame.samples[i] = static_cast<int16_t>(int32_t(sample)*AudioConfig::PlaybackGainPercent/100);
    }
    ++used;
    ++next;
    return true;
  }
  void play(AudioOutput &out) {
    if (!used) return;
    Frame &frame = frames[head];
    if (!out.writeSpeaker(frame.samples,frame.count)) return;  // 硬件 DMA 尚无空间
    head = (head+1)%Slots;
    --used;
  }
};

inline void sequence(uint8_t *dst, uint32_t seq) {
  dst[0] = seq >> 24; dst[1] = seq >> 16; dst[2] = seq >> 8; dst[3] = seq;
}

// 保持在位的原固件与分区是回滚基准。此版本只读分区状态。
struct PowerState { bool verifiedStable = false; };
struct FirmwareUpdate {
  static bool eligible(bool signedTargetApproved, bool partitionVerified, PowerState power) {
    return signedTargetApproved && partitionVerified && power.verifiedStable;
  }
};
}
