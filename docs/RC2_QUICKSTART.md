> 以下保留 health.1 的历史说明。native.1 请使用同版 NATIVE_RC2.md、Native1-Install.zip 和新清单，不能混用同名压缩包。

# ECO Cloud RC2 新机安装与接入

## 先选择安装方式

下载修订版应用归档 tar.gz 及配套的 ECO-Cloud-RC2-Install.zip。先用可信渠道保存的候选公钥验证签名校验单，具体命令见 RC2_ACCEPTANCE.md。将附件 ZIP 解压到归档所在目录后双击 `RC2-setup.html` 即可在本机生成定制命令，支持 IP 隧道、域名单机、云端加家庭节点以及独立 Linux 家庭节点。页面没有连接服务器的权限，不需要输入 API Key、SSH 密码或配对令牌。受管浏览器若禁止打开本地页面，可以直接走第 2 节的终端向导。NAS 模式仅限已准备 Docker 等依赖的独立授权测试机，令牌在交互终端内输入。请勿直接对在用的飞牛系统执行。

单独下载签名 tar.gz 时仍需另外取得下列四份配套文件。图形向导是套件附带工具，未改动已验收的应用镜像和 tar.gz。安装器 `install-archive.sh` 的 SHA-256 为 `1093a8a8400e3bc1df1b05760443b260d32d5af9bc9192f647579ddc90e1cc4c`。

## 1　准备服务器

本轮先做本地和虚拟机验证。不要在原飞牛 NAS 上试装。安装器支持 x86_64 Ubuntu 24.04 LTS、Debian 12/13。联网初始化需要系统软件源、Docker 官方软件源和可用系统时间。新机使用干净的系统，管理员应先确认安装 Docker 与启用开机服务。已有可用 Docker 时保留已有容器环境。已有 Docker 但缺少 Compose 时请按原渠道补装 v2.24+。未安装 Docker 的全离线环境需要额外准备系统包。

把以下五个文件存放在服务器同一个仅管理员可写的目录。保留原文件名。安装器和公钥是信任起点，请从可信渠道取得，并从独立记录核对公钥的 SHA-256。

- `install-archive.sh`
- `ECO-Cloud-Release-v1.0.0-rc.2.tar.gz`
- `ECO-Cloud-Release-v1.0.0-rc.2.tar.gz.sha256`
- `ECO-Cloud-Release-v1.0.0-rc.2.tar.gz.sha256.sig`
- `candidate-public.pem`

本候选公钥文件 SHA-256 为 `c54f4d111c2609bd296e8b20ce8bf1c5ee026ed5ec48629538c2c0e0d28b9970`。正式发布须另建受控签名信任链。可使用 `sha256sum candidate-public.pem` 核对。

## 2　执行一条命令

在上述目录执行。安装器先核验外层签名和压缩包，再运行中文向导。加 `--dry-run` 只验证外层文件。宿主已有 Docker、Compose、Python 3.11+ 和 python3-cryptography 时可省略 `--bootstrap`。

```sh
sudo sh install-archive.sh ECO-Cloud-Release-v1.0.0-rc.2.tar.gz candidate-public.pem --bootstrap
```

| 选择 | 使用场景 | 需要准备 |
| --- | --- | --- |
| 1 | 云端应用，家庭节点保存业务数据 | 域名、证书联系邮箱、管理员名，随后配对家庭节点 |
| 2 | 公网单机，暂时没有 NAS | 域名、证书联系邮箱、管理员名，使用服务器本地 SQLite |
| 3 | 暂无域名，在电脑上安全试用 | 只需管理员名。服务绑定服务器 127.0.0.1 |
| 4 | 独立家庭节点 | 已经授权的 WSS 地址、设备配对令牌，保留现有容器 |

无 NAS 时可先选 2 或 3。模式 2 的业务数据不会自动搬到 NAS。切换前执行完整备份、迁移和一致性检查。公网模式要将一个新域名的 A 记录指向服务器，如 `eco.zhonging.top`。仅在有可达 IPv6 时配置 AAAA。允许 TCP 80、443 到 Caddy。保留已有 NAS 域名，禁止开放数据库端口。默认 ACME 签发与续期，验证以客户端 HTTPS 证书链为准。非默认端口和多域名见 `.env.cloud.example`。公网模式首次运行需拉取锁定的 Caddy 镜像，NAS 模式需拉取 PostgreSQL。单机包内含应用镜像。

非交互安装可在上述命令后追加 `--mode cloud --domain cloud.example.com --tls-email ops@example.com --local-data --username operator`，替换为自己的域名与邮箱。仅限已获授权的实际部署。

