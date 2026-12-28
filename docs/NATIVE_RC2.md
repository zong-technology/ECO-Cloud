# Aveia Cloud RC2-native.1 安装、配置和现场验收

**候选构建，采购门槛未通过。** 本轮基于 RC2-health.1 的 f17daf69eba9。服务器应用版本仍为 1.0.0-rc.2，协议 1.0，控制库、业务库格式仍为 1。客户端与安装工具按 native.1 区分。两版 tar.gz 同名，请分别存放，按签名清单、源码提交和压缩包摘要核对。本文件优先于旧版快照中的安装说明。

## 一　保存和验签

最少下载新目录的 tar.gz、Native1-Install.zip、candidate-public.pem、SHA256SUMS、SHA256SUMS.sig。需要原生客户端请再取 Native1-Clients.zip。现场检查用 Native1-FieldKit.zip。打包机的 Git、工作目录和编译缓存均无需复制。厂商模型、私钥、数据库、设备令牌不随附。

公钥文件 SHA-256 应为 `c54f4d111c2609bd296e8b20ce8bf1c5ee026ed5ec48629538c2c0e0d28b9970`。从独立可信记录核对这个指纹。服务器用仅管理员可写的新目录，安装器由清单验签后再执行。以下命令使用 Ubuntu 24.04 自带 OpenSSL 3，需有 python3、tar、sha256sum 及解压工具。

```sh
set -eu
echo 'c54f4d111c2609bd296e8b20ce8bf1c5ee026ed5ec48629538c2c0e0d28b9970  candidate-public.pem' | sha256sum -c -
openssl pkeyutl -verify -pubin -inkey candidate-public.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum -c --ignore-missing SHA256SUMS
python3 -m zipfile -e Native1-Install.zip .
```

仅核对已下载文件时用上面的 --ignore-missing。完整归档请下载全部清单条目再执行 `sha256sum -c SHA256SUMS`。安装 ZIP 自带外层签名、校验单、安装器、容量工具及可在电脑打开的 RC2-setup.html，不会覆盖独立公钥。双击向导选择 IP 隧道、域名单机、云端加节点或 NAS，填非敏感设置，复制命令到服务器。向导不联网，不录入密钥。

## 二　新机命令和配置

在获授权的 Ubuntu x86_64 测试机运行。只选一行。首次部署使用在线引导，已有依赖可省略 --bootstrap。先加 --dry-run 查看预检与外层验签。内层清单、镜像摘要、管理员初始化、健康探针在实际安装时运行。

```sh
sudo sh preflight-install.sh ECO-Cloud-Release-v1.0.0-rc.2.tar.gz candidate-public.pem standalone --bootstrap
sudo sh preflight-install.sh ECO-Cloud-Release-v1.0.0-rc.2.tar.gz candidate-public.pem cloud --local-data --bootstrap
sudo sh preflight-install.sh ECO-Cloud-Release-v1.0.0-rc.2.tar.gz candidate-public.pem cloud --bootstrap
```

第一行只绑定本机 8780，适合 IP 试用。第二行使用域名和服务器本地存储。第三行需要已授权的出站家庭节点。按提示输入域名、邮箱及管理员名。默认 operator。新域名 A 记录指向新服务器，放行 Caddy 所需 80/443，勿修改现有 NAS 解析。打开 https://你的域名/admin、/eco、/deskbox。未完成域名设置时，运行 `ssh -N -L 18780:127.0.0.1:8780 用户@服务器IP`，浏览器本机打开 http://127.0.0.1:18780/admin。此端口仅限隧道，原生客户端要求可信 HTTPS。

在服务器私密终端用 `sudo cat /opt/eco-cloud/secrets/bootstrap` 读取初始凭据，用 `sudo /opt/eco-cloud/ecoctl healthcheck` 检查。相同版本重复执行复用实例。旧版本迁移、升级须另做普通和加密凭据备份，请阅读 MIGRATION、BACKUP、RESTORE、ROLLBACK。不能用安装命令覆盖原实例。验签后解压 tar.gz，在原主机先运行以下预览，核对路径与备份空间，再由授权管理员决定是否去掉 --dry-run。

