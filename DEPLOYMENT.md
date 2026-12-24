# 安装与本地启动

发行版本见 VERSION。容器使用 Docker 与 Compose v2.24+。应用镜像自带 Python 3.12。宿主的一键入口使用系统 Python 和签名校验库，可用 `--bootstrap` 在支持的新系统上安装依赖。默认每套安装生成随机项目名与私有实例目录。业务数据、密钥、版本和备份分别放在 data、secrets、revisions 和 backups。

## 将签名包部署到新服务器

支持 Linux x86_64。自动装依赖覆盖 Ubuntu 24.04 LTS、Debian 12 和 Debian 13。先把发行包解压到服务器，把公钥通过独立可信渠道放在发行目录外。公网使用时，将选定域名解析到该服务器，并在防火墙开放 TCP 80/443。向导可用同一个域名提供所有入口。

```sh
cd ECO-Cloud-Release-v1.0.0-rc.2
sudo ./deploy.sh --bootstrap --public-key /安全位置/candidate-public.pem
```

向导询问部署模式、访问域名、证书联系邮箱和管理员名。默认安装到 `/opt/eco-cloud`，保存随机管理员密码到该实例的 `secrets/bootstrap`。安装器加载已签名清单内的应用镜像，补齐所选模式需要的锁定镜像，启动并验证本机健康。公网入口还取决于 DNS 传播、80/443 和证书签发。

- 有现成 Docker 时可去掉 `--bootstrap`。仅需预览可加 `--dry-run`。
- 选「公网云服务器，数据保存在本机」可先单服务器运行。选「数据由家庭节点保存」时，在管理后台配对 NAS 后才能访问业务数据。已有数据切换存储方式须参照 [迁移说明](MIGRATION.md)。
- 非交互的公网示例为 `sudo ./deploy.sh --mode cloud --domain cloud.example.com --tls-email ops@example.com --local-data --public-key /安全位置/candidate-public.pem`。已有服务需使用独立实例目录和未占用端口。
- 同一发行提交可重复执行，已有数据和密钥保留。对旧版本使用升级入口。全离线的云端或 NAS 模式需要编入对应的附加镜像。应用镜像和原生轮包归档见发行清单。

实例的域名和端口保存在 `config.env`。模型配置在服务器执行以下向导。应用镜像会自动读取实例的只读模型目录和私有密钥环境。

```sh
sudo ./scripts/configure-models.sh --instance /opt/eco-cloud
```

向导支持 DeepSeek 与自定义 OpenAI 兼容地址，输入密钥时隐藏。由管理员填写模型和费率、设置预算，随后保存并验证。运行中的实例会重启以加载配置。也可提供 `--file /path/models.json` 和可选的私有 `--env-file /path/model-keys.env` 做离线导入。见 [模型配置说明](AI_GATEWAY.md)。

| 模式 | 受管组件 | 运行入口 |
| --- | --- | --- |
| local | 本机 ECO、DeskBox、管理台、SQLite | compose.local.yml 或原生开发进程 |
| standalone | 同机独立业务库，使用同一版本 Web/API | compose.standalone.yml |
| cloud | 统一网关及 Caddy，支持云端本机或已配对节点 | compose.cloud.yml |
| nas | 仅出站 Home Node、内网 PostgreSQL、附件 | compose.nas.yml |

## 运行原生本地版

在本项目 Git 工作树根目录运行以下命令。安装器从选定 Git 对象冻结源码。实例目录放在仓库以外。省略 --version 时安装 HEAD。也可用已有标签选择其他版本。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
export ECO_INSTANCE="$HOME/.local/share/eco-cloud-lab"
./scripts/install.sh --mode local --engine native --version 1.0.0-rc.2 --dry-run
./scripts/install.sh --mode local --engine native --version 1.0.0-rc.2
./scripts/start.sh
./scripts/healthcheck.sh
```

默认服务在本机 8780 端口。通过 /eco、/deskbox 或 /admin 进入。首个管理员名为 operator，可在安装时设置 --username。密码只在新实例的 secrets/bootstrap 文件中生成，请用本机私有文件查看器打开。实例运行所用 Python 路径固定在 instance.json。若需切换端口，可先复制 .env.example 并修改 ECO_PORT，安装时使用 --env-file。安装完成后编辑实例 config.env 再重启。原生运行时的 C# 解析器需按 DESKBOX_MIGRATION.md 构建并设置路径。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
$env:ECO_INSTANCE = "$env:LOCALAPPDATA\ECO-Cloud-Lab"
.\scripts\install.ps1 --engine native --mode local
.\scripts\start.ps1
```

