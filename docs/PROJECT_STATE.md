# Aveia Cloud 项目状态

## 2026-12-28 · P0 本地交接

**Aveia Cloud（原 ECO-Cloud）已产出 Linux x86_64 便携源码包，未签名、未部署、未放行。** 仓库名按 `Aveia-Cloud` 记录。应用沿用 `1.0.0-rc.2`。保留 `/eco`、`ECO_*`、镜像与数据路径、API、SDK 及历史签名包标识。独立助手现称 Aveia，原归档内的客户端仍可见旧名。

| 证据等级 | 交接记录 `report2-aveia-cloud-rename.md` 的适用范围 |
| --- | --- |
| 代码与本地实测 | `a969617` 的 183 项加品牌、打包各 4 项。`3ca0306` 运行 `bash scripts/ci-cloud.sh`，Linux 191 通过、0 失败、0 跳过。backend 与 home_node 含分支覆盖率 84.78%。包内离线 36 项和浏览器 17 项另计 |
| 模拟 | 使用合成账户、音轨、本机协议响应、模拟标签与 Docker 调度。未请求真实模型，历史联调账本保持封存 |
| CI | actionlint 及本机逐段复现通过。托管 workflow 未触发，未上传 artifact |
| 原生 | Linux PostgreSQL 16.2 四项、.NET 8 Reader 一项计入 191。解包后临时 Uvicorn 回环 6 项返回 200。安装仅预览，未构建容器或实装 |
| 实机 | BLOCKED，需独立授权环境补公网、飞牛 NAS、跨版本回退、客户端续期与 Windows 项目中心验收。旧现场通信记录不覆盖新包 |

本次文档核验使用 `git diff --cached --check` 和 `python -m unittest tests.test_cloud_brand.CloudBrandTests.test_installation_docs`，后者 1/1 通过。未重跑全量产品回归。

### 交付物

`aveia-cloud-1.0.0-rc.2.tar.gz` 含源码、Web 构建产物和安装入口，不含镜像。`SOURCE_COMMIT` 为 `3ca03063d13fca5b4c6f5e1b8956a8255345aad8`，SHA-256 为 `a14010b4a3486d1c7cd8621c18f42a677ca20341a165a3698b1eca0a99fb9ff5`。包内清单覆盖 340 项。换提交重建会改变归档摘要。按[便携包说明](../DEPLOYMENT.md#便携源码包)核验，与旧签名包分开。

### 待推队列与下一步

- 隔离分支 `agent/codex/aveia-cloud-rename-20261228-0139` 无远端。普通队列从 `89279df` 经网关代码 `d071e10` 到锁定头 `a969617` → `8af3ab2`（改名）→ `10b4422`（打包）。文档补丁可接在代码头。公开 main 为独立脱敏快照，不接收私有历史。
- workflow 单列。本轮交接头 `3ca0306` 只新增 `.github/workflows/aveia-cloud-package.yml`。前轮 `320480f`（`cloud-ci.yml`）仍为独立补丁，未并入此链。审批排队期间先核对代码和文档，未推送或发起审批。
- 下一步按 [NEXT](NEXT.md) 核对 D2 项目绑定、账户隔离与重启恢复的缺失证据。保留现场交互 FAIL，待原场景复验。见[验收表](ACCEPTANCE.md)、[功能矩阵](../FEATURE_MATRIX.md)及[分阶段记录](../CURRENT_STATE.md)。
