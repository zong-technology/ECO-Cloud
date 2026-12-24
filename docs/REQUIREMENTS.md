# ECO Cloud V1.0 完整需求基线

本文是目标和约束清单。实现状态只看 [分版本验收表](ACCEPTANCE.md)，调度只看 [NEXT.md](NEXT.md)。原始需求下列各项继续有效，后续用户限制优先。P1-A 基线 35b2b58，新增要求见本文末尾。所有代码、配置模板、脚本、中文说明、日志和发行物必须可独立携带。禁止只交方案、占位页面、假操作、假回复和推测数据。

## 1–3 职责、基线与边界

- 负责架构、全栈、数据库、嵌入式、运维、体验及测试。交付可运行源码、构建、自动化验证、恢复演练和真实反馈。当前为购买前阶段，不购机、不部署公网、不改生产、不额外消费。按阶段保存，单 Agent 顺序执行，优先 Astra High / Standard，节省额度不减功能安全和验证。
- 先审 zong-technology/ECO、zong-technology/DeskBox 各自 AGENTS、最新分支提交、README 与架构，检查 feat/eco-embodiment-v1、feat/eco-alpha、codex/deskbox-v5-p0 及实际恢复分支。存在 ECO-DeskBox-Cloud-Lab-v0.1.zip 时解压分析。核实 ECO FastAPI、SQLite、记忆、任务、语音和 Agent，核实 DeskBox Windows、工程核心、Agent Runtime、MCP、项目、Tag 和分析。逐项记录复用、重构、保留、新增及锁定提交，缺失如实登记，独立模块继续。遵守 [上游清单](../manifests/upstream.json)，原库、稳定标签和数据只读，独立分支、可恢复历史。已过项不重做。
- ECO 为独立生活助手，DeskBox 为独立工程平台。前端、权限、数据、版本独立。只经正式版本化 API、事件和显式授权协作，禁止跨产品直接读写数据库。云端优先模块化单体，模块可后续拆分。

## 4–7 结构、环境与技术

- 六层为客户端、云网关、业务、AI、家庭节点、运维备份。云端含 API、WebSocket、设备、模型和 MCP 网关、ECO Core、DeskBox Server、Agent Runtime、认证、通知、OTA、Admin、Home Node Connector。家庭端含主动出站 Home Node、PostgreSQL、pgvector、长期记忆、工程库、附件、图片、经授权的语音、版本、归档与恢复。支持迁往任意合适 Linux 节点。第三方模型走 API，云和 NAS 不跑大型推理，不依赖 GPU。
- 购买前测试为全新 Ubuntu 24.04 x86_64、2 vCPU、2 GB、40 GB、3–5 Mbps。正式目标 Ubuntu LTS / Debian、Docker Compose、4 vCPU、4–8 GB、60–120 GB SSD、5–10 Mbps。家庭飞牛 fnOS 为 N100 4 核 4 线程、6 GB 共享、约 1 TB、已有 Docker。保留原 ECO 测试容器、数据、Home Assistant 与 `192.168.10.250:18080` 内网用途，不主动连接、不独占内存。
- 家庭无公网 IPv4，不能依赖公网 IPv6、飞牛额外转发或常开 Windows。保留 nas.zhonging.top 既有解析，eco、deskbox、api、device、admin 子域及端口均可配置。支持可信域名和直接 IP 的 HTTPS/WSS，IP 必须有匹配 IP SAN；受保护 IP 管理可走 SSH 隧道。禁止关闭证书校验，禁止将真实地址硬编码为通用默认值。
- 兼容优先。Python 3.12、FastAPI、Pydantic、SQLAlchemy/Alembic 或现有迁移机制、HTTPX、asyncio、WebSocket；React、TypeScript、Vite、共享组件、响应式 PWA；PostgreSQL、向量扩展、轻量 SQLite、按需 Redis、NAS 文件系统、可选 S3。保留已验证 .NET 核心，评估跨平台，Windows 依赖留本机。Docker、Caddy/Nginx、OpenAPI、结构化日志、自动迁移和测试，依赖锁定。
- 独立 ECO-Cloud 包含三套 Web、分模块后端、家庭节点、Local Agent、ESP 固件、协议、Python/TS SDK、共享 UI、数据库迁移、部署、安装升级备份恢复迁移脚本、测试和中文文档。允许目录调整。ECO、DeskBox、Cloud、共享协议独立版本，兼容矩阵、升级策略、部署清单、上游 SHA 和锁文件入库。真实密钥与数据库不入库。

