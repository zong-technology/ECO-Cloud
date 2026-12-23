# ECO Cloud RC2-native.1 第 1 轮第三方模型联调

**真实 API 为 BLOCKED。** 未发现临时凭据或经复核的供应商计费与硬限额材料。未探测供应商，未获取真实目录，未发出任何外部模型 HTTP 请求。没有使用正式 Key、下单、充值或连接生产设备。没有需要清除的真实临时密钥。

| 真实请求 | 普通 | 流式 | 输入 Token | 输出 Token | 首字延迟 | 结论 |
|---|---:|---:|---:|---:|---|---|
| deepseek-v4.1-flash | 0 | 0 | 0 | 0 | 未测 | BLOCKED |
| glm-5.3-flash | 0 | 0 | 0 | 0 | 未测 | BLOCKED |

GET /models 为 0 次。合计 0/10 次，0/10,000 输入，0/3,000 输出，预留 ¥0，因本轮请求产生的费用 ¥0，未查询供应商账单。不能据此判断模型是否上架、价格、服务质量或真实 Token 统计。脱敏摘要见 docs/evidence/model-round1/real.json。

## 用户需要准备的材料

不需要在聊天中输入密钥。请先核对供应商对独立临时令牌或隔离账户的约束。可提供遮住账号、完整地址栏参数、密钥、二维码及其他身份信息的截图或官方说明。

1. 能证明最高可消费金额不超过人民币 1 元，强制停止、不可透支，不会自动充值。余额数字或提醒阈值本身不足以证明硬限额。令牌供本轮独占。
2. 列表接口是否收费，两个模型普通和流式调用的价格、附加费、计费取整、推理 Token、输入模板开销及输出上限规则。需证实固定请求的输入上界和包含推理的 256 Token 上限及完整流式 usage。仅支持能按本协议可靠计量的情况。
3. 硬限额与计费依据复核后，才由授权管理员在隔离测试服务器的受保护进程环境中一次性注入 ECO_TEST_API_KEY。不要粘贴到聊天、普通模型表单、命令行参数、Git、客户端或固件。若供应商不提供这些保证，继续保持 BLOCKED。

## 本轮已实现和实测

| 内容 | 状态 | 边界 |
|---|---|---|
| 类型检查与 Vite 构建 | PASS | 首次编译发现 WebSocket 缺少登录参数，补齐后通过。前端产物已入库 |
| 预算及接口回归 | PASS | 25 项本地用例，含 20 项限额联调用例与 5 项已有网关回归。含 10 次封顶、超时、重定向、无效 usage、输出越界、并发拒绝、撤销、清理及重启中断 |
| 管理台交互 | PASS 本地 | Chromium 1440×1000 和 430×932，手动模型 ID、白名单、预算、目录、普通与流式、审计、撤销。无实机结论 |
| ECO 现有客户端 | PASS 本地 | 现有 Windows ECO Python 登录函数及 SDK 在 Linux 上经本机可信测试 CA 访问 HTTPS 和 WSS |
| DeskBox 协议 | PASS 本地 | 对照 native/windows/CloudClient.cs 的登录、模型选择与 WebSocket 消息约定进行回放，未运行 C# 可执行文件 |
| 两模型真实普通、流式、列表、费用与性能 | BLOCKED | 无供应商证明及临时授权。模拟返回 OK 的 HTTP 200 和计时不属于真实 API |
| Windows、iPhone、ESP32-S3、ESP8266、飞牛 NAS、外网证书 | BLOCKED | 需要分别实机或现场验收。未测语音及视觉，无购买或正式部署结论 |

测试中发现最初向权限校验传入了用户编号，导致异步任务无法正确回执。修正为使用已认证主体后通过。中途云工作区断线，恢复后持久目录仍在，旧内存盘内的虚拟机和编译缓存不可用。没有重跑部署。Git 基线 1f5889e91a8172cef2916777469416f4b653224c，本轮分支 feat/native1-model-trial。交付为更新源码、编译后 Web 资源及证据。原版签名安装包未改动，不包含本轮功能。没有更新服务器镜像。

## 管理台如何使用

管理员进入「模型与用量」→「限额联调」。本轮数据与常规美元模型目录分开。默认阻止外发，服务端审批有效后仍需人工启用。先保存白名单和预算，点击「获取模型列表」并确认才会发送一次 GET。读回台账只请求本机，不自动刷新供应商。手动输入仅可在已授权范围内保存，列表缺少的模型不允许试调。失败保留已保存设置和上一次成功目录。每个模式仅可单次授权，固定合成指令为 Reply OK.，RC2-echo.1 起仅对该测试将 OK 后紧邻的单个英文或中文句号和两端有限空白归一化为 OK。正常对话保留原标点。其他内容会停止，不支持此轮任意聊天。

