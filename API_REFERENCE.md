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
