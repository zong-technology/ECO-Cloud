# Aveia Cloud

应用版本 `1.0.0-rc.2`（候选版，见 [VERSION](VERSION)）。仓库名为 `Aveia-Cloud`。

**尚未通过生产验收。** 旧版 RC2-native.1 的 [安装与各端配置](docs/NATIVE_RC2.md) · [实测与阻塞](docs/NATIVE_ACCEPTANCE.md)。更早的 health.1 [安装说明](docs/RC2_QUICKSTART.md)与[验收矩阵](docs/ACCEPTANCE_RC2.md)仅供核对旧包。

## 2026-12-28 · P0 交付状态

**Linux x86_64 便携源码包已产出，未签名、未部署。** Aveia Cloud（原 ECO-Cloud）从锁定头 `a969617` 到代码头 `10b4422`，交接头 `3ca0306` 单列打包 workflow。Linux 191/191 通过，综合覆盖率 84.78%（backend 与 home_node）。Docker 调度使用模拟，托管 CI 未触发，公网、NAS 和客户端实机验收 BLOCKED。[证据、待推队列与下一步](docs/PROJECT_STATE.md)

系统提供 Aveia（原 ECO）生活助手、DeskBox 工程工作台和独立的 Aveia Cloud 管理台。单机使用 SQLite。Cloud + NAS 模式由家庭节点向网关发起认证 WSS，业务数据库和附件留在该节点。Python、前端、共享契约、ESP32 工程和 .NET 离线解析器可独立复建。

## 便携源码包

从本地交付目录取用 `aveia-cloud-1.0.0-rc.2.tar.gz` 和同名 `.sha256` 文件。先从可信渠道核对归档摘要，再按[便携包安装说明](DEPLOYMENT.md#便携源码包)解包，运行 `./deploy.sh --help` 或 `./deploy.sh --mode standalone --dry-run`。含自检的新包可用 `./deploy.sh --check host --mode standalone --instance "$HOME/aveia-cloud-lab"` 核对目录和端口，详见[安装前自检](DEPLOYMENT.md#新实例安装前自检)。包内包含源码和已构建的 Web 界面。首次构建容器通常需要联网。此候选包未签名，仅供独立测试，原签名包继续使用原验签入口。

在 Git 工作树根目录执行 `python3.12 -B scripts/package_cloud.py --output artifacts` 可从当前提交重建。打包只读取 Git 中的内容，修改前端后请先重建并提交 `apps/dist`。同名文件会阻止打包，请使用空输出目录。

## 本地启动

需要 Python 3.12 和 Node.js 22.12+。离线工程分析另需 .NET 8 SDK。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements.lock
npm --prefix apps ci
npm --prefix apps run build
.venv/bin/python -m backend.cli init-admin --username operator
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8780 --no-access-log
```

浏览器打开 `http://127.0.0.1:8780/eco`，同一服务提供 `/deskbox` 与 `/admin`。空数据来自实际数据库。模型默认使用明确标记的本机协议测试。工程文件上传、分析、审批和下载使用真实服务。运行 `dotnet build local-agent/DeskBox.Reader.csproj -c Release` 安装本地分析器。

使用原签名发行包时，可在解包目录运行 `sudo ./deploy.sh --bootstrap --public-key /安全位置/candidate-public.pem`。有现成 Docker 和验签依赖时省略 `--bootstrap`。 [服务器安装与模型配置](DEPLOYMENT.md)

## 阅读顺序

- [当前状态](CURRENT_STATE.md) · [功能矩阵](FEATURE_MATRIX.md) · [测试报告](TEST_REPORT.md) · [后续阶段](DEVELOPMENT_PLAN.md)
- [架构](ARCHITECTURE.md) · [API](API_REFERENCE.md) · [数据库](DATABASE_DESIGN.md) · [安全与隐私](SECURITY.md)
- [家庭节点](HOME_NODE.md) · [模型](AI_GATEWAY.md) · [设备协议](ECO_DEVICE_PROTOCOL.md) · [硬件档案](ESP32_HARDWARE_PROFILE.md) · [固件](ESP32_FIRMWARE_GUIDE.md)
- [安装](DEPLOYMENT.md) · [云主机](CLOUD_DEPLOYMENT.md) · [飞牛 NAS](FNNAS_DEPLOYMENT.md) · [备份](BACKUP.md) · [恢复](RESTORE.md) · [迁移](MIGRATION.md) · [回滚](ROLLBACK.md)
