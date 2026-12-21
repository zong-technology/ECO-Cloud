# 更换云主机或家庭数据节点

## 创建可携发行

在可信构建机对干净 Git commit 使用 scripts/release.py。输出目录须为新的发行位置。以下变量指向已检出的原仓库目录、已生成的 Python 轮包目录和仓库外的 Ed25519 发行私钥。

```sh
python scripts/release.py --output "$OUT" --ref HEAD \
  --upstream ECO="$ECO_SOURCE" --upstream DeskBox="$DESKBOX_SOURCE" \
  --wheelhouse "$WHEELS" --sign-key "$RELEASE_KEY" --archive
```

要获得容器离线恢复能力，源机先完成对应模式的 Docker 安装，再向发行命令追加多个 --image。应用镜像名在实例 instance.json 中为 eco-cloud:版本-commit前12位，NAS 或云模式另需归档 deployment.json 锁定的 PostgreSQL 或 Caddy 镜像。offline/images.tar.gz 保存镜像层，release.json 记录镜像 ID。安装器兼容较早的 images.tar。目标机 --offline 要求本地归档和版本匹配。原生环境可用已备份的 wheels 完成无网 pip 安装。数字签名验证用独立可信渠道保存的公钥。无签名源码只能作为开发基线使用。发行库的上游快照保留 SHA、标签及排除清单。整部 Git 历史可另用已审查的 git bundle 归档，源码包默认仅含固定快照。

## 流程

1. 记录旧实例版本、提交、API 主版本、数据库迁移版本、节点所有者、镜像 ID 和可用空间。停写期间执行数据、配置及密钥分开的完整备份。
2. 在新目标验证发行签名、快照、恢复密钥与 CPU/OS 兼容性。原生模式优先采用相同 Python 主/次版本和对应平台的锁定依赖，跨架构必须重新构建。
3. 在目标创建全新部署实例，使用独立端口、目录、域名配置。联网构建可用固定源码与 Dockerfile，离线恢复用 --offline、预先保存的镜像和依赖。
4. 在新环境导入配置并授权连接。用 `scripts/migrate.sh --data-dir "$STOPPED_DATA" --store "$STORE" --to "$NEW_DATA"` 或 `--instance "$OLD_INSTANCE"` 完成快照及完整性校验、还原到新目录。PG 源可加 --pg-service，目标需 --target-pg-service 及 --pg-new-db，目标库须从未创建。跨机时先 backup，完整复制备份和清单，再在目标使用 restore 命令。临时断网不改变旧实例。
5. 执行 `python scripts/ops.py import-backup --instance "$NEW_INSTANCE" --backup "$B"`可在全新受管实例启动前将完整快照导入。用恢复的队列密钥和工程文件核对所有者，旧节点完全停止写入后再授权新节点连接。
6. 启动目标做 healthcheck。分别验证 ECO/Desktop/Admin 浏览、模型连接测试（先使用本地测试模型）、ECO 设备模拟协议、DeskBox 项目读回、两产品权限和附件内容/校验。记录与旧状态的修订、记录数及关键查询，并确认设备真实在线或未连接。
7. 确认后由管理员执行正式流量、域名、客户端入口或凭据切换。在人工确认前不修改 DNS、原服务器、原数据库或原 NAS。保持旧服务的源码、配置和数据可用于回退，已切换后的新写入要单独备份和对账。

测试合成样本恢复不代表异地容灾演练。Windows 客户端、真实供应商、NAS 与硬件事项分别留痕。