## 8–10 网关、家庭节点和记忆

- REST 前缀 `/api/v1`。health、status、auth、users、devices、eco/{chat,memory,tasks,reminders,voice,vision}、deskbox/{projects,tasks,files,events,tags,analysis}、models、notifications、backup、system。WebSocket 前缀 `/ws/v1`，chat、voice、device、home-node、events。明确请求响应模型、认证授权、统一错误码、request_id、必要幂等、超时、取消、限流、大小与并发限制、审计和示例。仅安全幂等操作按策略重试，本轮外部模型禁止重试。日志无隐私内容、凭据或完整录音。
- 家庭节点主动建立认证 WSS/HTTPS，配对注册、双向收发、心跳、ACK、超时、指数退避重连、顺序同步、版本与冲突、文件分块、断点续传、完整性、在线状态和离线恢复。仅白名单业务操作，禁止任意命令、SQL 和任意路径。数据库不暴露公网。离线时基础对话可用，明确记忆不可用，不虚报写入。可关闭有界加密临时队列，恢复按序去重，避免覆盖并提示解决冲突。
- 记忆覆盖短期会话、长期、偏好、生活事件、日程提醒、任务、知识、授权工程关联和设备记录。字段含 ID、用户、来源、类型、正文、摘要、标签、重要度、可信度、创建更新与过期时间、范围、嵌入引用、修订。增改查删、关键词和可选语义检索、排序去重、冲突、溯源、过期、确认、导出及永久删除。用户决定记忆范围，敏感内容不自动保存，按相关性和 Token 预算最小化上下文。

## 11 统一模型与最新第一轮授权

- 所有 AI 经服务器。DeepSeek 文本优先，扩展 OpenAI 兼容、其他文字、视觉、ASR、TTS、Embedding、Rerank。独立供应商适配，能力含 text、reasoning、vision、audio_input、audio_output、embedding、function_calling、streaming、structured_output。按实际能力、复杂度、成本路由。配置默认、切换、连通性、费用和 Token 日月限额、超时、限流、错误、降级、流式中断和压缩。不得未经授权跨厂商发送敏感内容。未配置时标明测试，禁止伪造。
- 后台统一管理供应商、API Base URL、Key、模型、能力、语音、视觉、工具、费率与预算。终端仅需服务器来源和身份凭据。GET /models 拉取真实 ID，人工刷新和手动输入，失败说明原因，保留手动设置，无无限轮询。发现不代表调用授权。白名单、限额、计数、审计、停用、撤销需跨重启持久化。高影响工具提议由人确认。
- **当前唯一授权范围**见 [NEXT.md](NEXT.md)。仅 `https://api.ccmax.lol/v1`，优先 OpenAI 兼容；仅 deepseek-v4.1-flash、glm-5.3-flash。安全环境 ECO_TEST_API_KEY 或服务端临时密钥，禁止正式 Key。供应商硬限额前置已取消，禁止自动充值。本轮用户改为仅按请求和 Token 硬限额授权，未知历史费用、价格或 1 元绝对费用证明不作为阻塞条件。费用未知时记为未知，不承诺绝对金额。原限 10 次外部 HTTP，用户随后单独授权全轮共 11 次，仅第 9 至 11 次分别复验 DeepSeek 普通、DeepSeek 流式及 GLM 流式。输入 10,000、输出 3,000，单次输出原限 256，复验限 128。独立实测已用 3 次共 84 Token，后续实测和剩余额度按 NEXT.md。只串行、统一预留计数，失败超时探测亦计，禁自动重试和替换、禁跨域与关闭 TLS。用量不明、费用异常或触限即停。两个模型分别一次普通与一次流式，缺项记录。用真实网关验证保存、切换、内容、首字延迟、流式、用量和错误，现有客户端接口兼容。只发极简合成文本，禁止历史、文件、音视频；负例仅模拟。不得故意超额。结束清除临时凭据，交付脱敏逐次摘要、Token、账单及状态。

