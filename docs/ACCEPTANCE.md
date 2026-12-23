# 版本与验收证据

**当前为候选，未获生产放行。**

## RC2-echo.1 · 基于 47bbe8f 的离线修正

真实 API 增量 0。第 9、10 次真实 FAIL，第 11 次真实 PASS，均保持原判。修复版未经真实复验。历史计费及预留见下节。

固定测试指令为 `Reply OK.`。原先普通应答仅允许 OK 和有限空白，流式要求每个累计片段都是 OK 的前缀。句号触发的是 trial.py 的测试答案拒绝，不能据此断言上游协议错误。仅对 trial. 模型的固定回显接受大写 OK 后紧邻零或一个英文或中文句号，前后各允许至多 16 个 ASCII 空格、制表、回车或换行。规范化只发出 OK 一次，非法尾部继续报错。常规对话由 gateway.py 的另一分支处理，不适用这个判据。

| 检查 | 环境与结果 | 证据边界 |
|---|---|---|
| 第 9 次普通 | 离线 PASS | 按记录重建正文类别、stop 和 39 / 3 用量，经 REST 返回 OK |
| 第 10 次流式 | 离线正文 PASS，完整会话未证实 | 读取全部 20 帧结构，第 19 帧通过。无 stop、usage、[DONE]，WebSocket 报 TRIAL_INVALID，预算保留，没有 done |
| 第 10 次加模拟尾帧 | 模拟 PASS | 人工加入 stop、10 / 2 用量、[DONE] 后只收到一个 OK 和 done。合成量不计入账本 |
| 生产对话路径 | 本机 REST、WebSocket 加模拟上游 PASS | 句号、中英文混排、版本号、小数、多标点原样返回。没有更改常规对话实现 |
| 安全回归 | 离线 PASS | 拒绝未授权、超限用量、隐藏后缀、工具帧、错序、重复结算、截断、终止后追加数据 |

[脱敏记录](evidence/model-round1/gateway-10.json)按 SHA256 固定。回放重建已知字段和顺序，两种句号分别试验，推理内容用占位符替代，无法还原原文或缺失尾帧。[修复前复现](evidence/echo-replay/before.log)及[修复后 12 项测试](evidence/echo-replay/after.log)使用临时目录，模拟传输并拦截 DNS 和套接字连接。复现命令如下。

```sh
python -m unittest -v tests.test_echo_replay tests.test_trial_offline.Bounds.test_padding_cannot_hide_other_text_or_controls
```

### d1203d3 签名候选

[签名与独立恢复说明](evidence/echo-replay/RELEASE.md) · [容器和离线验签记录](evidence/echo-replay/docker.log)。本地禁网启动、健康检查、文件哈希及 OCI 摘要 PASS。新版未作新机安装或真实模型验收。

### 旧版本真实复验快照

**当前为候选，未获生产放行。** 只把实测结论归到实际受测版本和环境。使用真实第三方 API 与 e8e815e 的解析器，未修改产品代码，未重建 Docker。

**真实复验 1 PASS、2 FAIL，未通过整体验收。** 3 次新增请求均计入，全轮已用满 11/11。未刷新目录、未重试。新增可核实输入 61、输出 6，合计 67 Token，另有第 10 次未知。历史已报告 248，全轮已报告 315 Token，不能据此宣称是最终总量。费用未知。没有重建镜像。

## e8e815e 真实复验 · 增额至 11 次

[第 9、10 次脱敏证据](evidence/model-round1/gateway-10.json)包含新授权下的实际请求、用量、帧顺序、已知字段的 JSON 类型、内容校验与客户端结果。临时授权只允许三个指定组合，每项至多一次。历史目录已核验并沿用，全程不取列表、不重试。固定输入 Reply OK.，单次预留输入 512、输出 128，原总限额不变。使用本机 Uvicorn HTTPS 与 WSS，供应商侧 HTTPS，验证 TLS。隔离环境调整了授权、预算与代理传输，增加只观察响应的脱敏记录器。从 frames 起的解析和校验代码与 e8e815e 逐字节相同，SHA256 为 7f7b26b7d0ba9aa34403db6875a23d967b333d47c645d505f981db65502589d2。

