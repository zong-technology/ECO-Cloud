# 版本与验收证据

**当前为候选，未获生产放行。** 只把实测结论归到实际受测版本和环境。本次只做文档固化、历史文件验签及离线恢复验证。未发送模型请求或更新 Docker。

## 模型阶段

| 对象 | 结果 | 证据和范围 |
|---|---|---|
| 冻结代码 `6460aa0afb52ab69d88b528b76fd814c8920396e` | PASS 本地 | [25 项测试](evidence/model-round1/unit.log)，20 项限额联调与 5 项关联回归，29.152 秒。包括名单、请求上限、预算与 Token 预留、并发、超时、跳转、异常计费、撤销、中断锁定、重启、管理权限 |
| 新后台 | PASS 本地 | [构建](evidence/model-round1/build.log) 和 [Chromium](evidence/model-round1/browser-final.log)。1440×1000、430×932。人工刷新、手动 ID、普通、流式、审计和撤销用合成上游。初次编译遗漏登录参数、早期流式身份传递问题已修正 |
| ECO / DeskBox | PASS 协议，实机 BLOCKED | [日志](evidence/model-round1/protocol-final.log)。ECO 在 Linux 使用真实 Python 登录代码及 SDK 连接本机 HTTPS/WSS。DeskBox 按 C# 报文回放，未执行 Windows 程序。5 个列表和对话事件来自模拟供应商，8/1 Token 与毫秒数是夹具值 |
| 上轮网关外发 | BLOCKED | [当时摘要](evidence/model-round1/real.json) 与 [原报告](MODEL_ROUND1.md) 为当时阶段的 0 次外发记录，不能代表最新跨会话总数。旧报告的供应商硬限额前置已被用户取消，现有代码仍检查 |
| 独立 API 实测 | 用户报告实测，非模拟，未独立复核 | 用户补充 **3 次、合计 84 Token**。无逐次原始回执、模式、分模型输入输出、首字时间、成功状态或账单细分。不能归到两个模型任一项，不能冒充网关验收。整轮剩 **7 次**，¥1 上限不变，余额未核实 |
| 真实云网关 | BLOCKED | deepseek-v4.1-flash、glm-5.3-flash 普通与流式各一次、真实列表、配置切换、首字、用量、账单均需按 [NEXT.md](NEXT.md) 核实。不得沿用旧 0 次重新计数 |
| 对应新版源码的 Docker 镜像 | 未构建、未签署、未验收 | 6460aa0 仅有更新源码、已编译 Web 与签名交付清单。原生安装包、旧容器不含新联调能力。真实网关完成后再构建 |

## 历史版本

| 版本 | 状态和实测范围 | 证据 |
|---|---|---|
| RC1 → RC2 | PASS 限原生隔离环境。升级、故障注入、快照、回滚、合成数据 SQLite 迁移。旧 RC2 `777a0e3` 整机重启曾 FAIL，4 次 5 秒探针超时 | [RC2](ACCEPTANCE_RC2.md)、[探针对照](RC2_HEALTH_ACCEPTANCE.md) |
| RC2-health.1 `f17daf6` | PASS 原机修订、重启、迁移及对应客户端检查，保留 5 秒探针，未采用 25 秒实验。不能外推到新版镜像 | [原报告](RC2_HEALTH_ACCEPTANCE.md) |
| RC2-native.1 `1f5889e91a8172cef2916777469416f4b653224c` | PASS 本机容量预检、向导、受控域名和 IP 证书正反例、3 Mbps 限速链路、客户端网络层。ESP32-S3 与 ESP8266 为模拟，NAS 为隔离节点。Swift WSS 为 Linux Foundation 网络层 | [验收表](NATIVE_ACCEPTANCE.md)、[实测日志](evidence/native1/)、[分端说明](NATIVE_RC2.md) |
| 原镜像 QA 分支 `qa/native1-ubuntu`，`e94babe10a043eac5cecd1710a8a4ba61126e179` | PASS 实际 Ubuntu 虚拟机单机首装、整机重启、原盘恢复。该后续记录补齐 native.1 旧报告中的新机缺口 | 检查点内 Native1-Ubuntu/REPORT.md、Native1-Ubuntu-Evidence.zip，或执行 `git show e94babe:docs/NATIVE_UBUNTU_ACCEPTANCE.md` |

Ubuntu 24.04.5 x86_64、QEMU TCG、2 vCPU、2 GiB、40 GiB、无 swap。Docker 29.10.2 和 Compose 5.8.1。安装 829.64 秒，CPU 平均 68.63%、峰值 100%，内存峰值 494.94 MiB，根盘峰值 3.457 GiB。整机重启后 HTTP 229.234 秒、Docker healthy 233.99 秒，8 次冷启动拒绝后连续 4 次成功，0 次超时。原进程中断后原盘再启动，216.74 秒完成原管理员、5 条记录、245,760 字节附件和加密测试配置读回，0 OOM。两次启动独立计时。测试配置为零预算，未验证供应商。旧内存盘中的虚拟机已丢失，实测证据保留。不得将软件虚拟机指标外推为云机最低配置。

**未解决的真实验收**包括 Windows 原生、iPhone/Xcode、ESP32-S3 实际接线和音视频、ESP8266 实物、飞牛 NAS 出站与异地恢复、公网 DNS/IP、证书续期及真实模型账单。当前不执行。以每个版本的证据为准，不以历史 PASS 代替新版验收。

## 独立归档定位

- 原签名完整 ZIP 为 Native1-Ubuntu/ECO-Cloud-RC2-native.1-full.zip，SHA256 为 `470a4b83dd55202ccd49c92af65ffa9022e4d0ba90192b3182eaf0a06cc0f4f7`。含原应用、客户端源码、工具与部署材料。原包不重签、不覆盖。
- Native1-Model-Round1/Native1-Model.bundle 保留 6460aa0 的原始历史。检查点根目录 ECO-Cloud-checkpoint.bundle 另含最新文档、原 QA 分支与历史标签。各自清单独立，签名公钥文件 SHA256 为 `c54f4d111c2609bd296e8b20ce8bf1c5ee026ed5ec48629538c2c0e0d28b9970`。
- 校验及空目录恢复步骤见检查点 RESTORE.md，结果见 RECOVERY.log。恢复检查仅核对 Git 对象、文档差异、历史验签与证据，不启动业务、不触网。
