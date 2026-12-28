# Aveia Cloud 当前开发状态

## 2026-12-28 · P0 本地交接

[项目状态与待推队列](docs/PROJECT_STATE.md) · [验收表](docs/ACCEPTANCE.md) · [下一步](docs/NEXT.md)

`89279df` 之后的网关与身份增量已纳入锁定头 `a969617`（183 项）。改名和打包至 `10b4422`，独立 workflow 至 `3ca0306`。Linux 本地 191/191，含分支 84.78%。未签名的 `aveia-cloud-1.0.0-rc.2.tar.gz` 已产出，解包回环通过。Docker 调度为模拟，托管 CI 未触发，生产放行及新包实机验收 BLOCKED。旧包、旧提交的验证结果只对应原版本。

## 历史记录 · Cloud 第二批

以 cd00d9e 为基线。c46df59 收紧检索与当轮记忆授权，26f0bde 增加工程检查、UTC 处理与打包过滤。[隔离实测](docs/evidence/p0-core/cloud-next.md) 从 134 过、0 失败、5 跳过到 151 过、0 失败、0 跳过。覆盖率 84%。PostgreSQL 16.2 与 .NET 8 Reader 均为本地实测。模型仅用模拟传输和离线夹具。

CI 工作流单独本地保全，未推送。GitHub 运行与 Dependabot PR 待验。Windows、飞牛、公网和跨版本实机回退 BLOCKED，DeskBox 现场交互仍为 FAIL。没有新发行物，未放行。见 [NEXT](docs/NEXT.md)。下文为历史记录。

## Cloud 整合第一批 · 未发布

从 37a64fd（父提交 8c3c904，P0-D1）建立本地独立分支 agent/codex/cloud-integrate-20261227-0323。代码 b3a0ae0 完成已存授权校验、检索边界、记忆隐私与引用、队列脱敏和死信处理。原 v1 嵌入引用仍为空，未引入旧快照向量索引。暂存表增加两列，见 [升级边界](HOME_NODE.md)。

[隔离验证](docs/evidence/p0-core/cloud-integrate.md) 的基线为 121 通过、0 失败、5 跳过，修复后 134 通过、0 失败、5 跳过。CI、Windows、飞牛及跨版本实机回退 BLOCKED。无新安装包或镜像。DeskBox 现场交互仍为 FAIL，后续见 [NEXT](docs/NEXT.md)。下文保留历史状态。

**历史 P1-A** 正式 Windows 源码接入、资料备份与恢复、安装包构建和隔离验证见 [验收矩阵](docs/P1A.md)。Windows 与飞牛实机待测。下文为前期快照。

**RC2-native.1 候选，未通过生产验收。** [安装与各端配置](docs/NATIVE_RC2.md) · [实测与阻塞](docs/NATIVE_ACCEPTANCE.md)。保留 health.1 部署记录。应用镜像构建输入相同，新增预检、原生端和现场工具。


Cloud 版本 `1.0.0-rc.2`，独立分支 `development/v1`。仓库历史记录每次开发基线，发行清单记录实际版本 SHA。

RC2 新增服务器部署和模型配置向导。默认单域名覆盖三套客户端和 API/WSS，保留五域名及家庭节点部署方式。详细入口见 [部署文档](DEPLOYMENT.md)。

P0 对照了 ECO 的 main、Alpha 与实体化分支，DeskBox 的 main、V5 P0 与较新的 V5 Recovery。上游完整引用见 [版本清单](manifests/upstream.json)。读取两套 AGENTS、项目状态、接口及架构。DeskBox main 缺少根级 AGENTS，依 V5 开发分支指引执行。原型 ZIP 未找到。上游 ECO 串口电子眼的代码只证明显示实验入口。

| 来源 | 审计所见 | Cloud 处置 |
| --- | --- | --- |
| ECO 实体化 4ec114d | 环回 FastAPI、SQLite、文本模型、记忆、待办周期、局部 Agent 提议、浏览器语音 | 复用模型流、上下文、词法相关性、提醒、语音形象。新业务库支持只读导入旧库部分数据 |
| DeskBox Recovery 9000764 | .NET Framework WinForms、项目与 Tag、Agent/MCP、FHX、PLC、仪表和验证 | 引入 .NET 离线解析核心和限定数据导入。服务端增加版本化授权和独立工程台账。Windows 专用能力继续由上游提供 |
| Cloud | 独立运行职责 | 网关、数据库边界、家庭连接、离线同步、三客户端、灾备和运维入口 |

进入 P8 本地验收，查看 TEST_REPORT.md 与 FEATURE_MATRIX.md。真实 NAS、生产域名、设备、模型账号与原有代码分支未参与上线作业。

## RC2 断点
P0 已在隔离的 Docker VFS 环境验证签名包导入、管理员登录、在线配置重载、零预算拒绝及重复执行。首次重载曾耗尽存储，改用运行中的容器校验，通过后再替换无状态服务。P1 新增管理端模型编辑、密钥轮换和全站限额。回归中发现目录重读类型不匹配，修复后管理员权限、保密、并发修订、回环 SSE 转 WebSocket 三项测试通过。全新 Ubuntu 虚拟机与最终发行物另验。

P2 已验证管理台 16 个浏览器场景、独立 SDK 会话、设备和网关受影响路径。ESP8266 只读诊断目标已在 PlatformIO 交叉编译，Flash 436099 字节、静态 RAM 30752 字节。新增独立的 light_devices 扩展表保留原设备权限。仅使用合成任务、项目和本地供应商回环。真实硬件与原生终端测试仍需授权环境。

P3 阶段已冻结 RC2 候选。受影响模块 31 项、Web 16 个场景、TypeScript SDK 3 项、原生升级与恢复 5 组动作通过。详细状态见 docs/ACCEPTANCE_RC2.md。包外报告记录最终归档验证和 Ubuntu 隔离机结果。仍需单独验收真实终端、付费供应商、真实网络及异地恢复。

## RC2 健康探针修订断点

旧包 `777a0e3` 重启探针失败，禁止视为验收通过。签名修订标签 `v1.0.0-rc.2-health.1` 指向 `f17daf6`，镜像内容不变，探针上限仍为 5 秒，实际修订状态以 [独立验收报告](docs/RC2_HEALTH_ACCEPTANCE.md) 为准。归档后新增迁移验证工具与补充文档，Git bundle 同时保留修订标签和最新分支。

原 Ubuntu 虚拟机独立磁盘层完成升级与整机重启，受管实例双重检查通过。Debian 独立迁移目标首次因 VFS 空间不足未启动，腾出空间后在原恢复目录启动并读回数据，测试后移除临时容器保留恢复数据。新测试入口为 scripts/acceptance-check.py、tests/after_migration.py、tests/browser/restored_web.py 和 tests/test_restored_node.py。6 个恢复后的浏览器场景、双 SDK、两种设备模拟与 WSS 节点隔离恢复通过。真实供应商、端侧和现场环境 BLOCKED。后续优先完善 VFS 磁盘容量预检并逐项核对实机条件。