| 请求 | 结果 | 实际报告 Token | 首个内容 / 总耗时 | 观测 |
|---|---|---|---|---|
| 9 · DeepSeek 普通 | FAIL | 39 输入、3 输出 | 未采集 / 1,578 ms | 上游 200，响应有 stop 与 usage。3 字符正文比 OK 多一个句号，客户端 502 TRIAL_CONTENT |
| 10 · DeepSeek 流式 | FAIL | 未收到 usage，不计零 | 1,247 / 1,248 ms | 上游 200，客户端收到 1 个 delta 后 error。TRIAL_CONTENT，未收到完成回执 |
| 11 · GLM 流式 | PASS | 22 输入、3 输出，含推理 1 | 1,419 / 1,501 ms | 上游 200，WSS 收到一个有效 delta 和 done，正文严格匹配 OK |

第 10 次在传输层观察到 20 帧。第 2 至 16 帧标记推理字段非空，第 17 帧累积正文严格匹配 OK，第 19 帧多出一个句号，导致内容拒绝。第 20 帧为已到达缓冲区的结构，不能据此推断应用已消费该帧。未观察到完整终止和结算。两次均只记录字符类别，不区分中英文句号，不保存原文、推理、标识符或密钥。此次证据不能倒推原始第 5、6 次返回相同内容。未知字段只记数量。

第 9、10 次均计入次数。已知 248 + 42 = 290 Token，另有第 10 次未知。保守占用输入 9,300、输出 1,364，失败不退预留。费用未知。网关本地密钥已清，供应商侧撤销未核实。

[第 11 次 GLM 真实帧证据](evidence/model-round1/gateway-11.json)通过 prior.sha256 关联第 10 次。旧账本维持锁定，按用户指定的第 11 次独立复验范围，在重新安全注入后只调用 GLM 流式。完整保留第 10 次输入 512、输出 128 的预留，并未推算实际消耗。最终保守占用输入 9,812 / 10,000，输出 1,492 / 3,000。请求次数先耗尽，即使 Token 有余量也禁止外发。临时服务端凭据与一次性接收入口均已清除。供应商侧令牌撤销未核实，未代为操作。

第 11 次的第 1 帧为两个字符，匹配 OK。第 2、3 帧没有新增正文，第 4 帧以 stop 结束正文，第 5 帧带 1 个空 delta 占位和 usage，第 6 帧为 [DONE]，完整读至 EOF。网关没有重复输出正文，客户端只收到一个内容分片和最终 done。响应耗时按网关观察计算，不是 iPhone 实机延迟。此前 GLM 普通对话不在复验范围。

本节为新结果，下方离线记录及早期实测仅代表各自版本。归档中的差异文件仅作核验，不能作为生产授权或调用脚本。两个隔离运行副本都保留原响应解析。可核用量的内容不符仍判 FAIL，继续下一独立授权项。缺少用量时停止、保留额度并清密。

## 离线解析修复 · 基线 18c0374

**离线 PASS，原真实结果仍为 FAIL。** 真实复验见上方。 使用 [3 份脱敏回执](evidence/model-round1/) 的模型、模式、用量、错误码与分片数构造输入。真实回复和 SSE 帧没有留存，不能还原逐字内容。先校验旧检查点签名和回执，再用差异文件恢复三份原隔离源码并核对 SHA256。

| 场景 | 旧版离线结果 | 新版离线结果及边界 |
|---|---|---|
| DeepSeek 普通 | 合成正文 `\r\nOK\n` 产生 502 TRIAL_CONTENT | PASS。只接受区分大小写的 OK，允许前后各至多 16 个 ASCII 空格、制表符、CR 或 LF。标点、其它字符和内嵌空白仍拒绝。真实差异未知 |
| DeepSeek 流式 | 合成完整 `data: [DONE]` 后直接 EOF，旧版已发 1 个分片后 TRIAL_INVALID | PASS。仅容许最后一行缺换行。另验证包含推理片段和空用量占位的变体，推理不透传。两者均为假设，原异常无行号 |
| GLM 流式 | 合成 stop 后带单个空 choice 的 usage 帧，旧隔离版在第 537 行抛出 ValueError，与原回执位置相同 | PASS。仅接收无正文、无工具调用且含唯一有效用量的占位。真实帧的具体字段无法确认 |

三项通过的判据为 REST 正文严格等于 OK，或 WebSocket 收到唯一 OK 分片和 done，并核对输入输出 Token。用量均来自历史回执构造，不是本次新增消耗。供应商通道经 HTTPX MockTransport 替代，禁用 DNS 及套接字连接，测试用户与数据库均为隔离临时数据。

