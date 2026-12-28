# AI Gateway

Aveia Cloud 默认提供本机模型 `local-test`。它返回带 `mode=test` 的传输回执、合成声信号或图片尺寸。可在没有密钥、没有 NAS 的情况下测试 UI、授权和数据通道。测试模式没有语义推理、语音识别和 OCR 结果。

## 供应商与共享代码

文本适配器和上下文组装来自 ECO `4ec114d72e3be764fe3eb2ed152e71c76f196bad` 的 `eco/models.py`、`eco/context.py` 和 `eco/settings.py`。Cloud 在其外部添加调用方身份、多模型路由、费用预留、媒体边界和取消。DeepSeek 使用 Chat Completions 兼容协议，具备推理能力的型号需单独声明。视觉、ASR、TTS 各按已登记能力选择。当前兼容请求包括 Chat Completions、带 image_url 的图文消息、multipart WAV 转写和原始 PCM 合成。

在服务器运行 `scripts/configure-models.sh --instance /opt/eco-cloud`。向导填写供应商类型、API 基础地址、模型 ID、能力、费率与预算。输入 API Key 时不会回显。模型目录保存在实例的 `secrets/models.json`，密钥环境保存在 `secrets/service.env`。Docker 自动把模型目录以只读文件挂载，供应商密钥仅注入服务端。向导校验结构和所需的密钥变量，然后重载已运行的实例。校验过程不会发起供应商请求。实例未运行时保存后可在下次启动使用。

管理员也可从 [配置示例](backend/intelligence/models.example.json) 复制 JSON 到服务器私有路径，换成实际模型和供应商合同费率，用 `--file` 导入。若同时导入密钥环境文件，可加 `--env-file`，该文件应设置权限 600。JSON 里的 `key_env` 填变量名。部署和续用已有自定义密钥时应保留原变量名。模型目录及环境文件由私有备份流程一同维护。

原生独立运行也可在服务端设置 `ECO_AI_MODELS_FILE` 为 UTF-8 JSON 的绝对路径。实际模型选择和调用仍须相应权限、预算与用户授权。

| 参数 | 语义 |
| --- | --- |
| id、provider、model、adapter | 本地模型编号、供应商标识、上游型号、协议类型 |
| capabilities | 登记 text、reasoning、vision、audio_input、audio_output、embedding、function_calling、streaming、structured_output。embedding 等扩展能力仍需对应业务接口 |
| difficulty_level | 可选的整数 1–5，表示管理员认定模型能承担的最高难度。省略时不参加难度路由 |
| rank | 显式授权多个能力相同的候选时，首先按 rank 升序，再按输入价格和编号排序 |
| base_url、key_env | 外部使用 HTTPS，环回合成测试允许 HTTP。管理目录决定允许的端点 |
| max_output、context_bytes、timeout | 每次文本生成的最大输出 Token、上下文 UTF-8 字节预算和秒数 |
| input_usd_per_million、output_usd_per_million | 每百万 Token 的美元价格 |
| media_ceiling_micro_usd | 一次受限媒体请求的保守上界，以百万分之一美元计；由部署者包含图片和输出、语音时长、合成字符的最高可能成本 |
| daily_micro_usd、monthly_micro_usd | 全实例 UTC 日、月额度，0 为禁止产生外部费用 |

## 调用

查询 `GET /api/v1/models` 获得模型、标记、默认选择和用量。管理员使用 `PUT /api/v1/models/default` 保存默认文本模型。每轮访问外部模型，都须在请求的 `authorized_models` 中包含对应编号。连通测试同样经过授权与预算，管理员使用 `POST /api/v1/models/test`。首次配置不会触发供应商请求。

```json
{"text":"列出今天的安排","model":"local-test","share_memory":false}
```

向 `POST /api/v1/eco/chat` 发送上述请求。流式客户端使用 `/ws/v1/chat`，发送相同字段和 `"type":"chat"`。收到的 `delta` 包含本次片段，`done` 携带完整文字、模型编号、运行模式和请求标识。发送 `{"type":"cancel"}` 或关闭连接会取消后台工作。重试需由客户端明确发起。已开始的外部请求可能已计费。

`reasoning=true` 要求候选模型具备推理能力。备用模型由本轮 `fallback_models` 明确列出并再次检查授权。只有同供应商、同端点、足够上下文预算且主调用尚未发送任何文字时允许降级。供应商 HTTP 错误映射为 502，超时为 504，费用拦截为 429。禁用外发、身份错误和不同供应商的备用配置直接向调用方反馈。

## 按难度路由

管理员在文件目录或管理 API 的 profile 中登记 `difficulty_level`。从 `GET /api/v1/models` 核对本地编号与等级。用户在 HTTP 聊天或 WebSocket 的 chat 消息中逐次选择候选，示例如下。

```json
{"text":"分析此架构设计","difficulty":"auto","authorized_models":["lab-basic","lab-advanced"],"max_cost_micro_usd":5000}
```

