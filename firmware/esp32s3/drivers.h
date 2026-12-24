#pragma once
#include "media.h"

// 在本地 verified_media.h 中提供与已测实板匹配的 VerifiedMedia。
// 编译标志只选择已核实的实现。开放协议测试路径不需要此文件。
#if defined(ECO_VERIFIED_MEDIA)
#include "verified_media.h"
using BoardMedia = VerifiedMedia;
#else
class BoardMedia final : public eco::Media {
public:
  bool available(bool) const override { return false; }
  bool captureIndicator(bool on) override { return !on; }
  bool startMic(unsigned) override { return false; }
  size_t readMic(int16_t*, size_t) override { return 0; }
  void stopMic() override {}
  bool startSpeaker(unsigned) override { return false; }
  bool writeSpeaker(const int16_t*, size_t) override { return false; }
  bool speakerDrained() override { return true; }
  void stopSpeaker() override {}
  bool singleJpeg(const uint8_t *&, size_t&) override { return false; }
  void releaseJpeg() override {}
};
#endif
