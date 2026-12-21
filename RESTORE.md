# 隔离恢复

选取一个从未创建的目标目录，将恢复盘、应用依赖与受信任版本准备好。不要选择旧服务的数据根。先复核清单，生成独立恢复副本。

```sh
scripts/verify.sh --backup "$STORE/$BACKUP_ID"
scripts/restore.sh --backup "$STORE/$BACKUP_ID" --to "$NEW_DATA"
```

恢复器拒绝非空或已存在的目标、路径穿越、额外或遗漏文件、哈希不一致、数据库完整性错误。它逐项拷贝后再次复核，并在新目录写恢复回执。旧环境和原始备份可以继续回滚。已有目标上的重复执行会清楚报错，便于避免覆盖唯一副本。

含 postgres.dump 的独立恢复需在目标主机装好相容 PostgreSQL 客户端，配置限权 pg_service.conf 和凭据。执行 `scripts/restore.sh --backup "$B" --to "$NEW_DATA" --target-pg-service recovery_admin --pg-new-db eco_rehearsal_1`。工具用 createdb 创建指定的全新数据库，再以单一事务恢复。目标库如果已存在会失败。restore 失败后可能保留仅用于隔离诊断的新库，修复后换新名称再试。恢复后的应用账号需按 DATABASE_DESIGN.md 检查 schema 权限。受管 NAS 升级会新建 PGDATA，并以 eco_node 角色恢复。

密钥资料在另一目标还原。使用独立保存且权限受限的恢复密钥。

```sh
python scripts/ops.py restore-secrets --package "$SECRET_PACKAGE" --key-file "$OFFSITE_KEY" --to "$NEW_SECRETS"
```

恢复到新部署时，在服务停止状态将本次恢复产生的业务目录绑定为新实例 data 目录。可用 MIGRATION.md 的受管导入命令。核对数据文件与独立的 secrets/queue_key、模型配置、节点令牌一致，完成账号、记忆、任务、授权项目、附件 SHA 和队列序号检查后再进行跨网配对。已有节点的归属锁 node-pairing.json 与用户数据库应一同迁移。更换所有者需重新明确授权。

测试以 tests/test_ops_backup.py 的隔离样本验证 SQLite、附件、已绑定节点归属、密钥分离、校验破坏和目标保护；含 PG 的端到端结论见 TEST_REPORT.md。