- 省略 `difficulty` 仍使用原选择规则。填 `"auto"` 时复用 E452 按文本长度、代码、工具与复杂任务关键词分级。当前聊天输入上限 3600 字符，自动分级最高 L4。显式给整数 1–5 可指定所需等级。不能混用固定 `model` 或 `fallback_models`。
- 候选必须已授权、启用、已分级且满足等级、能力及上下文。测试与专用联调模型不参加。`reasoning` 要求推理能力，`propose_task` 要求函数调用能力。授权列表可含不同供应商，请只列出本次允许接收内容的模型。仅向最终选中的一个模型发送。
- 优先最低充分等级，同级按本轮预留额、rank、编号升序选择。可选 `max_cost_micro_usd` 只用于难度路由，0 表示禁止付费。工具定义和上下文均计入估算。单轮上限或实例日、月预算不够时，只能在出站前选择其他满足等级要求的模型。全部超预算返回 429 `MODEL_BUDGET`，缺授权返回 403，无匹配等级或能力返回 422 `MODEL_TIER`。一旦发送，不切换模型，也不在 400/422 后删掉 stream_options 重发。
- 成功结果与 WebSocket 的 done 包含 `route`，给出 `difficulty`、`model_level`、`reason` 和 `reserved_micro_usd`。预留与实际结算分开，不能控制供应商偏离配置费率、输出上限或另收费用。外部文本生成前复核身份及配置，失效需重新授权。已发送的请求可能计费。

## 隐私和计量

默认仅提交本次文字。用户勾选记忆共享后，ECO 服务筛选最多四条可外发记忆，由原上下文预算再次截断。节点离线时本轮标记 `memory_status=unavailable`，基础对话继续。设备身份不能授权读取长期记忆。语音按轮主动启动。多轮语音可用 `share_session` 明确同意暂存最近两轮的有界上下文，连接关闭后释放。

每次外部调用前，`ai-usage.sqlite3` 用写事务按全实例日、月额度预留。文本用 UTF-8 字节上界、最大输出和配置费率预留。供应商提供完整 Token 计数时据配置费率结算。媒体、响应缺少计数及中断调用按上界登记，`estimated_calls` 单独计数。进程退出前未结算的行继续占用额度，防止重启重复释放。API 数字来自供应商计数或本地保守预留，最终账单须向供应商核对。费用数据库记录主体、模型、时间、状态及用量。难度路由在同一预留事务内按回执关联等级与分类原因，不保存模型密钥和用户正文。

## 证据及限制

`tests/test_intelligence.py` 验证本地文字流、音频转写/合成及图文协议 fixture、超时、未闭合流、权限、双预算并发、跨供应商拦截、取消与真实环回模拟器。真实 DeepSeek、多模态识别准确率、供应商账单和公网时延等待授权测试。第三方 embedding、rerank、任意工具调用、实际全双工降噪不在当前实现中。上游计费模型或媒体计价变化需要先更新配置再开放使用。

## 管理台配置向导
按 [新机教程](docs/RC2_QUICKSTART.md) 在管理台「模型与用量」添加或编辑。后台保存和切换立即生效，凭据使用独立的服务端 Fernet 密钥加密，接口不返回可复用密钥。后台目录与 SSH 目录合并，编号不可重复。已有后台目录时，全站预算取后台值。服务器管理者仍可读取密钥文件，应控制宿主与 Docker 权限。自定义公网模型请求在连接前解析并限制目标，保持原主机名 TLS 验证，禁用跳转。连接建立阶段最多重试一次，部分输出、中断或不明计费状态不重放。媒体接口按实际能力单独授权。

### 记忆授权边界 · Cloud 第二批

聊天和语音只接受 JSON 布尔值作为共享开关。每次模型请求都按已认证用户重新检索，含获准的备用模型。候选必须属于本人、有效、活跃、明确标为非敏感且范围为 `model_context`。正文、摘要与标签再次检查敏感内容。工程记忆始终禁止外发。排序后回读选中项，删除、修订或撤权的记录直接舍弃，不递补。启用记忆的语音轮次不写入可复用的会话历史。

本人在 v1 记忆管理接口仍可查询私密、敏感和停用条目，可显式查看过期记录。项目每个节点页经 DeskBox v1 复核，搜索和列表返回前再核对参与统计的项目，期间撤权返回 403。导出逐页检查，已经发送的数据无法撤回。跨服务检查与外发之间没有分布式事务。检索仍为词法匹配，未启用向量索引。

## 管理员只读发现

管理员向 `POST /api/v1/models/discover` 提交 `{"model":"lab-advanced"}`，值为已启用的服务端配置编号。网关使用该配置的地址和凭据请求兼容的 `GET /models`。若配置以 `/chat/completions` 结尾，则先移除此后缀。请求体不能提供新地址、密钥或其他字段。后台配置继续使用公网 HTTPS 出站约束。不会使用测试或专用联调目录。

成功时仅返回 `source` 与去重、排序后的 `models` 字符串列表。只接收单页、不压缩的 JSON，最多 256 KiB、2048 项，每项 id 最多 120 个 ASCII 字母、数字或 `._:/-`。拒绝错误、用量、分页标志和凭据回显，不重试、不跟随跳转。格式或 HTTP 错误返回 502，超时返回 504。发现不会发起生成、登记模型、推断能力或修改预算。管理员仍须核对服务协议、查询费率和模型能力后逐项配置。
