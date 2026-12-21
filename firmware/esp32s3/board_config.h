#pragma once
#include "pins.h"
#include "audio_config.h"
#include "camera_config.h"
#include "network_config.h"

namespace eco {
struct BoardConfig {
  static constexpr const char* Version = "s3-unverified-1";
  static constexpr const char* Firmware = "1.0.0-rc.1";
  static constexpr unsigned ReportedFlashMiB = 16, ReportedPsramMiB = 8;
};
}
