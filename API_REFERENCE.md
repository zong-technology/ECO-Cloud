# API V1

用 JSON 请求 `POST /api/v1/auth`，字段 `username` 和 `password`。将返回的 `access_token` 放进 `Authorization: Bearer …`。认证后 `GET /api/v1/system/openapi` 返回实际路由、请求及响应 Schema。公开的健康入口为 `GET /api/v1/health`。

| 用途 | 路径前缀 |
| --- | --- |
| 个人数据与提醒 | /api/v1/eco/memory、tasks、reminders，/api/v1/notifications |
| 模型和媒体 | /api/v1/models，/api/v1/eco/chat、voice、vision |
| 工程 | /api/v1/deskbox/projects、tasks、events、files、tags、instruments、validation、analysis、mcp |
| 授权联动 | /api/v1/deskbox/bridge，/api/v1/eco/deskbox |
| 运维和配对 | /api/v1/users、devices、home-node、system、status、backup、ota |

写入操作需要重试时复用 `Idempotency-Key` 和原请求内容。更新传当前修订。工程子资源同时传项目 ID。记忆写入需要 `confirmed: true`，离线暂存的 HTTP 202 表示等待节点确认。错误响应包含 `code`、`message`、`request_id`，请求可用 `X-Request-ID` 传追踪标识。

浏览器 WSS 使用子协议 `eco.v1` 与 `bearer.<token>`。设备及节点可使用 Authorization 请求头。`/ws/v1/events` 支持 `{"type":"ping"}` 和业务状态事件。网关发布记录编号等元数据。其余 WebSocket 细节见设备与家庭节点文档。

## RC2 新增契约
- 管理员 `GET /api/v1/models/config` 返回后台登记的模型、有效预算和 revision。提交 `PUT /api/v1/models/config` 需要 expected_revision、完整 profile、daily_micro_usd、monthly_micro_usd，新建必填 api_key。更新时省略 api_key 保留凭据。输入必须为 HTTPS 外部端点。重复编号、并发修改、原编号更换地址会被拒绝。详见 `packages/contracts/openapi-v1.json`。
- 使用 `POST /api/v1/models/test` 测试文本，需管理员角色与明确授权，按配置计费。外部对话还要传 `authorized_models`。模型支持 function_calling 时，可在 `POST /api/v1/eco/chat` 或 WS chat 消息中设置 `propose_task=true`。结果中的 task_proposal 仅为候选。用户确认后用独立幂等键提交到生活任务。
- 轻量设备使用 `profile=esp8266`。已配对所有者对 `/api/v1/devices/{did}/telemetry` 进行 POST 请求诊断，GET 查看回执。90 秒内的未完成请求复用同一编号。
- Python、TypeScript SDK 新增会话流、生活任务和工程读取。Python 端示例如下。日常调用不把外部供应商 Key 交给终端。

```python
from eco_cloud import Client
from getpass import getpass
with Client("https://cloud.example.com") as c:
    c.login("member", getpass())
    try:
        for event in c.stream_chat("测试连接"):
            if event["type"] == "delta":
                print(event["text"], end="")
        projects = c.engineering_projects()["items"]
        if projects:
            rows = c.engineering_records(projects[0]["id"], "tasks")
            print(len(rows["items"]))
    finally:
        c.logout()
```

程序仅对当前账号操作。工程只读工具使用 `engineering_tool(project_id,"project_summary",confirmed=True)`，需要先向用户展示并取得确认。WebSocket 断线后需重新认证建连，收到部分模型输出的请求不自动重发。