## 12–14 设备、语音、视觉

- 沿用已验证 ESP32-S3，240 MHz、16 MB Flash、8 MB OPI PSRAM、Arduino IDE ESP32S3 Dev Module、USB。用户历史已测烧录、存储检测、麦克风、扬声器、短录回放、320×240 拍照、手机看图、Wi-Fi、局域网 HTTP 与本地 Python。曾沙哑、回放短、连续画面不稳，真实 AI 闭环待验。必须从通过测试的 .ino、模块、接线和引脚资料提取配置。未知明确列待核实，禁止猜 GPIO、驱动或改线。
- 板级配置独立可版本化，含 board_config.h、pins.h、audio_config.h、camera_config.h、network_config.h。抽象 BoardConfig、AudioInput/Output、Camera、Network、DeviceIdentity、EventManager、PowerState、FirmwareUpdate、Diagnostics。保留屏幕、灯、按键、触摸、传感器、其他板和 Linux 终端扩展。运动、电源扩展只模拟。ESP8266 独立轻量能力协商、配对、状态、重连、只读指令回执，无默认多媒体，保护 LittleFS。
- 半双工优先，显式开始、停止、取消、播放打断，单轮和连续多轮。麦克风分帧 → WebSocket → ASR → 授权上下文 → 模型流式文字 → TTS → 音频流 → 扬声器。协商格式，初选 PCM16、16 kHz、单声道，以实测为准。流式缓冲、释放、音量、噪声、削波、溢出、丢帧、抖动、采样率、回声、VAD、PSRAM、FreeRTOS 资源、状态和网络提示。IDLE、LISTENING、PROCESSING、SPEAKING、INTERRUPTED、OFFLINE、ERROR。禁止持续监听，回声处理验证后再做全双工。
- 主动单拍、状态指示、预览、压缩缩放、上传进度、识别问答、OCR、语音播报，支持“看看这是什么”“读文字”“记录物品”。默认临时处理，明确同意才存 NAS。不后台偷拍或上传。

## 15–18 工程平台、跨端及体验

- 先审 DeskBox V5 和真实版本。保留驾驶舱、全局项目选择、工作区、智能桌面、项目、任务、问题与事件、资料索引、文件版本、离线 PLC 与 DeltaV FHX、Tag、IO List、仪表、工程差异、FAT/SAT/IQ/OQ、工程 AI、Agent Runtime、MCP、权限审计。Explorer、文件打开、本地工程软件与 SDK、TIA Portal 保留 Windows。Local Agent 仅明确授权文件、离线解析、只读诊断与安全模拟，禁止工业网络暴露与真实 PLC/DCS 写入、启停、下载。
- ECO 经正式授权 SDK 查询项目进度、工程任务、待处理问题、事件、资料，创建普通待办、确认后记录问题，生成总结、日报、清单。区分生活和工程任务，确认项目和待写内容，返回真实编号。防越权、跨项目、重复、绑定错误、虚构执行和敏感泄露。
- Windows ECO 和 DeskBox 原生客户端、iPhone 两套 SwiftUI/Xcode 工程、Web、ESP 与 NAS 同一版本化协议，来源可配置，认证、回执、断线恢复。两端对话、语音及项目任务同步按产品能力实现，ECO 记忆与工具授权，DeskBox 项目、事件、文件和授权工程接口。真实环境和模拟分列。
- 统一设计语言、独立产品界面。明暗及系统主题、克制动画、触控、1920×1080 和 iPhone 15 Pro Max。ECO 首页、AI 对话、语音、视觉、记忆、任务、提醒、知识、设备、模型、DeskBox 联动、设置。DeskBox 驾驶舱、工作区、智能桌面、工程文件、任务事件、PLC、DCS、Tag、仪表、验证、AI 助手、MCP 与设置。每页独立业务操作及真实反馈，未实现明确标注。
- 独立 Admin 显示云、NAS、服务、CPU、内存、磁盘、流量、模型和费用、设备、用户、权限、日志错误、备份恢复、固件、软件、数据库版本、连接质量、耗时、失败率。只读指标及授权接口，不用无限制 Docker Socket 或命令。

