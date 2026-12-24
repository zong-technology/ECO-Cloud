# ECO 设备协议 1.0

每台设备通过授权配对领取独立令牌。设备发起 WSS，服务端验证令牌归属、期限、角色、能力和吊销状态。设备 `/ws/v1/device` 支持心跳、单轮语音和用户触发的单张图片。浏览器或设备可使用 `/ws/v1/voice`，文字用户使用 `/ws/v1/chat`。主机参数随部署配置。协议 1.0 的数据字段见 [消息类型](backend/intelligence/contracts.py)。

HTTP 客户端发送 Authorization Bearer 头。浏览器 WebSocket 依次提出 `eco.v1`、`bearer.<session>` 两个子协议，服务端只回选 `eco.v1`。令牌不进入 URL。未认证客户端无法打开通道。设备角色不能访问管理、用户或其他设备数据。

| 方向 | 控制消息 | 状态与回执 |
| --- | --- | --- |
| 云 → 设备 | ready | 握手成功，IDLE |
| 设备 → 云 | hello，选填 firmware；或 ping | hello 或 pong，附当前状态，更新最近在线时间 |
| 设备 → 云 | start | 主动启音，协商格式并收到 LISTENING 才送音频 |
| 设备 → 云 | 二进制帧 | 顺序校验后写入临时 WAV；错误复位并清理本轮 |
| 设备 → 云 | stop | PROCESSING，依次收到 transcript、多个 delta、SPEAKING |
| 云 → 设备 | 二进制帧 | 本轮 TTS，SPEAKING 消息给出输出采样率 |
| 云 → 设备 | done，随后 IDLE | 客户端播放队列和硬件缓冲排空后释放播放资源 |
| 设备 → 云 | cancel | INTERRUPTED、IDLE，客户端立即停止采集/播放并丢弃旧帧 |
| 设备 → 云 | capture | 用户主动拍照，服务返回 camera(active=true)、CAPTURING |
| 设备 → 云 | JPEG 或 PNG 分块 | 最后一块触发 camera(active=false)、PROCESSING、vision、done；显式 readback 开启语音 |
| 任一方 | 断开 | 取消任务、丢弃临时音频、图片和本次上下文，重连后重新取得 ready |

所有服务端 JSON 事件携带 `protocol=1.0`、`request_id`。二进制帧使用 WebSocket 的有序、可靠传输，每轮每方向从零编号。客户端可在 JSON 显式发送 `protocol`，无法识别的版本会收到 `PROTOCOL_VERSION`。控制消息每秒最多20条，每连接默认90秒空闲超时。保持设备在线时可以15秒发送一次 ping。云端最多开放12个媒体/聊天会话，同时最多3个模型操作。

## 音频

输入为单声道、有符号16位小端、16000 Hz。每帧320个样本，持续20 ms，前缀4字节大端序号，合计644字节。录音上限1500帧，最长30秒。序号不连续拒绝整轮。云端分帧写入系统临时文件，在停止后上传 WAV，再检索获准记忆、流式输出文字并分块接收 TTS；未配置提供方时返回带测试标识的音频传输回执。输出格式相同，采样率由 SPEAKING 消息协商；最后一包可能较短。实时增量 ASR、AEC 和自动打断尚未实现。

```json
{"type":"start","sample_rate":16000,"channels":1,"encoding":"pcm_s16le","model":"local-test","asr_model":"local-test","tts_model":"local-test"}
```

测试信号由模拟器生成。真实录音只有本机明确操作后开始。向外部 ASR、文本和 TTS 提供方发出本轮请求均须在 `authorized_models` 标明服务编号。应让用户在界面中知道将由谁接收语音/文字。设备本身只持有 Cloud 令牌。

## 图片

```json
{"type":"capture","bytes":4832,"model":"local-test","question":"看看这个是什么。","readback":false}
```

上例长度换成真实文件字节数。分块使用4字节大端序号和至多16384字节数据。单张最多512 KiB、四百万像素，拒绝动画与非 JPEG/PNG。去除 EXIF，归一到最长边1024再送到声明 vision 的模型。拍摄提示由本地驱动在采图前开启；云端另外发接收状态。默认处理后释放。若用户明确要求保存，登录用户经 `POST /api/v1/eco/vision/photos` 提交文件和 `confirmed=true`，可用 Idempotency-Key 恢复提交。返回图片 ID 可读取或带版本删除。保存与识别独立，NAS 离线时返回真实错误。

## 复现

在已启动的本地服务创建测试设备，安全注入其 `ECO_SIM_DEVICE_TOKEN` 后运行以下命令。把端口换成本地配置。

```sh
python -m firmware.simulator --base ws://127.0.0.1:18610
python -m unittest tests.test_intelligence -v
```

模拟器经独立 TCP 连接发送两轮共16个合成 PCM 帧、主动取消、单张320×240 JPEG、心跳和断线重连。检查返回音频序号、实际字节数、图片尺寸和测试模型标记。报告中的音频延时从 stop 到收到首个音频数据包。真实麦克风、真实拍照、真人语音与喇叭出声仍需分别测试。

## ESP8266 只读状态
新建设备时传 `{"kind":"device","profile":"esp8266","name":"轻量终端"}`。服务端持久化此能力限制，重连或改报固件名都不会授予音视频权限。普通 ESP32 保持原配置。设备通过 WSS 和 Bearer 认证。登录发送 `{"type":"hello","protocol":"1.0","firmware":"eco8266-rc2"}`，等待服务端回传 capabilities 为 telemetry。每 20 秒 ping。收到 `{"type":"command","action":"report_status","id":"…"}` 后，用该 id 作为 request_id 发送 `{"type":"status","request_id":"…","free_heap":24000,"rssi":-50,"uptime":500}`，等 ack。重复请求保留第一次样本。未确认的命令可在有效期内重连取回，过期后需所有者重新发起。没有继电器、GPIO 写入或通用控制命令。

PlatformIO 工程在 firmware/esp8266。交叉编译目标为 esp12e，仅作为兼容性编译环境，实际模组、分区和安全存储待核实。现有 LittleFS 中的 `/identity.json` 需由获授权的设备维护者在本地提供 ssid、wifi、host、port、ntp、token 和 PEM 格式 ca。代码关闭自动格式化并校验证书，缺少配置时保持待机。该文件包含设备凭据，不得放入源码、构建包或普通备份。未对实板刷写，普通 Flash 存储的物理读取风险须在投产前评估。
