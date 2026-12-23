# RC2-native.1 验收矩阵

候选状态。原始记录在 docs/evidence/native1。PASS 仅针对表中环境。签名包的独立抽检放在同版 Native1-Evidence.zip 的 release-check.log，避免签名后再修改包内内容。原 RC2-health.1 记录仍在 RC2_HEALTH_ACCEPTANCE.md。交付包的 source_commit 对应版本标签 v1.0.0-rc.2-native.1，未修改应用版本或数据格式。

| 对象 | 状态 | 实际证据和边界 |
| --- | --- | --- |
| 既有部署 | PASS 继承 | 首装基线、原 2 核 2 GB Ubuntu 升级及重启、Debian 恢复、旧版本回滚记录保留，本轮未重跑 |
| 新包生产安装 | BLOCKED | 本地 VFS 余 266399744 B，容量预算 9357544108 B，未导入新镜像。预算为同卷估算，非实测最低配置 |
| 安装预检 | PASS | capacity.log 中 5 项；capacity-gate.json 退出 2，无清理。wizard.log 四种命令与非法域名拒绝。签名镜像复用在 VERSION 输入不同的负例被拒绝 |
| Swift WSS | FAIL → PASS 实验室 | 早期有 HTTP 404、Linux curl 清理异常。现 DNS、IP 各注入一次握手后 ready 前 1001 关闭，恢复后只发送一次业务消息，各组 3 次供应商夹具调用中 DeepSeek 仅 1 次。voice.log 两个进程均正常退出 |
| Windows ECO | PASS Linux Tk / BLOCKED Windows | 重现握手超时 2/5，改用单循环 TLS 与收发后 5/5。登录、流式文字、刷新任务和记忆、退出、拒绝/确认两次提议共保存一条。见 tkafter、task-tool、voice 日志。原生 Windows、Inno、PyInstaller 待验 |
| Windows DeskBox | PASS 交叉编译和网络层 / BLOCKED Windows | 241 文件，17 个警告，0 错误。旧 Mono IP 探针曾超时，本轮两地址均成功，偶发超时根因未独立确认。Mono C# 客户端登录、新项目、创建/完成工程任务、WSS 和退出，Swift 再读取，Python 读回同一项目。见 finalwin、voice。WinForms 交互及工程软件现场未验 |
| iPhone ECO、DeskBox | PASS 仅软件 / BLOCKED Xcode 和真机 | 两项目源文件解析，Swift 6.1.2 的 Linux Foundation 网络层编译。Swift 完成个人及工程任务、读记忆、测试音频上行 8 帧、返回 3840 B。无 Apple SDK，未验证编译签名、麦克风采样、音频播放和后台中断。Linux 探针的 WSS 升级头和共享无凭据会话仅用于 FoundationNetworking |
| TLS | PASS 本地 / BLOCKED 公网 | 独立临时根签发 DNS:localhost 或 IP:127.0.0.1，HTTPS/WSS 不受信根与错误 SAN 共拒绝 8 项。新增宿主 Caddy 2.6.2 双入口实际代理与鉴权，proxy.log。公网域名、真实 IP、ACME 续期及移动网络待验 |
| 模型管理 | PASS 仅协议 / BLOCKED 真实供应商 | 沿用原有服务端密钥库和后台。provider.log 测费用拒绝零外发、流式文字、蓝色块视觉回执和待办提议；guard.log 验证无自动写入。external 在测试中仅代表选择真实适配器，目标为环回合成 SSE。未请求真实厂商，等待授权账号、费率、预算和样本 |
| ESP32-S3 | PASS 模拟 / BLOCKED 实物 | provider.log 两轮 16 帧，返回 7680 B，合成首音频 42.298 ms，320×240 图像往返 87.327 ms，重连 92.041 ms。等待用户已验证的音视频程序、GPIO、型号、分区及实物 |
| ESP8266 | PASS 模拟 / BLOCKED 实物 | 出站 WSS、telemetry 限权、重连重发、重复确认、媒体拒绝。identity.log 检查两种离线身份文件结构、0600 和禁止覆盖。等待实际模组、CA、LittleFS 和网络 |
| 家庭节点 | PASS 隔离 / BLOCKED 飞牛 | provider.log 真实本机 WSS，同一节点重新上线，约 2 秒的观测间隔受轮询精度限制，记忆去重。继承原隔离目录 204800 B 附件 SHA-256、冲突与备份恢复。等待授权空白 NAS 测试目录、PG 运行环境和异地副本 |
| 生产门槛 | BLOCKED | 未购买服务器，未连接生产 NAS，未烧录设备。新包的 Docker 全新首装、开机启动及端到端升级仍待具备容量的独立环境 |

## 3 Mbps 记录

复用 link.log。两个连接在每个方向共享 3000000 bit/s，TLS 密文字节排队，上传 481077 B 合成 PNG 期间收到首段。各一次，12 个文字分片。未叠加公网 RTT 或随机丢包，不据此推断生产分位数。

| SAN | 首段 ms | 对话完成 ms | 上传完成 ms | 载荷 Mbps | 超时 | 强制断线后就绪 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| localhost | 40.05 | 1077.15 | 1423.81 | 2.703 | 0 | 79.30 |
| 127.0.0.1 | 27.83 | 1060.60 | 1392.28 | 2.764 | 0 | 66.54 |

## 复核入口

在独立副本 source/ECO-Cloud 或 Git bundle 工作树运行。Python 3.12 安装 requirements.lock，使用 OpenSSL 3。执行 python -B -m tests.native_lab 跑限速实验，python -B -m tests.field_lab 跑配对和隔离节点，python -B -m tests.protected_proxy 跑 Caddy 代理，node tests/setup_commands.mjs 核对向导。未配置真实密钥或生产数据库的隔离测试机方可运行。

本轮跨语言构建环境为 Linux x86_64，Swift 6.1.2、Mono 6.12、.NET 4.8 引用、GCC、bubblewrap、Xvfb。指定 NATIVE 为独立临时目录并将组装后的两端源码放到其 build 下。MONO_PATH 指向 Mono 4.5 运行库目录，NET48_REF 指向 4.8-api，SWIFT_USR 指向 Swift 的 usr 路径。使用 bash tests/native/build.sh、bash tests/native/deskbox-build.sh、python -B -m tests.native_clients 和 python -B -m tests.tk_tool。私有 CA 仅在进程环境、临时 Mono 用户目录及 bubblewrap 子进程内使用。合成口令只走子进程标准输入。Xcode 实机步骤见 NATIVE_RC2.md。