```sh
R=ECO-Cloud-Release-v1.0.0-rc.2
sudo python3 -B "$R/scripts/ops.py" upgrade --release "$R" --public-key "$PWD/candidate-public.pem" --instance /opt/eco-cloud --channel candidate --dry-run
```

容量预检同卷合并字节和 inode。Docker 未装时按保守 VFS 预算预留，Docker 存在时读取本机实际驱动与数据根。介质配额、实际增长与外部镜像大小还应单独核对。退出 2 时请扩容或改换目标卷，脚本不会清理镜像。离线应用镜像、Python wheels 随包，首次引导系统包、Caddy、PostgreSQL 镜像需联网或另行备齐。镜像来自已验签 health.1。仅构建输入相同才能复用，重写发布标签，不改内容寻址层、配置和 OCI 清单。

### 直接 IP 的 HTTPS 与 WSS

使用 standalone 和独立宿主 Caddy。将 `deploy/proxy/Caddyfile.protected` 交给获授权的专用 Caddy 实例。请勿替换已有服务配置。证书必须含实际地址的 IP Address SAN，域名证书的 DNS SAN 无法代替。下列为占位参数，仅允许访问受保护网络。设置 ECO_TLS_BIND 前先完成网络访问限制，默认值为 127.0.0.1。

```sh
export ECO_TLS_HOST=192.0.2.10 ECO_TLS_BIND=192.0.2.10 ECO_TLS_PORT=8443 ECO_PORT=8780
export ECO_TLS_CHAIN=/etc/eco-tls/fullchain.pem ECO_TLS_KEY=/etc/eco-tls/server.key
caddy validate --config deploy/proxy/Caddyfile.protected --adapter caddyfile
caddy run --config deploy/proxy/Caddyfile.protected --adapter caddyfile
```

受控 IP 和受信根 CA 需由管理员提供，私钥只给服务器进程读取。Windows 在受信任根证书颁发机构导入经独立核对的根证书，iPhone 在受管描述文件或证书信任设置中确认该根。外网正式域名优先公开可信链。客户端填 https://实际IP:8443 或 https://域名，勿加 /api、账号、口令、路径或查询串。WebSocket 自动改用同主机、端口的 wss。私有 CA 只在测试进程使用时可用现场工具的 --ca 参数。禁止跳过校验。

## 三　后台模型

登录管理台「模型与用量」→「添加模型」。选择 DeepSeek 或 OpenAI 兼容接口。填写新编号、供应商、API Base URL（HTTPS 443，含供应商要求的版本前缀）、模型名、API Key、超时和输入输出单价。逐项登记实际支持的流式文字、推理、待办提议、视觉、语音识别与合成。DeepSeek 文字适配器不接受音视频能力。媒体需填写单次费用上界。音频输出须使用提供方支持的原始 PCM 格式。日或月预算为零会拦截付费调用。

保存只写服务端，接口密钥加密保存，不回显。迁移需连同独立模型加密密钥按 RESTORE 恢复。更换供应商或地址用新编号，核对能力，获批后测试连接，再设默认或在终端明确选用。外发按次授权，连接中断后不自动重放已提交消息。工具只提议普通待办，确认保存另行调用任务 API。禁止自动下发生产命令。local-test 的文字和测试音仅验证协议。

## 四　客户端构建与操作

解压 Native1-Clients.zip 到独立目录。内含已组装的上游程序源码和构建资源，省去 DeskBox 的设计参考目录和旧文档，这些在服务器归档的 source 保留。完整重组可在发行包根目录执行 `python3 -B source/ECO-Cloud/native/assemble.py . ../new-clients`，输出目录必须不存在。ECO 上游 4ec114d、DeskBox Recovery 9000764。个人和工程数据在不同入口，使用相同账号做跨端验证，不自动导入本机历史资料。