## 19–23 交付、灾备、安全

- local、cloud + NAS、standalone、migration 四模式。compose.local.yml、compose.cloud.yml、compose.nas.yml、compose.standalone.yml，三份 .env 示例，install 和 start 的 sh/ps1，stop、healthcheck、upgrade、rollback、backup、restore、migrate、verify 的 sh，版本清单。新机单命令用预构建镜像完成依赖、容量、签名、健康和管理员初始化。中文图形向导，支持指定版本、固定摘要、重复执行、自启、异常恢复、失败回滚、卸载保留数据。检查依赖、权限、端口、Docker 实际数据卷空间和 inode，日志、错误、dry-run，不删原数据。
- 备份最高优先级。源码与上游、Git commit/tag、固件、Web、协议、SDK 和依赖锁；部署文件、代理模板、镜像摘要和可选离线镜像、迁移、构建；PostgreSQL/SQLite、业务数据、知识、附件、授权历史及非敏配置；密钥单独加密且恢复密钥异地。默认每日数据库 7 份、每周完整 4 份、每月归档 6 份，可调。升级、迁移或结构变更前备份。独立异地目标，同盘不同目录不算灾备。清单含 backup_id、时间、应用与数据库版本、源码提交、文件、校验、大小、验证结果。必须实做隔离恢复。
- 可携带 ECO-Cloud-Release-v1.0.0 发行包含 source、manifests、deploy、scripts、migrations、firmware、sdk、docs、checksums、VERSION、INSTALL、MIGRATION、BACKUP、RESTORE、ROLLBACK。换供应商、IP、系统、规格、域名、NAS、数据库、模型无需改核心。联网重建及离线镜像依赖两种方式。旧环境核查、完整备份、校验、新机独立安装、授权配置导入、数据恢复、节点连接、健康、模型、Web、设备协议、DeskBox、数据一致性，人工确认切换，保留原机回滚。不得自动销毁或覆盖。
- 版本涵盖 Cloud、ECO Core、DeskBox Server、Home Node、Windows、ECO Web、ESP、Schema、API。检查更新说明、兼容性、候选/正式通道、数字签名、摘要、备份、回滚和日志。ESP OTA 核实 Flash、实际固件大小、双分区及回滚、身份、型号与供电。分区未知或不支持时只分析备份，严禁改分区或自动刷写。
- HTTPS/WSS、独立用户设备身份、最小权限与 RBAC、独立令牌吊销轮换、服务端密钥、限流、文件权限与上传大小类型、审计、日志脱敏、数据导出删除、MCP 白名单、依赖检查、高影响操作人工确认。禁止任意远程执行、固定默认密码、私钥和真实 .env 入库。

## 24–29 测试与维护

