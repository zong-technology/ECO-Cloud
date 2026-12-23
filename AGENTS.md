# ECO Cloud 开发纪律

- 恢复时依次读 [唯一下一步](docs/NEXT.md)、[需求](docs/REQUIREMENTS.md)、[分版本证据](docs/ACCEPTANCE.md)，再核对 Git 状态、CURRENT_STATE.md、ARCHITECTURE.md、FEATURE_MATRIX.md。旧报告是快照，最近用户指示优先。
- 单 Agent 顺序实施，优先 Astra High / Standard。先复用已有成果，只回归受影响模块和必要集成。每阶段保全提交、脱敏日志和独立下载物，不能删除唯一副本。
- 遵守 manifests/upstream.json 锁定的 ECO 和 DeskBox 各自指引。原仓库、开发分支、稳定标签和用户数据只读。独立分支开发。产品只经版本化 API 和授权事件协作，禁止跨库。
- 本轮限额跨会话、工具与实例共享，本轮已结束，已用 8 次、已报告 248 Token，余 2 次不再使用。用户按请求数和 Token 授权，未知价格、历史费用和 1 元证明不阻塞。禁重试，保留已失败的尝试和预留，见 docs/NEXT.md。任何探测都计数。严禁明文密钥进入代码、聊天、终端输出、日志、Git、客户端、镜像或交付。
- 默认临时目录、合成数据和隔离服务。禁止擅自付费、购机、部署、改生产 NAS、覆盖数据、刷写、猜测 GPIO、操作工业控制设备或暴露数据库。高影响动作须单独批准。
- 分列实测、模拟、未测、FAIL、BLOCKED 和版本。未通过全部门槛不得宣布正式上线。当前只允许下一步列明的工作。