调用链经过既有管理鉴权、REST、WebSocket 和云端模型入口。联调使用独立的受限传输，禁用默认人格、记忆、历史、工具、附件、回退和重试。仅使用 https://api.ccmax.lol/v1，校验 TLS 和主机名，限制公网地址并固定解析结果，拒绝全部跳转，不读取环境代理。每次发出前对同一个 SQLite 台账执行排他写事务，先预留该请求完整上界再发送。每次计数保守保留，成功不返还差额。超时、流中断、用量不全、返回模型不符、未知收费字段或计量异常会锁定本轮并要求核账。操作中断不能安全得知上游是否仍在计费，故不重发。回执只保存时间、编号、模型、状态、预留上界、HTTP 状态、首字与总耗时及用量，不存密钥或对话正文。

- 使用单进程和唯一持久数据目录，保留 trial.sqlite3。禁止利用多个实例、还原旧快照或删除台账重置计数。应用重启可恢复配置与计数，未完成请求按不确定状态锁定。进程不持久化明文密钥，重启需从授权环境重新注入同一临时凭据。
- 「停用」清除进程持有的密钥并取消在途请求。「撤销」会永久锁定本轮。两项操作都不调用供应商令牌接口。运维人员仍须移除外部密钥注入，并在供应商后台撤销临时令牌、核对账单。若某模型未列出，记录缺项，结束本轮时主动停用。
- 真实账单是外部核验项。后台显示的费用为上界预留，不能用本地预留核定应付金额。自动核验供应商后台设置或远程吊销令牌未实现。

## 服务器核验记录

仅限已完成独立人工复核的管理员操作。ECO_TRIAL_APPROVAL_FILE 指向服务账户持有的私密 JSON，旁边同名追加 .evidence 的文件保存脱敏核验材料，两个文件均要求 0600 或 0400、非符号链接，放在仓库、发行包和数据备份目录之外。应用按 backend/intelligence/trial.py 中的 Approval 校验字段类型、权限、证据和密钥绑定、有效期及限额。文件校验无法证明平台承诺属实，必须先核验供应商证据。禁止使用测试夹具替代真实审核。

| 字段 | 来源和单位 |
|---|---|
| origin | 固定的供应商 HTTPS Base URL |
| evidence_sha256、key_sha256 | 脱敏证据原始字节及临时令牌的 SHA256 小写十六进制，仅在服务器内部计算并保存 |
| expires | 授权到期 Unix 秒数，不能晚于硬限额、令牌和费率的有效期 |
| dedicated_no_credit_no_recharge | 专用账户、禁止透支和自动充值三项均经证实 |
| metered_usage_including_reasoning、enforced_output_limit | 完整可核使用量和强制输出限制均经证实 |
| hard_remaining_micro_cny | 经核实的剩余硬上限，整数微元，1 元为 1,000,000 微元 |
| list_micro_cny | 单次获取列表最坏费用，确认免费才可填零 |
| ceilings | 两个真实模型 ID 对应各自的 input_bound、ordinary_micro_cny 和 stream_micro_cny，分别为单次总输入上界和两种模式最坏总费用。含模板、推理、取整、税费等，无法证明时禁止启用 |

## 接口与离线复核

| 接口 | 作用 |
|---|---|
| GET /api/v1/models/trial | 仅管理员读取本地配置、最近一次发现结果及审计 |
| PUT /api/v1/models/trial | 保存 revision、whitelist 和 budget_micro_cny。拒绝旧修订和额外字段 |
| POST /api/v1/models/trial/enable | 校验服务器核验记录并开启，未发送供应商请求 |
| POST /api/v1/models/trial/refresh | 主动拉取一次列表，最短间隔 30 秒，计入总请求 |
| POST /api/v1/models/trial/disable 或 /revoke | 停用或锁定，释放本地凭据 |
| GET /api/v1/models | 管理员可见已发现并获授权的 trial. 前缀模型 |
| POST /api/v1/eco/chat、/ws/v1/chat | 分别发普通和流式请求，客户端须使用单个明确授权的 trial. 模型编号，禁止退回其他模型 |

源码已带构建后的前端。以下仅为本机隔离测试，要求 Python 3.12、已按锁文件装好的 .venv、OpenSSL、系统 Chromium 与 Playwright。测试使用随机合成凭据及内存模拟供应商。原生网络检查需要系统支持 Tk。每项顺序执行。

```sh
unset ECO_TEST_API_KEY ECO_TRIAL_APPROVAL_FILE
.venv/bin/python -m unittest -v tests.test_trial tests.test_model_admin tests.test_intelligence.IntelligenceTests.test_stream_usage_and_explicit_same_vendor_fallback
PYTHONPATH=packages/sdk-python .venv/bin/python -m tests.trial_lab
python3 -m tests.browser.trial_smoke
```

证据目录 docs/evidence/model-round1 内 unit.log、build.log、protocol-final.log、browser-final.log 分别给出回归、构建、隔离协议与浏览器结果。protocol-final.log 的 5 个调用均由本地模拟供应商响应，未发送外部 HTTP。
