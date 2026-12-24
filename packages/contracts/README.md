# Cloud 共享契约 1.0

openapi-v1.json 来自 FastAPI 应用的实际 Schema。运行时经认证读取 /api/v1/system/openapi。设备和家庭节点帧使用各自独立的 1.0 协议，见仓库根部 ECO_DEVICE_PROTOCOL.md 和 HOME_NODE.md。客户端先检查主版本与错误码，再按能力使用新增字段。
