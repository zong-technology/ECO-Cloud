# 当前开发状态

Cloud 版本 `1.0.0-rc.2`，独立分支 `development/v1`。仓库历史记录每次开发基线，发行清单记录实际版本 SHA。

RC2 新增服务器部署和模型配置向导。默认单域名覆盖三套客户端和 API/WSS，保留五域名及家庭节点部署方式。详细入口见 [部署文档](DEPLOYMENT.md)。

P0 对照了 ECO 的 main、Alpha 与实体化分支，DeskBox 的 main、V5 P0 与较新的 V5 Recovery。上游完整引用见 [版本清单](manifests/upstream.json)。读取两套 AGENTS、项目状态、接口及架构。DeskBox main 缺少根级 AGENTS，依 V5 开发分支指引执行。原型 ZIP 未找到。上游 ECO 串口电子眼的代码只证明显示实验入口。

| 来源 | 审计所见 | Cloud 处置 |
| --- | --- | --- |
| ECO 实体化 4ec114d | 环回 FastAPI、SQLite、文本模型、记忆、待办周期、局部 Agent 提议、浏览器语音 | 复用模型流、上下文、词法相关性、提醒、语音形象。新业务库支持只读导入旧库部分数据 |
| DeskBox Recovery 9000764 | .NET Framework WinForms、项目与 Tag、Agent/MCP、FHX、PLC、仪表和验证 | 引入 .NET 离线解析核心和限定数据导入。服务端增加版本化授权和独立工程台账。Windows 专用能力继续由上游提供 |
| Cloud | 独立运行职责 | 网关、数据库边界、家庭连接、离线同步、三客户端、灾备和运维入口 |

进入 P8 本地验收，查看 TEST_REPORT.md 与 FEATURE_MATRIX.md。真实 NAS、生产域名、设备、模型账号与原有代码分支未参与上线作业。
