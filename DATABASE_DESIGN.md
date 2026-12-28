# 数据库与业务事务

## 数据归属

| 数据 | 部署位置 | 范围 |
| --- | --- | --- |
| 账户、哈希密码、设备、令牌摘要、配对、控制面审计 | 云端 `control.sqlite3` | 基础表见 `database/migrations/control_001.sql`，可选续期见 `database/migrations/session_refresh_001.sql` |
| ECO 业务记录 | 数据节点 `eco.sqlite3` 或 PostgreSQL `eco_data` | 生活任务、提醒、记忆、经同意保存的图片 |
| DeskBox 业务记录 | 数据节点 `deskbox.sqlite3` 或 PostgreSQL `deskbox_data` | 项目、任务、事件、标签、仪表、验证记录、分析结果、文件和授权提议 |
| 附件字节 | 数据节点 `files/` | 产品、用户目录以及服务器派生文件名 |
| 出站节点的账户绑定 | 数据节点 `node-pairing.json` | 版本和用户标识 |
| 用户明确选择的离线操作 | 云端 `queue.sqlite3` | 有界加密队列及缓存偏好，密钥独立保管 |

开发模式使用 Python SQLite，NAS 模式支持 PostgreSQL 16 和 psycopg 3。两个产品分别通过版本化业务接口调用数据层。PostgreSQL 在每个事务内固定当前业务 Schema，SQL 使用绑定参数。数据库凭据只交给执行数据层的服务。生产数据库角色、网络权限和卷路径由部署侧配置。外部用户不能提交表名、SQL 或文件路径。

## 业务 Schema 1

| 表 | 主键或索引 | 用途 |
| --- | --- | --- |
| `schema_migrations` | version | 已应用迁移及脚本 SHA-256 |
| `records` | user_id, kind, project_id, id | 当前记录，数据为 JSON，包含修订号和 UTC 创建、修改时间 |
| `revisions` | 上述键加 revision | 每次成功写入的不可变业务快照 |
| `receipts` | user_id, request_key | 同事务写入的操作指纹及响应，永久删除时清理对应响应正文 |
| `uploads` | user_id, kind, project_id, id | 未完成的文件元数据、已确认偏移和活动时间 |
| `pending_unlinks` | user_id, project_id, id | 文件删除的持久清理意图 |

ECO 记录与项目主记录在内部以空项目标识存储，通过接口输出 null。DeskBox 子记录必须引用当前用户拥有的项目。每次查找限定产品、用户、类型和项目。创建项目和其子对象各自生成稳定 ID；导入允许使用经过验证的原有标识。删除存在业务记录或上传会话的项目返回冲突。

列表按创建时间与 ID 升序分页，也支持按更新时间和 ID 倒序。limit 范围 1 至 1000，offset 非负。根记录上建立所属范围和分页复合索引，过滤支持有界标量字段。关键词筛选基于参数化子串匹配，上层 ECO 继续执行可见性判断和相关性排序。

## 写入、删除和修订冲突

SQLite 写事务使用 BEGIN IMMEDIATE。PostgreSQL 按产品和用户获取事务级 advisory lock，在同一事务内校验归属、幂等键、关联授权、旧修订，写当前值、历史和回执。并发同键同内容重试返回同一结果，不同请求复用同一键返回 409。更新和删除必须给出预期修订号，过期请求返回 REVISION_CONFLICT。需要保留授权的域操作可在事务内增加 requires 修订条件。

用户确认永久删除时，同事务删除现值和全部业务历史，之前的写入回执保留防重标记并销毁响应正文。之后重放旧写请求返回 410。SQLite 启用 secure_delete。文件永久删除登记待清理的服务器派生路径后解除链接。设备、文件系统快照和历史备份有独立保留周期，恢复演练应复核还原的历史数据范围。

## 迁移与恢复

`database/migrations/business/001_objects.sql` 为两个业务库共用的首个迁移。启动时在独立事务内创建或核对版本和 SHA-256；迁移中断回滚。版本超出程序能力、历史散列变化、迁移记录不连续或缺少对应迁移都会阻止启动。新版本用递增 SQL 文件和对应测试演进。使用旧程序回滚时，选择与之匹配的隔离恢复副本。[回滚手册](ROLLBACK.md)

备份需在同一静默区间内覆盖两个业务数据源、文件卷和节点账户绑定。PostgreSQL 使用逻辑备份，SQLite 用一致性快照；单独备份网关控制库。云队列密钥和节点令牌与普通数据备份分开。将恢复目标指向新目录或单独 PostgreSQL 实例，再核对用户归属、修订、文件内容和上传偏移。[备份手册](BACKUP.md) [恢复手册](RESTORE.md)

## 实测口径

SQLite 本地契约 5 项通过。使用隔离的 postgres:16.11-bookworm 实例复跑同一套可移植用例 4 项通过，覆盖并发幂等、授权条件、跨项目隔离、历史与删除、分块恢复、校验、文档续版及确定性分页。未来 Schema 的启动拒绝在 SQLite 上验证。未在用户已有 SQLite 或生产 Postgres 上执行自动迁移。可选 pgvector 与大量历史记录下的专用索引留作后续升级。

RC2 在控制库 v1 中通过 device_telemetry_001.sql 幂等增加 light_devices。仅 lightweight 终端有记录，关联 devices.id，保留单条有时限的诊断请求和最近确认的状态。旧客户端的默认身份保持不变。控制库备份包含此表。后台模型配置独立于业务库，在实例 secrets/web/catalog.enc 保存密文，独立密钥 secrets/model_key 通过只读挂载提供。此目录只进入单独的加密配置备份。

## 会话续期扩展

控制库 v1 启动时幂等创建 `refresh_tokens`，不改变现有 `tokens` 格式。每次可续期登录分配独立 family。部分唯一索引限制每组仅一条未消费记录。刷新摘要与对应访问摘要独立于访问令牌清理，保留至该组撤销或到期后下次签发。轮换与重放撤销均在 SQLite 写事务内完成。控制库备份含认证状态，回滚、恢复旧快照前应在隔离副本中撤销用户会话并清空对应刷新记录，避免旧凭据恢复有效。旧程序不处理刷新记录。
