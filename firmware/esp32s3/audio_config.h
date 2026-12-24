#pragma once
#include <stddef.h>
#include <stdint.h>

namespace eco {
struct AudioConfig {
  static constexpr unsigned InputRate = 16000;
  static constexpr size_t Samples = 320;
  static constexpr size_t FrameBytes = Samples * 2;
  static constexpr size_t MaxPlaybackBytes = 2048;
  static constexpr unsigned PlaybackGainPercent = 25;
};
}
