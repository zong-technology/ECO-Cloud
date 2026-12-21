# AI Gateway

ECO Cloud 默认提供本机模型 `local-test`。它返回带 `mode=test` 的传输回执、合成声信号或图片尺寸。可在没有密钥、没有 NAS 的情况下测试 UI、授权和数据通道。测试模式没有语义推理、语音识别和 OCR 结果。

## 供应商与共享代码

文本适配器和上下文组装来自 ECO `4ec114d72e3be764fe3eb2ed152e71c76f196bad` 的 `eco/models.py`、`eco/context.py` 和 `eco/settings.py`。Cloud 在其外部添加调用方身份、多模型路由、费用预留、媒体边界和取消。DeepSeek 使用 Chat Completions 兼容协议，具备推理能力的型号需单独声明。视觉、ASR、TTS 各按已登记能力选择。当前兼容请求包括 Chat Completions、带 image_url 的图文消息、multipart WAV 转写和原始 PCM 合成。

在服务端设置 `ECO_AI_MODELS_FILE` 为 UTF-8 JSON 的绝对路径。容器通过只读挂载读取文件，密钥通过服务端环境变量注入。默认目录和预算见 [配置示例](backend/intelligence/models.example.json)。启用外部调用前，管理员核对当前端点、能力、费率、预算并重启应用加载配置。示例中费率是用于演示字段的配置值，须换成供应商合同的实际值。真实 key 留在环境或秘密管理器。

| 参数 | 语义 |
| --- | --- |
| id、provider、model、adapter | 本地模型编号、供应商标识、上游型号、协议类型 |
| capabilities | 登记 text、reasoning、vision、audio_input、audio_output、embedding、function_calling、streaming、structured_output。embedding 等扩展能力仍需对应业务接口 |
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

## 隐私和计量

默认仅提交本次文字。用户勾选记忆共享后，ECO 服务筛选最多四条可外发记忆，由原上下文预算再次截断。节点离线时本轮标记 `memory_status=unavailable`，基础对话继续。设备身份不能授权读取长期记忆。语音按轮主动启动。多轮语音可用 `share_session` 明确同意暂存最近两轮的有界上下文，连接关闭后释放。

每次外部调用前，`ai-usage.sqlite3` 用写事务按全实例日、月额度预留。文本用 UTF-8 字节上界、最大输出和配置费率预留。供应商提供完整 Token 计数时据配置费率结算。媒体、响应缺少计数及中断调用按上界登记，`estimated_calls` 单独计数。进程退出前未结算的行继续占用额度，防止重启重复释放。API 数字来自供应商计数或本地保守预留，最终账单须向供应商核对。费用数据库只含主体、模型、时间、状态及用量，不保存模型密钥和用户正文。

## 证据及限制

`tests/test_intelligence.py` 验证本地文字流、音频转写/合成及图文协议 fixture、超时、未闭合流、权限、双预算并发、跨供应商拦截、取消与真实环回模拟器。真实 DeepSeek、多模态识别准确率、供应商账单和公网时延等待授权测试。第三方 embedding、rerank、任意工具调用、实际全双工降噪不在当前实现中。上游计费模型或媒体计价变化需要先更新配置再开放使用。
