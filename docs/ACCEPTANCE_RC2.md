# RC2 验收矩阵

本表冻结于候选构建时。归档生成后的复验记录另随包交付。PASS 仅表示该行指定环境和范围通过。

| 状态 | 场景 | 环境或证据 |
| --- | --- | --- |
| PASS | 解包签名、篡改单和包被拒绝 | tests/test_release_guard.py 和受管安装演练 |
| PASS | 预构建镜像、预置 Docker 的新实例、管理员登录、同版本重跑 | Debian 13 隔离容器，原磁盘耗尽已修复 |
| BLOCKED | 最终归档在纯净 Ubuntu 24.04 首装至开机自启 | 首次测试发现 Docker 29 标识差异并已修复，最终验收须看包外报告 |
| PASS | 单域和分域参数、WSS 地址过滤、配置失败回退 | tests/test_server_setup.py |
| BLOCKED | 公网 DNS、真实 HTTPS/WSS、证书续期、远端主机重启 | 需获授权的域名及独立目标服务器 |
| PASS | 管理员模型配置、轮换、加密保存和权限 | tests/test_model_admin.py 及浏览器实测 |
| PASS | 真实环回 HTTP SSE 转接到登录 WebSocket | 合成 OpenAI 兼容响应，无外部费用 |
| PASS | 合成媒体、预算、超时、打断、同厂商回退 | tests/test_intelligence.py |
| PASS | 工具提议无自动写入 | 复用 ECO 上游函数调用缓冲区，仅允许 suggest_task |
| BLOCKED | 真实 DeepSeek、语音、视觉及外部费用核算 | 需可用账号、授权数据和费用上限 |
| PASS | 三端 Web 登录、项目及生活任务跨会话同步 | Chromium 1920×1080 和 430×932，独立 Python SDK 会话 |
| PASS | TypeScript SDK 合约 | npm --prefix packages/sdk-typescript test |
| BLOCKED | Windows 两个原生客户端与 iPhone 实机 | 可执行 scripts/client-check.py 辅助联调，仍需真实终端和上游客户端集成 |
| PASS | ESP32-S3 半双工、分帧、单图与重连 | 模拟器回环，2 轮、16 帧上行、7680 字节下行、320×240 单图 |
| PASS | ESP8266 交叉编译和诊断协议模拟 | 目标 esp12e，拒绝音视频，命令重发和 ACK 去重 |
| BLOCKED | 实物设备、原接线、分区、证书及音视频 | 需真实板、已验证固件及接线，不自动烧录 |
| PASS | NAS 协议出站 TLS、断连、重连、去重、冲突 | 隔离本机 Home Node，tests/test_node_link.py |
| BLOCKED | 飞牛 NAS、外网中断和异地备份 | 需授权现场与独立灾备介质 |
| PASS | RC1 真实旧实例升级、故障注入恢复、显式回滚、升级前自动快照 | Python 原生受管实例，tests/upgrade_drill.py |
| PASS | 配置与密钥加密恢复、业务目录迁移、原实例回读 | 隔离临时目录合成任务，真实 SQLite |
| BLOCKED | 跨供应商服务器正式切换 | 需双机、独立存储、停写窗口和切换确认 |

未连接工业控制现场。Windows 专用操作保留原有权限边界。完整采购门槛未通过。