### Windows ECO

1. Windows 10/11 x64 使用含 Tcl/Tk 的 Python 3.12。在 ECO 目录使用独立环境。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -c "from eco.cloud_window import main; main()"
```

2. 填 HTTPS 来源、用户名与密码。对话页先选 local-test。试用外部模型时逐次确认，待办提议需再确认一次。生活任务、长期记忆页点刷新、新增或完成，换到 iPhone 登录同一账号后刷新核对。
3. 生成安装版需 PowerShell 7、Inno Setup 6、已激活同一 Python 环境，安装 requirements-build.txt 后运行 `pwsh -File packaging/windows/build.ps1`。启动「Aveia Cloud」快捷方式或 `ECO.exe --cloud`。原本机入口单独保留。

### Windows DeskBox

在 DeskBox 目录用 Windows .NET Framework 4.8 运行 `powershell -NoProfile -File .\build.ps1 -NoPause`，打开 dist 下的 DeskBox.exe。设置中心 → 工程云端，填同一来源和账号。新增测试项目，明确选择下拉项目后再新增工程任务、事件，刷新和完成任务。文件页展示云端索引。对话单独发送，未授权的本地工程文件不会作为上下文上传。Explorer、工程软件和本地 SDK 继续留在 Windows。

### iPhone ECO 与 DeskBox

用 macOS 和 Xcode 16 或更高版本，选择自己的开发团队和独立测试 Bundle ID，目标 iOS 17+。先在模拟器构建，再由授权人员在测试手机安装。ECO 现有固定快照未发现 iOS 客户端，故为新增 SwiftUI 工程。DeskBox 在现有原生 App 的连接设置里增加云工作区。

```sh
xcodebuild -project ECO/mobile/ECOPhone.xcodeproj -target ECOPhone -sdk iphonesimulator CODE_SIGNING_ALLOWED=NO build
xcodebuild -project DeskBox/mobile/DeskBoxMobile/DeskBoxMobile.xcodeproj -target DeskBoxMobile -sdk iphonesimulator CODE_SIGNING_ALLOWED=NO build
```

- ECO 直接登录，刷新个人任务与记忆，完成一条 Windows 创建的任务。
- DeskBox 顶部网络图标 → 连接设置 → 工程云端 → Aveia Cloud · 项目与任务。登录后选择 Windows 已建立的项目，刷新任务，新增或完成一条，再回到 Windows 刷新确认。旧桌面中继设置独立。
- 两端在「对话」选择流式模型，核对分片和最终回执。「进入语音对话」分别选识别、文字、合成模型。明确点开始录音，授权麦克风，25 秒自动截止或手动停止，确认后才会上传。支持取消、退后台停止和清理。按 16 kHz 单声道 16 位分帧，播放采样率以服务端协商为准。录音临时文件存在于应用沙盒，异常强退时系统可能稍后才清理。
- 两端只保存地址，重新打开工作区需登录。人工刷新当前列表，未实现本机历史库双向合并、长列表全量同步或后台常驻推送。写入中断时先刷新，冲突由用户重新核对。Swift 的 WSS 仅在 ready 前短暂断线时重试一次，提交后不得盲目重发。

## 五　现场工具

解压 Native1-FieldKit.zip，在根目录用 Python 3.12 独立环境安装 `python -m pip install httpx==0.28.1 websockets==16.0`。内置脚本从 packages 加载 SDK。也可用发布目录 offline/wheels 离线安装。交互终端输入密码，不将凭据放在命令行。先做免费检查。

```sh
python scripts/terminal_check.py https://你的域名 测试账号
python scripts/terminal_check.py https://192.0.2.10:8443 测试账号 --ca root-ca.pem
python scripts/client-check.py https://你的域名 测试账号
```

返回码 0 为所选检查通过，1 为失败，2 为条件不足或参数不全。仅在取得费用和数据授权后，管理员可分别追加 `--paid-model 文字编号`、`--paid-vision 视觉编号`、`--paid-tool 工具编号` 到 terminal_check.py。分别外发 ping、程序生成的蓝色块、固定的 review 待办提议。必须再次输入同一模型编号才会调用，工具检查不会保存任务。需管理员独立核对供应商侧请求和账单。语音在手机用授权测试短语核对转写、回答和播放。

### 飞牛或替代 Linux 节点

1. 仅在获授权的新测试环境。云端选远程存储，同一用户在 ECO 设备页创建 Home Node 数据节点凭据。妥善保存单独令牌。
2. 在节点主机准备 Docker、Compose、Python 和 cryptography。使用 NAS 模式的向导命令 `sudo sh preflight-install.sh ECO-Cloud-Release-v1.0.0-rc.2.tar.gz candidate-public.pem nas --node-url wss://你的域名/ws/v1/home-node`，私密终端填节点令牌。只允许出站 WSS，数据库端口不发布。私有 CA 需在节点容器内明确信任，见 HOME_NODE.md。
3. 在云端验收命令追加 `--node` 查在线、队列和冲突。追加 `--node-reconnect` 会观察 180 秒，人工断开隔离节点，收到离线提示后恢复，核对同一节点及空队列。工具本身不切断网络。冲突时检查 /api/v1/home-node/queue 和冲突版本，先核对原始记录和最新修订号，禁止直接覆盖。
4. 用专用测试账号写一条记忆，上传合成工程附件，核对另端可读与下载 SHA-256。按 BACKUP、RESTORE 在新的隔离目录恢复，核对附件摘要、记忆编号、冲突及重复键。保留旧节点，不能让同一所有者的两台节点同时写。检查 PG 逻辑备份与异地副本，不能仅依靠在线标识。

