#pragma once
namespace eco {
struct NetworkConfig {
  static constexpr const char* Path = "/ws/v1/device";
  static constexpr unsigned HeartbeatMs = 15000;
  static constexpr unsigned BackoffMaxMs = 30000;
  static constexpr unsigned ControlLimit = 8192;
};
}