## 3　首次访问

安装成功后，在服务器私密终端通过 `sudo cat /opt/eco-cloud/secrets/bootstrap` 取用随机密码。用户名默认 `operator`。请将凭据保存在密码管理器中，不要发到聊天或工单。

- 域名方式打开 `https://你的域名/admin`、`/eco`、`/deskbox`。这三个入口共用 HTTPS 443。手机和 Windows 可从登录页「连接服务器」输入新地址，打开目标站点后在该站点重新登录。切换服务器时不转发原会话。
- 仅 IP 时选 3。在电脑另开终端运行 `ssh -N -L 18780:127.0.0.1:8780 你的SSH用户@服务器IP`。确认服务器指纹，保持会话，再打开 `http://127.0.0.1:18780/admin`。手机建议使用已签发有效证书的域名。禁止在公网裸露 8780。
- 默认管理员负责配置，日常访问请从「用户与权限」创建成员账户。不同账户的个人记录独立。跨端同步测试使用同一成员账号。

## 4　在后台添加模型

1. 进入管理台「模型与用量」，点「添加模型」。默认只有 local-test，仅验证协议。
2. 选择 DeepSeek 或 OpenAI 兼容接口，填写唯一编号、显示名称、供应商模型名及 API Base URL。后台接受公网 HTTPS 443。密钥只在输入和提交时经过浏览器，保存后清空输入框，服务器加密持久化，读取接口不回传。避免浏览器自动填充及第三方密码插件记录。
3. 按供应商实际支持勾选文字、流式输出、推理、待办提议、视觉或语音。媒体模型需填写单次费用上界，DeepSeek 文字适配器不接受音视频能力。
4. 从官方价格页核对每百万 Token 的美元费率。首次保留日、月预算为 0。两项均为正且有足够余额才可付费调用。设置按全站 UTC 生效，按登记费率和用量预留，不能替代供应商账户硬限额。
5. 点「保存服务器配置」。保存本身不访问供应商。获费用授权后再选「测试连接」并确认 ping，或在能力注册表点「设为默认」。文本模型每轮仍需在 ECO 确认允许外发。媒体能力需用对应受权样本分别验收。
6. 轮换密钥时编辑原记录并重新输入。留空保留原值。更换地址或供应商请用新编号，停用旧模型。SSH 独立清单使用 `sudo /opt/eco-cloud/ecoctl models`。两个清单的编号不能重复。首次用后台保存后，全站预算以后台为准。

## 5　检查及恢复

```sh
sudo /opt/eco-cloud/ecoctl healthcheck
sudo /opt/eco-cloud/ecoctl backup --tier manual
sudo /opt/eco-cloud/ecoctl uninstall --dry-run
```

重复执行同一发行版安装会复用原配置和数据库。服务随 Docker 启动，手工停止后用 `ecoctl start`。仅在确认卸载时追加 `--confirm` 替换 `--dry-run`，会停止和移除本实例容器及网络，保留卷、业务数据、密钥和版本。普通备份不含密钥，另做 `backup-secrets` 加密备份并将恢复密钥异地保存。升级从已验证的新发行目录执行，切换失败会尝试恢复原进程和数据。迁移到另一台机器时应先安装空实例并导入备份，具体使用 BACKUP.md、RESTORE.md、MIGRATION.md 和 ROLLBACK.md。

## 6　多端验收

- Windows 和 iPhone 可使用同源 Web 工作台，iPhone 可将入口添加到主屏幕。登录后在 ECO 新建测试待办，在另一端刷新核对。DeskBox 在项目工作区添加项目，在另一端确认项目 ID，再测试任务、事件和文件。工程分析仅处理明确选定的离线资料。原生客户端与 Web 验收分开记录。
- 在发行包解压目录使用 Python 3.12，安装 `httpx==0.28.1`、`websockets==16.0`，执行 `python scripts/client-check.py https://你的域名 测试用户名`。程序隐藏密码输入，只访问当前账号和 local-test，不输出项目内容。有项目时读取首个项目的任务、事件和资料索引。
- ESP32-S3 与 ESP8266 在「实体设备」分开选择类型、生成设备令牌。连接 `wss://你的域名/ws/v1/device`，使用自己的凭据和可信 CA。S3 引脚资料不齐时保持诊断模式。轻量终端仅能响应状态请求。
- 家庭节点使用独立 node 令牌连接 `wss://你的域名/ws/v1/home-node`。在云端核对在线状态、断网提示和恢复后的记录修订。家庭端不需要公网 IP 或入站端口。未获现场授权前不修改 fnOS。
