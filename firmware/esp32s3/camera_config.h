#pragma once
namespace eco {
struct CameraConfig {
  // 只描述传输上限；320×240 是用户报告的成功分辨率。
  static constexpr unsigned ReportedWidth = 320, ReportedHeight = 240;
  static constexpr unsigned MaxJpeg = 512 * 1024;
  static constexpr unsigned Chunk = 2048;
};
}