- 面向单用户及少量授权用户，多端同时在线，无 GPU。控制常驻任务、轮询、内存、磁盘、上下文和费用。测空闲/峰值内存、CPU、API、WebSocket、NAS 读取、首 Token、首音频、图片上传、重连、数据库查询。域名和直接 IP 分别测试 HTTPS/WSS 正反例，3 Mbps 同传媒体和流式对话记录延迟、超时、重连。未测不估算。
- 30 项验收覆盖登录令牌、权限、记忆 CRUD、生活任务、项目关联、工程任务、跨项目、模型适配、模型超时故障、费用、NAS 连接/断开/重连、持久化、幂等、离线同步、冲突、文件上下行、连续 WS、ESP32 协议、音频、图像、设备重连、升级兼容、数据库迁移、自动备份、隔离恢复、新服务器迁移、回滚、交互与响应布局。模拟器与实机分开。缺环境提供可执行工具与中文步骤。
- 原阶段 P0 审计、P1 基础、P2 家庭数据、P3 AI、P4 硬件、P5 工程、P6 前端、P7 灾备、P8 回归交付。后续重点依次为一键部署、统一接口后台、多端联动、实测签名发布。以当前断点为准，不从头重跑。
- 保持根目录中文 README、AGENTS、ARCHITECTURE、CURRENT_STATE、DEVELOPMENT_PLAN、FEATURE_MATRIX、API_REFERENCE、DATABASE_DESIGN、AI_GATEWAY、ECO_DEVICE_PROTOCOL、ESP32_HARDWARE_PROFILE、ESP32_FIRMWARE_GUIDE、DESKBOX_MIGRATION、HOME_NODE、SECURITY、DEPLOYMENT、CLOUD_DEPLOYMENT、FNNAS_DEPLOYMENT、BACKUP、RESTORE、MIGRATION、ROLLBACK、TEST_REPORT、KNOWN_ISSUES、CHANGELOG 及本次三篇 docs。提供源码、可运行入口、配置、测试、脚本和签名包、SHA256、公钥、Git bundle、中文教程，各文件可独立下载。
- 每阶段底稿记录版本、阶段、实际新增、文件、复用、接口、数据库、实测、失败、未完、实机项、资源、风险、备份恢复、分支与提交、下一步和可运行下载物。标注已实现并测试、已实现未测试、模拟通过、等待硬件或 API、未实现、失败。按最新用户要求精简回复，不给虚假百分比，不以模拟替代真实验收。

## P1-A · 35b2b58 后新增 Windows 和飞牛 NAS 验收范围

1. 在锁定的正式 ECO 与 DeskBox Windows 工程继续开发。保留本机业务、人工入口及原数据。服务器可配置 HTTPS 域名或 IP，登录授权、聊天、记忆、任务、项目、文件同步按产品权限隔离。断网重连不能重发计费请求或不确定的写操作。
2. DeskBox「资料备份与恢复中心」支持多个授权目录、日期、周期、时段和手动触发。两种任务均支持开始、暂停、继续、停止、进度及失败记录。增量送至飞牛 NAS，保留变更时间、历史版本、断点与完整性证据。双方删除仅影响本端，永不传播删除。
3. 还原按目录、时间、版本筛选，区分本机缺失、内容修改、相同、NAS 独有。可选单个、多个和整目录，预览下载字节数，支持原位置和新电脑，默认不覆盖不同文件。优先直连 NAS，传输加密，最小权限，Cloud 管授权与任务状态。
4. 在临时目录与合成数据验证计划窗口、开始暂停继续停止、断开恢复、删后还原、冲突、校验和换机。交付中文 Windows 安装候选、回滚说明和脱敏证据。交叉编译、模拟、Windows 实机及真实飞牛单列。单 Agent 顺序提交，每阶段更新验收。禁止触碰生产、实机或重测 P0 模型。

P1-A 续跑要求（6d0a9c5 后补充）：支持跨进程、跨重启识别未完成的备份并从已校验的块继续，区分暂停、停止与异常中断。按版本和差异类型选择性还原。保留旧功能和数据，不传播任何端的删除。

P1-A · 32f12f3 后仅实现无人值守备份。Windows 任务与窗口独立，重启续跑、错过窗口有界补跑，最小权限凭据、持久命令、日志和失败提醒。不得跨端删除或覆盖冲突。仅合成数据验收退出、重启、断网、节点离线与错过计划；更新安装候选后才进入获授权的隔离实机验收。

## 长期核心开发与严格验收任务书（f408a9c 起）

本节与以上完整需求累积生效。冻结运行源码 c2407ab、发行检查点 22c46f4、现场工具 f408a9c。保留既有功能、原数据格式、升级、回滚、迁移和证据。以真实用户完整使用为交付目标。旧阶段仅做现场验收的限制由本次 P0 排程替代，原模型账本封存。

### P0-D · DeskBox 统一工程身份（第一优先级）

只在项目中心创建一次，创建时选择仅本地或启用云同步，本地项目离线可用。工程云端只做连接和同步配置，不重复建项。稳定 ProjectId 贯穿项目、任务、事件、文件、权限和版本。旧本机项目和已有云记录均能显式绑定，保留原 ID、数据、子记录和授权。禁止按名称自动合并。为离线修改保存有界持久队列、稳定操作 ID 和基线修订；重连按序重放，校验回执、去重、拒绝跨项目或跨账户操作。冲突显示差异并由用户裁决。保留备份、迁移预览及可逆回退，不传播删除。

