# 备份

从同一恢复点分别管理源码、部署材料、业务快照、配置及密钥。普通发行包取固定 commit 的已跟踪源码，包含依赖锁、迁移、代理、固件、Web、SDK 和校验清单。上游源码导出可用 --upstream 显式指定，详见 MIGRATION.md。源码包排除真实 .env、本地数据库和密钥扩展名。模型配置文件应只放在部署秘密目录。

## 一致性与数据

```sh
scripts/backup.sh --instance "$INSTANCE" --store "$STORE" --tier daily
scripts/verify.sh --backup "$STORE/$BACKUP_ID"
```

受管备份先短暂停止写入服务，NAS 模式保留 PostgreSQL 服务以生成事务一致的 pg_dump 自定义格式，结束后恢复原服务状态。SQLite 使用在线备份 API 生成独立数据库并执行 integrity_check。每份数据备份包括根目录 SQLite 数据库、files 下的附件和未完成分块、operations 回执、节点配对归属 node-pairing.json；NAS 另有 postgres.dump。排队密文所在 SQLite 与普通业务一同保存，解密密钥放在单独的备份。模型供应商密码不在明文业务备份中。业务正文可识别个人，备份目标应是有权限边界的加密存储。

非受管数据目录可用 `scripts/backup.sh --data-dir "$STOPPED_DATA" --store "$STORE"`，多库或 PG 加附件的场景先静止所有写入者。原生 PG 借助本机 pg_dump、pg_restore、psql 及私有 pg_service.conf、pgpass，通过 --pg-service 选择预先配置的备份身份。建快照前后复核资料集合、文件时间及 WAL 变化。文件按相对路径列入清单，拒绝符号链接。每份备份目录用 UUID 命名，经临时目录、全包复查后发布。manifest.json 记录编号、UTC 时间、版本、提交、数据库版本、总字节、全部文件与 SHA-256。

## 密钥恢复材料

使用已建立的 Fernet 密钥文件。生成恢复密钥时在独立受保护的密钥存储介质执行，路径不得与数据包、实例或密钥包重叠。下面的示例受当前目录权限保护。不要将恢复密钥连同备份复制到同一位置。

```sh
(umask 077; python -c "from cryptography.fernet import Fernet; import sys; open(sys.argv[1],'xb').write(Fernet.generate_key())" "$OFFSITE_KEY")
python scripts/ops.py backup-secrets --instance "$INSTANCE" --package "$SECRET_PACKAGE" --key-file "$OFFSITE_KEY"
```

此独立档案仅收录实例 config.env 和 secrets 中的常规小文件，包含管理员初始化、PG、模型服务环境及节点凭据。真实 API key 不进入 Git 和普通源包。恢复步骤见 RESTORE.md。

## 周期、保留与异地

可按需安装 deploy/systemd 的用户服务及 daily、weekly、monthly 计时器。在 ~/.config/eco-cloud/backup.env 配置 ECO_SOURCE、ECO_INSTANCE、ECO_BACKUP_STORE 三个绝对路径。将 unit 放入 ~/.config/systemd/user，按自己需要启动相应计时器。计时器调用实际备份脚本；备份执行期间可能短时中断服务。所有类别都包含一致数据库和附件，周/月备份可独立恢复。避免同一实例多个备份窗口重叠。

周期备份默认每日保留 7 份、每周 4 份、每月 6 份。可用 ECO_DAILY_KEEP、ECO_WEEKLY_KEEP 和 ECO_MONTHLY_KEEP 调整。可用 `python scripts/ops.py retention --store "$STORE" --tier daily --keep 7` 查看到期项。追加 --apply 后仅移动到 .retired 供复核。释放物理空间前须单独确认异地副本与恢复演练。升级及回滚前自动备份当前数据。当前源码升级器把 candidate 的数据迁移限定在新恢复目录。

`--replica "$OFFSITE_MOUNT"` 将备份复制到已挂载的异地目标并再次执行完整校验。接口拒绝同一文件系统设备号，物理位置和独立故障域仍需管理员核实。相同 NAS 盘多个目录不计入异地灾备。异地目标断线会报失败，已生成的本地备份仍可验证和补传。远程对象存储目标可用维护者自行管理的挂载后端，现场可靠性需测。
