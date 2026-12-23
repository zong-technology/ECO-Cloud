# P1-A 复核与恢复

## 核对交付件

完整包含两个安装程序、配套 Linux amd64 网关与家庭节点发行归档、固定上游源码、Git bundle 和证据。归档版本仍为 1.0.0-rc.2，以签名清单中的 160d404 和镜像 eco-cloud:1.0.0-rc.2-160d4043a2de 区分，解压到新的空目录。使用外层 COMMIT 和 NEXT.md 读取最新验收记录。无需安装即可核对。

独立核对候选公钥 SHA256 为 c54f4d111c2609bd296e8b20ce8bf1c5ee026ed5ec48629538c2c0e0d28b9970。以下命令仅校验、恢复源码和检查安装前签名，不启动部署。使用 OpenSSL 3 和 Git。

```sh
sha256sum candidate-public.pem
openssl pkeyutl -verify -pubin -inkey candidate-public.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum -c SHA256SUMS
git clone -b feat/p1a-windows ECO-Cloud.bundle recovered
git -C recovered fsck --full
git -C recovered rev-parse HEAD
cat COMMIT
sh install-archive.sh ECO-Cloud-Release-v1.0.0-rc.2.tar.gz candidate-public.pem --dry-run
```

若仅下载两个安装程序、公钥和 WINDOWS.sha256 及其签名，将上面两条清单命令中的 SHA256SUMS 换为 WINDOWS.sha256。安装、回滚和未测限制见 WINDOWS_P1A.md。若通过 PowerShell 验证安装器内容：

```powershell
Get-FileHash -Algorithm SHA256 .\ECO-P1A-win-x64-Setup.exe
Get-FileHash -Algorithm SHA256 .\DeskBox-P1A-win-x64-Setup.exe
Get-Content .\WINDOWS.sha256
```

## 接口及安全边界

Cloud 新入口统一为 /api/v1/deskbox/vault，使用用户 Bearer 和 deskbox 权限。以下字段为合成示意，不是凭据。

| 接口 | 作用 |
|---|---|
| POST /session | scope 为 backup 或 restore。通过已认证家庭节点签发短期票据，返回 ticket、url、expires_in、block。仅在显式本地模式下使用本机存储 |
| POST /transfer | 每次带 ticket 与 action。备份仅可 begin、chunk、finish，还原仅可 list、read。局域网直连接口同路径，只发送短期票据，无权签发新票 |
| PUT /jobs | job 为 32 位十六进制标识，kind、state、files、transferred、failures 汇报任务，无本机路径或正文 |
| GET /jobs | 只返回当前账号最近 100 项任务状态 |

begin 传 root（随机目录标识）、label、path（斜杠分隔的相对路径）、modified（附时区）、size 与 sha。返回已存在标志或 upload 和确认偏移。chunk 按顺序传 upload、offset、Base64 chunk 和 SHA256 sha。响应丢失后相同偏移必须匹配已确认字节。finish 按 upload 校验父版本、总长和 SHA256 后发布，重复提交返回相同版本，409 冲突不覆盖。list 从 after=0 开始，以最后一个 id 分页。read 按 version 和 offset 读取块并返回 sha。所有绝对路径与本机账户授权只保留在本地。没有远程删除或清理指令。

数据库新增幂等控制库迁移 deskbox_backup_001.sql，保存备份作业状态。节点为每个所有者建立独立 SQLite 资料库，包含 versions、drafts、blocks。原有业务表不改写。远程模式节点只执行显式操作，Vault 不进入离线业务重放队列。备份副本含工程内容，须单独控制访问和异地加密。

## 可复核构建

在独立 Linux 目录准备 Python 3.12 与 requirements.lock、Mono 6.12 和 .NET Framework 4.8 引用、NSIS 3.11、msitools、OpenSSL、7-Zip。NATIVE 指向新建绝对目录，MONO_PATH 指向 Mono 的 4.5 运行库，NET48_REF 指向 4.8-api。先校验归档再解压，RELEASE 指向解出的发行目录。在恢复后的 Cloud 仓库根目录执行。

```sh
python native/assemble.py "$RELEASE" "$NATIVE/build"
bash tests/native/deskbox-build.sh
mono "$MONO_PATH/mcs.exe" -lib:"$MONO_PATH" -langversion:5 -r:System.Web.Extensions -out:"$NATIVE/P1A.exe" native/windows/CloudClient.cs tests/native/P1A.cs
python -m tests.p1a_windows
mono "$MONO_PATH/mcs.exe" -lib:"$MONO_PATH" -langversion:5 -r:System.Web.Extensions -out:"$NATIVE/VaultProbe.exe" native/windows/CloudClient.cs native/windows/VaultEngine.cs native/windows/VaultRestore.cs tests/native/VaultProbe.cs tests/native/VaultRestoreProbe.cs
python -m tests.p1a_node
python -m unittest -v tests.test_vault
```

合成测试只在临时用户目录信任临时 CA。跨进程用例会让测试子进程在检查点以 73 退出。损坏与删除故障注入仅对测试创建的临时 SQLite 进行。正常业务进程不接受测试路径参数。

打包需要在 NATIVE/asset 放置 python.org 的 Python 3.12.10 amd64 core、exe、lib、tcltk 四份 MSI，在 NATIVE/wheels 放置 native/packaging/windows.sha256 锁定的 CPython 3.12 Windows amd64 wheels。运行 python native/packaging/package.py 及 python native/packaging/verify.py。该流程交叉装配两个正式项目并解包比对，不代替 Windows CI。首次检查曾试图用 Python 3 编译 Tcl 附带的旧 Tix 示例，发现该示例缩进不兼容。最终对所有载荷逐字节比对，仅对第一方 Python 运行语法检查，旧示例不参与启动。