### ESP32-S3 与 ESP8266

在 ECO 设备页点配对设备，分别选择「ESP32 / 交互终端」与「ESP8266 只读诊断」。记下列表中的编号，私下保管各自一次性显示的设备令牌。离线工具可在 POSIX 私密终端生成包含 WiFi 和令牌的配置，只允许本人 0700 目录，文件 0600，不覆盖。根 CA 仅提供公共证书，不传服务器私钥。以下示例请替换地址和可信 NTP。

```sh
mkdir -m 700 "$HOME/eco-test-private"
python scripts/device_identity.py s3 https://你的域名 root-ca.pem ntp.example.org "$HOME/eco-test-private/s3.json"
python scripts/device_identity.py esp8266 https://你的域名 root-ca.pem ntp.example.org "$HOME/eco-test-private/identity.json"
python scripts/terminal_check.py https://你的域名 测试账号 --device-id 设备编号 --profile standard
python scripts/terminal_check.py https://你的域名 测试账号 --device-id 设备编号 --profile esp8266 --request-diagnostics
```

- S3 文件为单行 provision JSON，仅用于已核对的诊断固件本机串口。新配置会改变 NVS，执行前需备份和人工授权。当前缺少实测音视频 .ino、模块型号、引脚、接线和分区证据。固件保留 PROFILE_UNVERIFIED，不驱动未知 GPIO。活动记录仅说明有新报文。
- ESP8266 的文件映射到现有 LittleFS 的 /identity.json，禁止格式化、重分区或覆盖原文件。收到 report_status 后只上传堆空间、信号与运行时间。用命令核对同一请求 ID 的确认，断线后检查重发。禁止授予音视频和工业控制权限。实机 TLS 库是否支持 IP SAN 仍需核对。
- 以上命令不连接串口、不刷写。现场操作前核实硬件并单独批准。若令牌泄露，按编号在设备页吊销并重新配对。

详细记录见同版 NATIVE_ACCEPTANCE.md，旧服务器实测见 RC2_HEALTH_ACCEPTANCE.md。
