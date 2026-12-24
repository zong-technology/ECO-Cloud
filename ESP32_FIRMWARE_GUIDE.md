# ESP32-S3 终端开发与验收

Arduino 草图位于 [esp32s3.ino](firmware/esp32s3/esp32s3.ino)。默认入口启用 USB 串口诊断及已配对设备的 TLS 网络链路；外围实际驱动需要与已验证接线匹配的 `VerifiedMedia`。现有用户设备、Flash 和分区未改动。

## 源码与配置

| 文件或对象 | 行为 |
| --- | --- |
| board_config.h、pins.h | 版本化板级信息和待核引脚 |
| audio_config.h、camera_config.h、network_config.h | 分帧参数、音量上限、图片上限、WebSocket 通道和退避 |
| AudioInput、AudioOutput、Camera、BoardMedia | 手工启动、即时静音、单帧图片、释放 DMA、采图提示的板级契约 |
| DeviceIdentity、Network | 使用独立设备令牌、证书和 WSS；断线清空整轮资源 |
| EventManager、PlaybackBuffer | 半双工状态、帧序号、有界播放队列、音量限制与播放结束释放 |
| PowerState、FirmwareUpdate、Diagnostics | 提供只读分区/内存检查及可升级条件评估 |

固定构建配置使用 PlatformIO espressif32 6.10.0、WebSockets 2.7.2、ArduinoJson 7.4.2。Arduino IDE 可用同一草图，芯片包版本须与已经验证的目标板配置逐项核对。编译目标使用 S3 通用板支持、16 MB Flash 与 OPI PSRAM，供构建验证；真实 Flash 模式、分区和 USB 菜单以原可用工程为准。编译命令只构建产物，不上传。

```sh
pio run -d firmware/esp32s3 -e eco_s3_diagnostics
python -m unittest tests.test_intelligence_firmware -v
```

## 协议联调

设备 NVS 的 `eco-device` 命名空间保存用户通过 USB 本地设置的端点、WLAN、信任 CA 和 Cloud 设备令牌。使用受控串口终端，关闭历史记录与串口日志。配置 JSON 的必需字段为 `cmd=provision`、`ssid`、`wifi_password`、`host`、`port`、`ca_pem`、`token`、`ntp`。这里的 token 来自 Cloud 设备注册/配对，CA 为信任的服务器 CA 证书。写入成功提示 SAVED_RESTART_MANUALLY。NVS 由设备物理访问控制保护，芯片 Flash 加密及安全启动状态待实机审计。令牌泄露时在 Cloud 中吊销或轮换。

先观察诊断输出。使用本地串口发送一行 `{"cmd":"diagnostics"}` 显示只读分区容量、空闲堆和 PSRAM。注册适配器后 `listen` 启动经授权的单轮录音，`stop` 送出已收完整帧，`cancel` 立即停播并清理，`photo` 捕获单张，选填 `readback` 请求朗读。每轮可指定注册的模型和已授权模型 ID；没有用户本地操作时网络控制消息不能启动麦克风或拍照。

实际媒体适配应提供 `verified_media.h` 的 `VerifiedMedia : public eco::Media` 并显式编译启用 `ECO_VERIFIED_MEDIA`。保持已测引脚与音频槽宽、相机初始化参数，分开存储板级修订。输入驱动将本机采样适配为16 kHz 16位单声道。输出按云端反馈的采样率配置或重采样。采集应显示已验证的物理提示，输出 DMA 使用非阻塞写入并上报排空。当前协议缓冲和半双工模式可避免采音时播放，真实回声抑制、VAD、壳体声学和 FreeRTOS 调度仍待板级验收。

## OTA 与回退

诊断可读出实际运行分区及候选 OTA 槽大小，代码无刷写入口。获得原固件、分区表、已知可恢复的备份后，先在同型号备用板复核双槽、镜像签名及目标型号、供电稳定性、启动确认和断电回滚。分区与数字签名验证未在实板完成前保持手工确认，保留原板原固件。固件尺寸只有与实际目标工具链产物配对才有意义。

## 验证范围

主机 C++ 回归覆盖播放缓冲、序号、限幅、未知引脚与默认能力关闭。独立 Python 模拟器通过实际环回网络验证音/像协议。主机回归、服务端模拟、交叉编译与真实板级通电验收分别列入 [测试报告](TEST_REPORT.md)。

PlatformIO 的 ESP32-S3 目标已交叉编译通过。espressif32 6.10.0 构建报告程序段 883453 字节、静态 RAM 74316 字节。用于编译的分区目标与实际设备分区仍须独立核实。
