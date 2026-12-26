# 唯一下一步 · P0-D2 正式 Windows 项目中心接入绑定

Cloud 整合第一批在独立分支 agent/codex/cloud-integrate-20261227-0323 完成，基线 37a64fd，代码 b3a0ae0，见[整合证据](evidence/p0-core/cloud-integrate.md)。D1 原提交为 8c3c904。由 Muse 保全独立分支，Windows 验收后再决定主线合并。恢复 D2 前先核对 Muse 已分派的 Windows 增量和实机结果，仅续做未完成项。无需用户重述。按 AGENTS.md、[长期任务书](REQUIREMENTS.md)末节、[当前验收](ACCEPTANCE.md)首表和[复核记录](evidence/p0-core/baseline.md)继续。f408a9c 是原现场工具；22c46f4 与 c2407ab 冻结，均不含 D1。GitHub 公开 main 是独立脱敏快照，不得直接推送私有历史。

**前序完成** D1 只在网关与 Home Node 新增项目绑定，接口及冲突语义见 API_REFERENCE.md 末节。4 项隔离测试通过。未替换安装器、镜像、NAS 容器或原始源码。现场通信已通过项不重跑，用户明确反馈的项目体系和 UI 仍为 FAIL。

**仍待 D2 验收**。以 manifests/upstream.json 中 DeskBox Recovery 9000764 为只读装配源，先检查 src/Engineering/WorkspaceStore.cs、ProjectContext.cs、项目中心与 native/assemble.py、native/windows/CloudPage.cs。遵守上游 UI 设计及交接指引。将连接会话从设置页生命周期解耦，项目中心只建一次，默认仅本地，显式开启同步才以原生 ID 调用 PUT /api/v1/deskbox/project-bindings/{native_id}。已有云项目按明确选择及最新修订绑定。保存按 HTTPS 来源、账户和本地 ID 隔离的持久映射与未确认意图，选择创建结果，切换时丢弃晚到响应。旧网关或离线时保留本机项目并提示待处理，禁止自动回退另建。迁移有效入口后移除设置中的重复建项路径，保留原业务、备份和旧数据。

验收只覆盖该增量：本地创建零联网、一次开启和重复确认只产生一个云 ID、旧项目无损绑定、切换账号不串项、程序重开复原、失败可见且无误报。按适用范围交付独立候选、脱敏日志与截图，真机缺失仍 BLOCKED。之后才进入任务、事件、文件、权限和版本同步及离线重放，再进入 P0-E 首个授权工具闭环。每次只完成一个可验证子阶段，更新本文件和矩阵，提交并保存独立 bundle。历史模型账本封存，不重复外部请求，不接触生产。

---

以下为旧版记录，仅供追溯，旧调度不再生效。

# P1-A Auto · 从 32f12f3 续接

安装器与配套网关及节点的运行源码为 c2407ab，外层 Git 检查点仅追加签名证据。

A5 无人值守隔离回归与 DeskBox 安装包交叉构建完成。[矩阵](P1A.md) · [操作和回滚](UNATTENDED.md)。历史待验项为隔离 Windows 和飞牛测试机上的后台任务。先核对外层清单、使用匹配的网关和节点，不触及生产，不重测旧项或 P0，不调用真实模型。旧签名包保留。

## 32f12f3 历史快照

## P1-A · 历史任务
A1–A4 已完成交叉构建、合成数据隔离验收和候选包签名。发布源码 160d404。详见 [P1-A 矩阵](P1A.md)。唯一下一步为在获准的隔离 Windows 和飞牛 NAS 上按 [现场清单](WINDOWS_P1A.md) 实测，当前 BLOCKED。勿重测 P0 或接触生产。

按 [新增需求](REQUIREMENTS.md) 顺序完成正式 Windows 接入、资料备份、还原及隔离验收。P0 模型已停止，以下为历史。

# RC2-echo.1 · DeepSeek 真实网关验收完成

基于 268fac7，运行代码 d1203d3。第 12 次普通、第 13 次流式真实 PASS。已清除网关临时密钥并关闭接收入口，未操作供应商账户。签名完整包保留已验证的内层部署归档，外层携带本次验收与检查点。解包后以外层 COMMIT、Git bundle 和本文件为准。

**当前停止。** 本次目标已达，无待执行的模型调用。用户取消固定次数上限，保留 Token 限额。历史 13 次已报告 413 Token，另有第 10 次未知。保守预留输入 10000 / 10000、输出 1748 / 3000。禁止刷新目录、重新注入、复发、重试或重置。费用未核清，旧失败记录不变。

[分版本验收](ACCEPTANCE.md) · [脱敏回执](evidence/model-round1/gateway-13.json)。需要验证历史时仅运行离线程序。Windows、iPhone、ESP32-S3、ESP8266、飞牛 NAS 和公网实机验收仍 BLOCKED，等待用户另行安排。不据此放行生产。
