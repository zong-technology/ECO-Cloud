# Aveia Cloud 飞牛 fnOS 家庭节点

在新的项目目录运行独立 Compose 项目。旧测试容器、挂载、域名和 Home Assistant 继续由其原有目录维护。确认飞牛允许当前用户运行 Docker 且数据目录有足够配额。可先在另一台 Linux 机器完成整套验证。

NAS 模式运行 Home Node、PostgreSQL 两个进程。Compose 未映射 PostgreSQL 端口。database 的 business 网络为内部网络，node 可主动向云端建立 WSS。默认限制 node 192 MiB、数据库 320 MiB，数据库 shared_buffers 为 64 MiB，连接数上限 20。可通过 config.env 修改限制，并依据本机其他服务的实测用量复核。

1. 在云端创建配对节点，从受信任渠道将一次性节点令牌写入仓库之外的私有文件。复制 .env.nas.example，设置实际 HOME_NODE_URL，生产使用 wss。
2. 在新目录指定安装模式与凭据。下方变量由维护者设置。

```sh
scripts/install.sh --mode nas --instance "$NAS_INSTANCE" --env-file "$NAS_CFG" \
  --node-token-file "$TOKEN_FILE" --release "$PACKAGE" --public-key "$PUB" --channel candidate
scripts/start.sh --instance "$NAS_INSTANCE"
scripts/healthcheck.sh --instance "$NAS_INSTANCE"
```

3. 在云端状态页验证节点在线，使用测试帐号建立一条记忆、上传合成工程附件并读回。停本测试实例的 node 后确认离线状态；恢复连接后核对有界队列及权限。真实工程文件和授权语音要另按保留策略处理。
4. secrets/pg_admin 与 secrets/pg_app 独立，业务节点通过 eco_node 角色访问专用 eco_business 数据库。pgdata、业务附件、node-pairing.json 归属材料均需保存。逻辑备份使用 pg_dump，不复制运行中的 PGDATA。
5. 更换 NAS 时先在旧节点停写并备份，再在新节点独立恢复。相同 owner 与凭据的两个节点不要同时处理写入。确认数据一致后人工切换令牌、方向或 DNS。旧数据可用于回退。

容器运行需使 PostgreSQL 镜像内的 postgres 用户能读部署所提供的密码文件。受管脚本在宿主 0700 目录中提供仅供对应容器读取的密码文件。fnOS 真实 Docker 版本、文件系统 ACL、跨网与设备硬件尚需现场验收。
