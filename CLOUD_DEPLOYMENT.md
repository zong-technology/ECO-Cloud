# Aveia Cloud 云服务器部署

若下载的是 `aveia-cloud-<版本>.tar.gz`，请先读[便携源码包说明](DEPLOYMENT.md#便携源码包)。以下步骤适用于配有签名清单的发行包。

使用签名发行包时，在新服务器运行解包目录的 `sudo ./deploy.sh --bootstrap --public-key /安全位置/candidate-public.pem`。支持 Ubuntu 24.04、Debian 12/13 x86_64。向导默认以一个域名访问三个 Web 入口及 API/WSS。80/443 需要可用，云端只在环回暴露应用健康端口。需要用五个子域名时传入按 `.env.cloud.example` 填写的 `--env-file`。 [部署入口](DEPLOYMENT.md)

## 分域配置与运行

部署前在测试实例验证包签名、镜像和隔离恢复。云端安装一个模块化 FastAPI 应用和反向代理。2 vCPU / 2 GiB 机器可直接加载包内应用镜像。

1. 在受管云主机上为本项目准备独立目录和存储配额。核对 80、443、本机健康端口和现有服务。
2. 复制 .env.cloud.example 到仓库外，用自己负责的 5 个域名替换 example.invalid。按用途分别配置 ECO_DOMAIN、DESKBOX_DOMAIN、API_DOMAIN、DEVICE_DOMAIN、ADMIN_DOMAIN，并填写 TLS_EMAIL。现有 NAS 域名仍由原服务维护。DNS 与公网切换均由操作者完成。
3. 使用经过签名验证的发行包安装。示例提供预览命令。

```sh
scripts/install.sh --mode cloud --instance "$INSTANCE" --env-file "$CLOUD_CFG" \
  --release "$PACKAGE" --public-key "$PUB" --channel candidate --dry-run
```

4. 检查配置后执行安装，再运行 `scripts/start.sh --instance "$INSTANCE"`。启动时自动建立首个管理员。Caddy 仅接代理和 TLS，应用端口映射到 127.0.0.1。安装及启动会访问镜像源，真正公网 TLS 签发仅在实际云主机运行时发生。
5. 登录管理台建立 node 类型凭据，保存一次性令牌至新 NAS 的 secrets/node_token。云端不需要 PostgreSQL 公网连接。检查健康与域名，确认浏览器 WSS、长期记忆在线/离线提示及本地模拟模型状态。
6. 用发行包的 `scripts/configure-models.sh --instance "$INSTANCE"` 配置模型和预算。实例自动挂载私有模型清单。签名升级承接实例私有配置，业务备份与密钥备份仍独立。
7. 按 BACKUP.md 安排数据库快照、附件、密钥单独异地保存。Caddy 证书卷由专用 Compose 项目拥有，跨节点可在授权域名重新签发，需要连续证书状态时将证书资料视作密钥独立备份。公网域名、真实 CA 签发、低带宽及跨运营商连接需另行验证。
