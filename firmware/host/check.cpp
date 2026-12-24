#include <cassert>
#include <cstdint>
#include "../esp32s3/drivers.h"

struct Speaker final : eco::AudioOutput {
  bool writable = false;
  int last = 0;
  bool startSpeaker(unsigned) override { return true; }
  bool writeSpeaker(const int16_t *samples, size_t count) override {
    if (!writable) return false;
    assert(count == 1);
    last = samples[0];
    return true;
  }
  bool speakerDrained() override { return true; }
  void stopSpeaker() override {}
};
int main() {
  BoardMedia unknown;
  assert(!unknown.available(false) && !unknown.available(true));
  assert(!unknown.startMic(16000) && !unknown.captureIndicator(true));
  eco::Pins pins;
  assert(pins.mic_clock == -1 && pins.amp_data == -1);
  for (int pin : pins.camera_data) assert(pin == -1);
  eco::PlaybackBuffer<2> buffer;
  uint8_t packet[6] = {0,0,0,0,0xff,0x7f};
  assert(buffer.push(packet,6) && !buffer.push(packet,6));
  eco::sequence(packet,1);
  assert(buffer.push(packet,6));
  eco::sequence(packet,2);
  assert(!buffer.push(packet,6));
  Speaker speaker;
  buffer.play(speaker);
  assert(!buffer.empty());
  speaker.writable=true;
  buffer.play(speaker);
  assert(speaker.last==8191);
  assert(buffer.push(packet,6));
  buffer.clear();
  assert(buffer.empty());
  assert(!buffer.push(packet,6));
  eco::sequence(packet,0);
  assert(!buffer.push(packet,5));
  assert(!eco::FirmwareUpdate::eligible(true,true,eco::PowerState{}));
}
