# ECO Cloud · P1-A Auto 现场验收候选

**Windows 与飞牛 NAS 实机验收尚未完成。请仅在隔离环境使用合成资料。**

| 下载 | 使用方式 |
|---|---|
| [中文现场工具 · 20 KB](https://github.com/zong-technology/ECO-Cloud/releases/download/p1a-auto-22c46f4/P1A-Field-22c46f4.zip) | 解压后可见 Start.cmd、NAS.py 和中文指南 |
| [完整发行包 · 199 MB · 加密外包](https://github.com/zong-technology/ECO-Cloud/releases/download/p1a-auto-22c46f4/ECO-Cloud-P1A-Auto-protected.zip) | 用 7-Zip 解开外层一次，密码由项目所有者私下保管 |
| [中文现场指南](https://github.com/zong-technology/ECO-Cloud/blob/main/field/p1a/现场指南.md) | 先做飞牛隔离部署及健康检查，再登录客户端，最后验收备份和恢复 |

解出 **ECO-Cloud-P1A-Auto-full.zip** 后保留原名和压缩状态，放到 Start.cmd 和 NAS.py 旁。不要把 GitHub 自动生成的 Source code 压缩包交给现场工具。Windows 安装器未使用 Authenticode 签名，安装前请核对 Ed25519 签名和文件摘要。

- 冻结发行检查点为 22c46f4，应用源码为 c2407ab，工具为 f408a9c。公开仓库使用独立的脱敏快照，原始提交和签名保存在加密外包内。
- 原始内层 ZIP 的 SHA-256 为 `663913077f86f8c13f1516550998463a87150af7de79ab69737dfa94dff59584`。
- 下载区的 SHA256SUMS 和 SHA256SUMS.sig 对应现场工具。PUBLIC-SHA256SUMS 和 PUBLIC-SHA256SUMS.sig 覆盖本次公开的下载文件，包括加密外包。公钥文件 candidate-public.pem 的 SHA-256 为 `c54f4d111c2609bd296e8b20ce8bf1c5ee026ed5ec48629538c2c0e0d28b9970`。

---

## 项目开发资料

**RC2-native.1 候选，未通过生产验收。** [安装与各端配置](docs/NATIVE_RC2.md) · [实测与阻塞](docs/NATIVE_ACCEPTANCE.md)。保留 health.1 部署记录。应用镜像构建输入相同，新增预检、原生端和现场工具。


新机首装请先读 [中文安装与多端接入](docs/RC2_QUICKSTART.md)，逐项状态见 [验收矩阵](docs/ACCEPTANCE_RC2.md)。

ECO 生活助手、DeskBox 工程工作台和独立 Cloud 管理台。单机使用 SQLite。Cloud + NAS 模式由家庭节点向网关发起认证 WSS，业务数据库和附件留在该节点。Python、前端、共享契约、ESP32 工程和 .NET 离线解析器可独立复建。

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

新云服务器可在解包目录运行 `sudo ./deploy.sh --bootstrap --public-key /安全位置/candidate-public.pem`。有现成 Docker 和验签依赖时省略 `--bootstrap`。 [服务器安装与模型配置](DEPLOYMENT.md)

## 阅读顺序

- [当前状态](CURRENT_STATE.md) · [功能矩阵](FEATURE_MATRIX.md) · [测试报告](TEST_REPORT.md) · [后续阶段](DEVELOPMENT_PLAN.md)
- [架构](ARCHITECTURE.md) · [API](API_REFERENCE.md) · [数据库](DATABASE_DESIGN.md) · [安全与隐私](SECURITY.md)
- [家庭节点](HOME_NODE.md) · [模型](AI_GATEWAY.md) · [设备协议](ECO_DEVICE_PROTOCOL.md) · [硬件档案](ESP32_HARDWARE_PROFILE.md) · [固件](ESP32_FIRMWARE_GUIDE.md)
- [安装](DEPLOYMENT.md) · [云主机](CLOUD_DEPLOYMENT.md) · [飞牛 NAS](FNNAS_DEPLOYMENT.md) · [备份](BACKUP.md) · [恢复](RESTORE.md) · [迁移](MIGRATION.md) · [回滚](ROLLBACK.md)
