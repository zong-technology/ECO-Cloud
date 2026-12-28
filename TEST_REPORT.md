# Aveia Cloud 本地实测记录

2026-12-28 交接头 `3ca0306`，Linux 191/191，含分支 84.78%。[当前测试范围与证据等级](docs/PROJECT_STATE.md) · [验收表](docs/ACCEPTANCE.md)

## 历史版本实测记录

上游 ECO 使用锁定环境在 Linux 通过 42 项测试。Cloud 验收命令如下。

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m tests.test_node_postgres_runner
.venv/bin/python -m tests.drill --output drill.json
npm --prefix apps run build
python3 tests/browser/web_smoke.py
```

`tests.drill` 在独立目录启动实际 HTTPS 网关及 WSS Home Node，写入合成记忆和文件，停机、暂存、去重、重连同步，备份两端并在新路径启动，原 378000 字节附件完整读回。节点、网关以及模型 fixture 的结果见发布验收记录。Linux 回环结果仅代表该次样本环境。

## 已测与边界

- 本地 Cloud 主回归 51 项用例，47 项通过，4 项 PostgreSQL 用例在独立容器中单独执行并全部通过。包含 WebSocket 取消、模型超时/失败/预算、合成媒体、项目授权和版本冲突。使用 .NET 8 实际编译和运行 FHX/PLC 解析。主机 C++ 测试验证音频缓冲、序号及未知引脚保护。
- 早期回归发现配对响应模型缺字段、迁移记录部分编辑遗漏原属性及关闭 WS 时的取消竞争。本轮补齐字段、在事务中合并修订并让连接清理完整结束。
- ESP32 网络模拟器在真实 TCP 回环完成两轮语音，上传 16 帧并收到 7680 字节音频，完成 320×240 单图、打断和重新连接。实际主控、音频、相机与 OTA 未测试。
- 单次隔离演练的空闲 RSS 为网关 64.49 MiB、家庭节点 24.96 MiB，采样峰值为 68.92 / 35.82 MiB，对应短测试窗口 CPU 57.8% / 21.3%（单核口径）。20 次 HTTPS 状态请求中位 2.90 ms，WSS 节点记忆读取中位 6.06 ms，事件往返中位 0.55 ms。合成流首段 22.00 ms，停止录音到首音频 63.41 ms，小图上传回执 27.16 ms，重启至同步 359.14 ms，SQLite 计数中位 0.004 ms。
- 两个备份均通过格式、库完整性和附件校验。网关逻辑快照 114688 字节，家庭节点逻辑快照 492746 字节。切换新地址后项目和记忆可读，原附件逐字节一致。恢复仅使用隔离合成资料。
- 生产外部 API 首 Token、真实语音首音频、真实 NAS 和广域网性能、Windows PowerShell 实机均未测试。

## 候选包验收补充

- Chromium 通过 14 项交互检查，覆盖 1920×1080 桌面、430×932 触摸布局、ECO 记忆/任务/语音/视觉、DeskBox 创建并读回项目、管理台与登录状态。TypeScript SDK 的两项协议测试通过。
- 修复 SQLite 空 WAL 误报后，独立快照回归通过。第二次完整演练同样验证源和恢复数据一致，网关/节点的峰值 RSS 为 70.52 / 35.49 MiB。单独的 PostgreSQL 原生工具演练将 1848 字节合成逻辑备份导入新数据库并核对数据。
- 原生运维脚本通过安装、启动、迁移和旧实例回读。使用隔离签名包从 RC1 升级至合成 RC2 后回滚至 RC1，两次均通过健康检查。演练独立目录保留升级前和回滚前备份。
- 四份 Compose 通过 config 检查，Caddy 配置通过容器内校验。默认构建路径遇到 vfs 磁盘容量限制，经宿主发布 .NET Reader 与本地锁定轮包完成应用镜像构建。使用该镜像经过 Compose 安装、网关健康检查和 DeskBox 页面读取，已归档应用镜像。
- ESP32-S3 PlatformIO 目标实际交叉编译通过。程序段 883453 字节，静态 RAM 74316 字节，实物外设与 OTA 待验收。
- pip-audit 和 npm audit 本次扫描分别返回无已知漏洞和前端生产依赖零告警。

## RC2 本轮补充

- 仅针对受影响的网关、权限、设备、Home Node、AI 和部署执行 `.venv/bin/python -m unittest -v tests.test_release_guard tests.test_ops_backup tests.test_server_setup tests.test_model_admin tests.test_gateway tests.test_light_device tests.test_intelligence tests.test_node_link`。31 项通过，30.751 秒，无跳过。未重新统计 RC1 的独立 PostgreSQL 结果。
- `python3 tests/browser/web_smoke.py` 共 16 个场景通过。覆盖服务器模型新增、密钥不回显、独立 Python SDK 会话与 Web 共用项目、只读工程摘要和深浅主题。TypeScript SDK 3 项测试通过，三个 Web 入口编译通过。
- `.venv/bin/python -m tests.upgrade_drill` 在独立目录验证五组操作，包含新服务启动失败、正常升级、加密恢复、业务迁移与显式回滚。初版演练脚本使用了错误的 HTTPX headers 参数，修复后全流程通过。
- 初次在 VFS 运行中用第二个容器验证模型配置曾耗尽磁盘。改为从 stdin 向现有容器传入待检清单和非空密钥变量名，验证后仅重建无状态服务。重新演练成功。初版后台读回配置类型错误已修复并回归。
- ESP8266 诊断固件在 PlatformIO espressif8266 4.2.1、esp12e 下交叉编译成功。Flash 436099 字节，静态 RAM 30752 字节。协议模拟与真实固件编译分开验收，硬件均未刷写。
- 服务器实际验收还需执行 `python3 tests/release_smoke.py 归档路径 公钥路径`，该命令创建临时独立 Compose 实例并回收自身的服务，不能替代全新 OS 引导及重启验收。详见 docs/ACCEPTANCE_RC2.md。

### Ubuntu 新机首轮定位

QEMU 软件虚拟机，Ubuntu 24.04.5 x86_64 官方镜像，2 vCPU、2048 MiB、40 GiB 虚拟盘，无预装 Docker。上轮安装在 Docker 29.10.2 / Compose 5.8.1 导入阶段被拒绝。构建端经典存储驱动报告配置摘要，Ubuntu containerd 报告 OCI manifest 摘要。复核原始镜像归档，实测返回的 d11ef9d25a77… 与对应 OCI 清单一致。修复版在打包时校验 OCI 清单和配置摘要的关联并一同签名。安装器仅接受该镜像已签名的两种标识。补测两个合法 ID 和无关摘要拒绝，部署及签名测试共 7 项通过。新机最终复测记录随发行包外附。

### RC2 探针修订

中断点 `22c9516` 保存了尚未采用的 25 秒 Python 探针实验。此前签名应用 `777a0e3` 在 Ubuntu 虚拟机整机重启后，业务 API、管理员与合成任务读回正常，但 Docker 四次连续超过 5 秒。该构建运维验收失败，单独留档。

修订构建保留 5 秒探针上限，使用现有 Debian 镜像的 Bash 内建回环 TCP 请求，等待完整 HTTP 200 状态行，读取限制 3 秒，冷启动宽限 90 秒，连续 3 次失败仍判 unhealthy。请求使用固定地址，不接受用户参数。受管安装与升级还必须核对应用版本、JSON status 和本项目 API 容器的 Docker 健康状态。健康状态失败不再被正常运行的进程掩盖。更换基础镜像时须保留 Bash 的 /dev/tcp 能力。

`tests.test_probe` 两项通过，包含 7 组响应样本和 4 组双重健康条件，四种 Compose 配置解析通过。最终归档、原虚拟机同容器耗时对照、重启和迁移结果见随包独立验收记录。