- [旧仓库 3 项失败](evidence/offline-gateway/before.log) · [3 份原隔离源码的离线复现](evidence/offline-gateway/isolated-before.log)
- [新增 14 项通过](evidence/offline-gateway/after.log) · [补充 1 项 DeepSeek 用例通过](evidence/offline-gateway/deepseek-trailer.log) · [测试源码](../tests/test_trial_offline.py)
- 合计 15 个新增测试全部通过。保留 stop、单一 choice、模型匹配、严格内容、Token 限额、推理用量、唯一结算、完整 [DONE] 和尾随数据校验。拒绝工具输出、额外文本、错误索引和多重结算。失败仍锁定并保留预留。测试工具报告 Starlette TestClient 的依赖弃用警告，未变更依赖。
- 未执行原测试集、真实 API、终端或镜像构建。本次新增外部请求 0，保留 8/10 次与已报告 248 Token。旧历史账本不变。

## 历史真实网关结果 · 累计第 8 次请求

**真实模型网关未通过整体验收。** 真实目录和登录、配置读回通过。两款模型四项对话各调用一次，普通对话 1 项通过，另 3 项失败。所有请求均由本地隔离网关访问真实 HTTPS 供应商，未重复调用。未用剩余两次请求。无语音、视觉、文件、历史、工具调用或备用模型。

| 顺序 | 模型和模式 | 上游 HTTP | 输入 / 输出 Token | 首个内容 ms | 请求耗时 ms | 网关客户端结果 |
|---|---|---:|---:|---:|---:|---|
| 4 | 模型目录 | 200 | 未报告 | — | 654 | PASS，白名单两项均在列 |
| 5 | deepseek-v4.1-flash 普通 | 200 | 39 / 20 | 未采集 | 2,003 | FAIL，502 TRIAL_CONTENT |
| 6 | deepseek-v4.1-flash 流式 | 200 | 39 / 16 | 1,456 | 1,608 | FAIL，1 个 delta 后 error |
| 7 | glm-5.3-flash 普通 | 200 | 22 / 3 | 非流式 | 7,965 | PASS，HTTP 200，OK |
| 8 | glm-5.3-flash 流式 | 200 | 22 / 3 | 2,335 | 2,736 | FAIL，1 个 delta 后 error |

[GLM 脱敏证据](evidence/model-round1/gateway-08.json)继承上一份证据的 SHA256、已发现目录与全部预留。实际调用了两个模型 ID，未验证持久化默认模型切换。每个隔离进程均以 HTTPS 登录管理员，保存并读回授权配置。普通对话走 REST，流式走 WSS，网关再向供应商发 HTTPS 请求。非流式 first_ms 为完整响应解析时刻，不能当作流式首字。耗时按网关对上游的单次请求计，非终端端到端延迟。

GLM 流式首次内容已到，但未返回 done。受测版本第 537 行在 finished 为真时再次遇到非空 choices，抛出 ValueError，回执为 TRIAL_INVALID。无法确认该帧的完整内容。DeepSeek 流式回执只有 ValueError，不据此断言两者根因相同。普通对话严格比较 OK，未放宽标准。

- 本次新增 5 个外部请求，目录 1 次、对话 4 次。DeepSeek 报告 78 输入、36 输出，共 114。GLM 报告 44 输入、6 输出，共 50。新增对话合计 122 输入、42 输出，共 164。两次流式的 usage 已读到，终止校验未通过，最终账单未核实。金额未取得，记为未知。
- 加上历史直连 3 次共 84 Token，累计 8/10 次、已报告 248 Token。前 3 次分项未知，目录无 usage。按原上界保留输入 8,276、输出 1,108，包含历史各 84 的保守占用，单次输出上限 256。上述预留不是实际用量。
- 3 个隔离进程依次执行，前两次失败后按用户重新注入的临时凭据仅执行未发出的组合。此前台账保持 halted，未重置。每个进程退出后已核实本地凭据和注入入口清除，未代为撤销供应商令牌。签名检查点 ZIP 中的三个 diff 仅用于离线重建对应的受测源文件，原仓库运行代码与 Docker 未更新。

## 各阶段证据