Windows 停止、备份等入口用 `.\.venv\Scripts\python.exe scripts/ops.py stop` 等同名子命令。PowerShell 与 Windows 原生路径仍需实机验证。

## 容器运行

安装同一套运维依赖，执行 `scripts/install.sh --mode standalone` 和 `scripts/start.sh`。Dockerfile 编译固定 .NET Reader，最终镜像只带 ASP.NET 无关的标准运行时与 Python 服务。已构建前端位于 apps/dist。重建前端在 apps 下运行 npm ci、npm run build。服务容器启用只读根文件系统、资源限制并移除 Linux capabilities。rootless Docker 的映射 UID 使用 0，以便访问当前用户的私有挂载目录。普通 rootful Docker 按安装者 UID 运行应用。

`scripts/stop.sh` 仅停止已登记的 Compose 项目。脚本不调用 down -v 或 prune。端口、目录、版本不符时会报错。成功操作的 JSON 回执写在终端与实例 logs 目录，失败写 stderr。安装环境未满足时应保留诊断信息，修正后用原参数重试。

### 存储开销较高的 Docker 环境

Linux x86_64 可以用已安装的 .NET SDK 8.0.428 在宿主编译 Reader，再由同一个 Dockerfile 打包应用和独立运行时。镜像命名使用待部署的同一 Git 提交。若已解包发行的 Python 离线轮包，可通过 ECO_WHEELHOUSE 提供目录，构建保持证书校验及哈希约束。

```sh
IMAGE="eco-cloud:$(cat VERSION)-$(git rev-parse --short=12 HEAD)"
ECO_WHEELHOUSE=/path/to/offline/wheels ./scripts/build-image.sh "$IMAGE"
```

## 从发行包安装

对发行目录使用独立传递的 Ed25519 公钥。签名检查及 SHA-256 列表覆盖源码、部署材料及所选离线资源。源码归档保留原始 commit。安装脚本位于发行包内 source/ECO-Cloud/scripts。

```sh
scripts/verify.sh --release "$PACKAGE" --public-key "$TRUSTED_PUB"
scripts/install.sh --release "$PACKAGE" --public-key "$TRUSTED_PUB" \
  --channel candidate --version 1.0.0-rc.2 --instance "$NEW_INSTANCE" --engine native
```

候选源码包若由负责人提供为未签名版本，使用 verify 查看校验结果，在独立源码 Git 工作树执行开发安装；升级器仅接收可信签名。离线 Python 安装在目标系统同 ABI/架构的环境中用 `python -m pip install --no-index --find-links "$PACKAGE/offline/wheels" -r requirements.lock`。容器断网恢复要求发行清单含源主机归档的应用和对应模式的依赖镜像。候选包若未列出镜像，该包只具备源码重建或已有轮包支持的原生恢复能力。镜像生成与传输见 MIGRATION.md。

## 前后台及验证

前端与网关同源。Docker 健康探针与原生脚本验证健康 URI 及受管进程。NAS 的本机检查验证 PostgreSQL 和节点进程，随后在云端 /api/v1/status 验证配对在线。/api/v1/health 用于存活检查。生产验收还需确认隔离恢复、账户权限、硬件和已授权供应商。备份记录有独立的 /api/v1/backup 展示。数据、固件与 OTA 边界分别见 BACKUP.md、ESP32_FIRMWARE_GUIDE.md。

### 无域名时通过服务器 IP 私密访问
新装选择 3。服务器仅监听环回 8780。在自己的电脑运行 `ssh -N -L 18780:127.0.0.1:8780 账号@服务器IP`，先核实服务器 SSH 指纹，随后打开 `http://127.0.0.1:18780/admin`。隧道关闭即断开。不要将 8780 暴露到公网。域名模式用 Caddy 自动签发及续期证书，浏览器按同源自动使用 WSS。

### 服务移除与重建
`sudo ./scripts/uninstall.sh --instance /opt/eco-cloud --dry-run` 预览，改为 `--confirm` 才会停止服务并移除本实例 Compose 容器与网络。保留卷、配置、镜像、历史版本、业务数据和备份。重新执行同版本安装命令即可重建。服务默认使用 unless-stopped，宿主 Docker 需开机启动，手工停止的服务须手工恢复。
