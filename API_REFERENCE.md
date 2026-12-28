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

## 可选会话续期

登录时可加布尔字段 `refreshable=true`，返回 `refresh_token` 和 `refresh_expires_in`（剩余秒数）。省略时保留旧响应。访问令牌最长 12 小时。续期上限从登录起算 30 天，两种令牌均到此截止。设备、节点和后台备份凭据不参与。

`POST /api/v1/auth/refresh` 只接收 JSON 字段 `refresh_token`，可在访问令牌过期后使用。成功时用返回的整组凭据原子替换旧组，按当前角色重连 WebSocket。刷新值只用于此接口，应存入客户端受保护的凭据存储，禁止放入 URL、日志或 Bearer。登录与刷新共享每来源每分钟 24 次的限制。

**同一登录只能串行刷新一次同一凭据。** 重用已消费的刷新值会撤销这次登录产生的全部后续凭据，返回 401 `INVALID_REFRESH`。响应丢失时重新登录，禁止自动重试刷新或重放模型请求。登出用当前访问令牌调用 `POST /api/v1/auth/logout`，仅撤销该次登录。禁用账户撤销所有会话，重新启用后需重新登录。轮换、重放撤销和登出后，旧 WebSocket 在下一帧或空闲巡检时复核，巡检间隔 3 秒。

## 网关选路和发现

- `POST /api/v1/eco/chat` 和 `/ws/v1/chat` 的 chat 消息可传 `difficulty`（`"auto"` 或整数 1–5）与 `authorized_models`，可加 `max_cost_micro_usd`。结果带 `route`。原有手动选择及备用逻辑保持独立。
- 管理员通过 `POST /api/v1/models/discover` 指定已登记的 `model` 查询兼容供应商型号。返回的型号不自动加入授权清单。详见[网关配置与预算](AI_GATEWAY.md)。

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

## P0-D1 · DeskBox 项目身份绑定（开发分支，冻结版尚不支持）

用户会话 Bearer，须有 deskbox 范围。新增 `PUT /api/v1/deskbox/project-bindings/{native_id}`，独立于 ECO 授权。native_id 取原生 WorkspaceStore 的稳定 ID。输入二选一。仅本地项目不发请求。不要上传本机根路径、私有笔记或未经确认的字段。

```http
PUT /api/v1/deskbox/project-bindings/ws_0123456789
Content-Type: application/json

{"confirmed":true,"project":{"name":"合成项目"}}
```

新建同步关系时令云端 id 等于 native_id。已有项目须先读取云端详情，明确选中后改用如下请求体。

```json
{"confirmed":true,"target_id":"已有云端项目ID","expected_revision":3}
```

200 返回 {item, changed}。item.id 是所有子资源及授权使用的云端标识，item.data.native_project_id 是本机标识。绑定旧记录仅添加关联元数据并写入新修订，原 ID 不变。重发已绑定的相同关系返回当前记录、changed=false，不再加修订。幂等由账户下的绑定关系保证，不依赖随机请求键。显式绑定不改云端业务字段；正常内容更新仍使用 PATCH 和 expected_revision。首次同步时名称按 NFKC、首尾空白和大小写规范化，仅用于阻止误建，不据此自动关联。

401/403 身份或权限，404 本账户下没有目标，409 PROJECT_MATCH_REQUIRED、PROJECT_BINDING_CONFLICT、PROJECT_DATA_CONFLICT 或 REVISION_CONFLICT 需人工选择或重新比对，422 缺少明确确认或输入无效。503 NODE_OFFLINE 未保存；超时须按同一 ID 复核。禁止退回 POST 自动建项。原有 v1 接口和数据表保留。远程模式要求网关和节点都支持 bind_project，旧节点应拒绝未知操作；该操作不在云暂存队列中。客户端持久重放、跨端绑定界面与版本兼容实机验证仍待完成。此接口无解绑、删除或授权扩大能力。