| 对象 | 结果 | 证据和范围 |
|---|---|---|
| 冻结代码 `6460aa0afb52ab69d88b528b76fd814c8920396e` | PASS 本地 | [25 项测试](evidence/model-round1/unit.log)，20 项限额联调与 5 项关联回归，29.152 秒。包括名单、请求上限、预算与 Token 预留、并发、超时、跳转、异常计费、撤销、中断锁定、重启、管理权限 |
| 新后台 | PASS 本地 | [构建](evidence/model-round1/build.log) 和 [Chromium](evidence/model-round1/browser-final.log)。1440×1000、430×932。人工刷新、手动 ID、普通、流式、审计和撤销用合成上游。初次编译遗漏登录参数、早期流式身份传递问题已修正 |
| ECO / DeskBox | PASS 协议，实机 BLOCKED | [日志](evidence/model-round1/protocol-final.log)。ECO 在 Linux 使用真实 Python 登录代码及 SDK 连接本机 HTTPS/WSS。DeskBox 按 C# 报文回放，未执行 Windows 程序。5 个列表和对话事件来自模拟供应商，8/1 Token 与毫秒数是夹具值 |
| 上轮网关外发 | BLOCKED | [当时摘要](evidence/model-round1/real.json) 与 [原报告](MODEL_ROUND1.md) 为当时阶段的 0 次外发记录，不能代表最新跨会话总数。旧报告的供应商硬限额前置已被用户取消，现有代码仍检查 |
| 独立 API 实测 | 用户报告实测，非模拟，未独立复核 | 用户补充 **3 次、合计 84 Token**。无逐次原始回执、模式、分模型输入输出、首字时间、成功状态或账单细分。不能归到两个模型任一项，不能冒充网关验收。此为真实网关联调前基数，用户已改为请求和 Token 限额 |
| 实际网关登录、配置、刷新 | PASS | 本机 Uvicorn HTTPS，管理员登录 200，白名单保存读回一致。真实 GET /models 上游 200，654 ms，两个白名单 ID 均在目录 |
| deepseek-v4.1-flash 普通 | FAIL | 上游 HTTP 200，2,003 ms，输入 39、输出 20。网关拒绝内容，客户端 HTTP 502，TRIAL_CONTENT |
| deepseek-v4.1-flash 流式 | FAIL | 上游 HTTP 200，首个内容 1,456 ms，总耗时 1,608 ms，WSS 收到 1 个 delta 后 error。报告输入 39、输出 16，无 done |
| glm-5.3-flash 普通 | PASS | 上游与客户端 HTTP 200，严格返回 OK，输入 22、输出 3，总耗时 7,965 ms |
| glm-5.3-flash 流式 | FAIL | 上游 HTTP 200，首个内容 2,335 ms，总耗时 2,736 ms，1 个 delta 后 error。报告输入 22、输出 3，TRIAL_INVALID |
| 对应新版源码的 Docker 镜像 | 未构建、未签署、未验收 | 6460aa0 仅有更新源码、已编译 Web 与签名交付清单。原生安装包、旧容器不含新联调能力。本轮不构建 |

## 真实网关联调 · 累计第 5 次请求

[脱敏回执](evidence/model-round1/gateway-05.json)记录实际运行。基于 `8634ded` 隔离副本，通过本机 Uvicorn HTTPS 登录并调用业务路由。上游为 `https://api.ccmax.lol/v1`，保留证书验证、禁重定向与重试。隔离副本按用户单次授权改用请求与 Token 限额，沿用既有台账，经当前环境的 HTTPS 代理访问，目录只返回白名单交集。此次受测文件 SHA256 见回执。隔离适配未合入产品或签名镜像。该结果不代表未经适配的 8634ded、公网部署或实际手机客户端验收。

普通请求的固定合成输入是 `Reply OK.`。网关只允许返回严格的 `OK`，本次收到内容不符合该约束，未向客户端透传。未保留原文，无法判断是标点、空白或其他差异。未采集首字用时，2,003 ms 仅为请求耗时。已按返回的 usage 计 59 Token。列表未报告 Token。合计 3 次独立直连 + 2 次网关 = 5 次，已知 84 + 59 = 143 Token。费用及账单未知。两次均无重试，原注入端和网关本地凭据均已清除，供应商侧令牌撤销未确认。

## 真实网关联调 · 累计第 6 次请求

[流式脱敏回执](evidence/model-round1/gateway-06.json)通过 prior.sha256 绑定上一张回执。在新的隔离授权中继承相同目录及所有预留，旧台账保留 halted，无重试。先前 5 次 143 Token 加上本次供应商报告的 55，共 6 次、已报告 198 Token。流式传输未正常完成，报告值不代表已核实的最终账单。实际费用未知。

本机客户端通过验证证书的 WSS /ws/v1/chat 收到一个分片，随后为 error。网关 TRIAL_INVALID，记录的异常类型为 ValueError。证据不足以确认触发异常的确切帧或字段。禁止用流式首字替代整轮 PASS。该次隔离副本对内容不符仍判 FAIL，允许收完用量再判断，不向客户端传递不匹配内容。遇到无效帧立即锁定并清除本地密钥。该进程未重试、未向其他模型外发。供应商令牌撤销及计费未核实。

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
