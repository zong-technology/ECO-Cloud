# 升级与回滚

普通软件升级从可信签名发行目录执行。升级检查协议主版本、包版本、发布通道、公钥签名、校验清单及离线镜像身份。维护前应核对至少能容纳完整备份、新数据副本和新旧软件的磁盘空间。签名私钥由发行人保管，运维只需要独立来源的公钥。

```sh
scripts/upgrade.sh --instance "$INSTANCE" --release "$PACKAGE" --public-key "$PUB" --channel candidate --dry-run
scripts/upgrade.sh --instance "$INSTANCE" --release "$PACKAGE" --public-key "$PUB" --channel candidate
scripts/healthcheck.sh --instance "$INSTANCE"
scripts/rollback.sh --instance "$INSTANCE" --dry-run
```

升级先准备镜像或原生依赖，停止旧版本写入，备份并校验当前环境。将数据恢复到另一目录（NAS 另用全新 PGDATA），新软件只在此副本执行应用内数据库迁移。新服务通过健康检查后才写入实例指针，保留 previous.json 和原数据。在验证或启动失败时重新指向旧代码和旧数据。pending.json 记录变更进行中的旧、新状态；中断后再次运行受管命令会先恢复旧状态。

显式调用 `scripts/rollback.sh --instance "$INSTANCE"` 会先备份升级后数据，再重新启用旧版目录及其旧数据。升级后新事务完整保留在回滚前备份和新分支数据目录，是否合并必须单独评审。不会尝试将不兼容 schema 原地降级。已是当前提交的再次升级直接返回状态。

如切换涉及公网或 NAS 更换，核对 API、节点在线身份、设备和客户端版本，在维护窗口内人工切回 DNS 或旧入口。数据库写入主节点每一时刻应当唯一。ESP32 更新须对板号、镜像尺寸、分区、供电状态与签名进行独立验证，正式刷写仍由操作者确认。