### P0-E · ECO 自主执行（第二优先级）

以真实任务贯通意图理解、分解、检索、工具调用、执行、结果验证、回执与合理恢复。首批能力覆盖公开网络检索、经授权 GitHub 与文件读取、API/MCP、DeskBox 联动。用户不需要复制资料。每次按用户、项目、工具和资源范围授权，撤权立即生效，结果可溯源，记录脱敏审计与失败证据。仅有计划、提议、模型文字或虚构完成提示均不能通过。外部内容视为不可信数据，禁止任意命令、路径和凭据外发。

### ECO 长期交互与执行

类 Skydive 的实时文字和语音、屏幕感知、软件文件操作、浏览器自动化、键盘和鼠标。优先 API/MCP，缺接口时由已授权的 Windows 本地代理和 UI 自动化执行。多步骤任务可视、可暂停、取消、人工接管。敏感写入逐项批准，审计与回读校验。持续实测延迟、首响应、成功率、完成耗时及人工干预次数，以同任务、同条件超过 Skydive 为目标。无可比实测写 BLOCKED，不宣称领先。保留长期记忆、生活陪伴、任务提醒、主动跟进、流式语音打断、视觉、动态虚拟呈现。模型通过 API 使用，Cloud 协调，NAS 存储，本机执行。

### DeskBox 工程与资料保护

保留智能桌面、项目管理、驾驶舱、工程检索、Tag 及差异、仪表和验证记录。完善 TIA Portal 真实项目绑定、授权分析与编程（SCL、LAD、FBD、组态、诊断、仿真）、DeltaV/FHX、WinCC、OPC UA、Kepware、Modbus、PROFIBUS/PROFINET、PI/UFL。厂商软件和 SDK 留本机，生产系统隔离，未经授权不得触碰现场。
独立资料中心支持多目录、手动与日期/周期/时段计划、开始暂停继续停止、关闭 UI 后运行、重启接续与漏跑补偿。增量上传、断网续传、SHA 完整性、日志和失败提醒。按版本、时间和变更筛选，区分缺失、修改、相同、NAS 独有；单文件、批量、整目录、原位与换机恢复，预览字节数，防覆盖。Windows 和 NAS 删除各自独立，永不传播。加密、最小权限、NAS 优先直连。必须有真实设备证据。

### 体验与平台

ECO 提供专业聊天、记忆、工作任务、工具和可视执行界面。DeskBox 统一项目入口、独立备份中心、清晰授权和同步状态。根治重复创建、未自动选中、空列表无说明、按钮不可见、功能藏在设置、操作无反馈；多布局、高保真、深浅色、多分辨率及 DPI。新用户无需指导可完成任务。线框、静态图、空按钮和编译成功不构成体验验收。
Cloud 管理 API Base URL、自定义配置、模型发现与供应商切换，密钥仅服务端，HTTPS/WSS、身份与设备授权、请求转发及断线恢复。Windows、iPhone、Android、macOS、Linux、Web、ESP32-S3 与 ESP8266 按能力使用同账号、记忆、任务和授权工具。受限端只经可信授权执行端协作，不绕过系统限制。飞牛 NAS 存储备份，家庭无公网 IP 时主动加密出站。Linux x86_64 一键安装、验签、健康、升级回滚与迁移，2 核 2 GB 为实测目标。公网域名/IP 证书、真实服务器性能和实体硬件分别验收。当前禁止购云。

### 证据与续跑纪律

按 AGENTS.md 的单 Agent 和上下文门槛执行。每轮只推进一个可验证子阶段，先查版本和失败证据。逐项关联源码提交、条件、脱敏日志、截图、安装包及矩阵。实际通过、用户现场回报、隔离、模拟、失败、未测及阻塞明确区分。已验项目不重复，失败项修复后按原场景复验。未通过完整门槛不放行。每轮保存 Git 检查点、独立 bundle 及 NEXT。
