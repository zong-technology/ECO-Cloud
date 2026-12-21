# 云服务器部署

适用于安装 Docker 与 Compose 的 x86_64 Debian 或 Ubuntu。部署前在测试实例验证包版本、镜像或 Python 依赖和隔离恢复。云端安装一个模块化 FastAPI 应用和反向代理。2 vCPU / 2 GiB 机器可先用已构建的离线镜像，节省编译时资源。

1. 在受管云主机上为本项目准备独立目录和存储配额。核对 80、443、本机健康端口和现有服务。
2. 复制 .env.cloud.example 到仓库外，用自己负责的 5 个域名替换 example.invalid。按用途分别配置 ECO_DOMAIN、DESKBOX_DOMAIN、API_DOMAIN、DEVICE_DOMAIN、ADMIN_DOMAIN，并填写 TLS_EMAIL。现有 NAS 域名仍由原服务维护。DNS 与公网切换均由操作者完成。
3. 使用经过签名验证的发行包安装。示例提供预览命令。

```sh
scripts/install.sh --mode cloud --instance "$INSTANCE" --env-file "$CLOUD_CFG" \
  --release "$PACKAGE" --public-key "$PUB" --channel candidate --dry-run
```

4. 检查配置后执行安装，再运行 `scripts/start.sh --instance "$INSTANCE"`。启动时自动建立首个管理员。Caddy 仅接代理和 TLS，应用端口映射到 127.0.0.1。安装及启动会访问镜像源，真正公网 TLS 签发仅在实际云主机运行时发生。
5. 登录管理台建立 node 类型凭据，保存一次性令牌至新 NAS 的 secrets/node_token。云端不需要 PostgreSQL 公网连接。检查健康与域名，确认浏览器 WSS、长期记忆在线/离线提示及本地模拟模型状态。
6. 允许的模型和费用边界通过受管私有配置进入容器。外部访问授权与预算见 AI_GATEWAY.md。模型配置 JSON 若使用文件，应放入私有挂载目录并在实例专用 Compose 扩展中显式映射。仅使用配对后可见的服务接口管理状态。
7. 按 BACKUP.md 安排数据库快照、附件、密钥单独异地保存。Caddy 证书卷由专用 Compose 项目拥有，跨节点可在授权域名重新签发，需要连续证书状态时将证书资料视作密钥独立备份。公网域名、真实 CA 签发、低带宽及跨运营商连接需另行验证。
