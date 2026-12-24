#pragma once
// 对应 ECO 4ec114d 的 GPIO 证据表。所有外围引脚均待实际通过测试的 .ino 确认。
// 诊断工程没有 pinMode、数字写入、摄像头或 I2S 初始化。
namespace eco {
constexpr int UnknownPin = -1;
struct Pins {
  int mic_clock = UnknownPin, mic_word_select = UnknownPin, mic_data = UnknownPin;
  int amp_clock = UnknownPin, amp_word_select = UnknownPin, amp_data = UnknownPin;
  int camera_data[8] = {-1,-1,-1,-1,-1,-1,-1,-1};
  int camera_xclk = UnknownPin, camera_pclk = UnknownPin, camera_vsync = UnknownPin;
  int camera_href = UnknownPin, camera_sda = UnknownPin, camera_scl = UnknownPin;
  int camera_reset = UnknownPin, camera_pwdn = UnknownPin;
};
}
