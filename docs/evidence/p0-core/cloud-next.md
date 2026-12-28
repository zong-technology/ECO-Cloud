# Cloud 第二批隔离证据 · 2026-12-27

本地分支 `agent/codex/cloud-integrate-20261227-0323` 从 cd00d9e 继续。授权提交 c46df59，完整受测源码 26f0bde。测试树另含独立保全的工作流 YAML。未改生产、上游、历史账本或已签名制品。

| 版本及条件 | 通过 | 失败 | 跳过 | 耗时 |
|---|---:|---:|---:|---:|
| cd00d9e 全套，原环境 | 134 | 0 | 5 | 215.477 s |
| c46df59 原 5 项单测，独立 PostgreSQL 和 Reader | 5 | 0 | 0 | 4.227 s |
| 26f0bde 全套，独立 PostgreSQL 和 Reader | 151 | 0 | 0 | 179.680 s |

逐一对照原 139 个测试标识，134 项继续通过，原 5 个跳过全部执行通过，新增 12 项通过。上表第二行已包含在最终全套中。各轮配置不同，时间不作性能对比。

## 本机实测与复现

Linux x86_64，Python 3.12.3，SQLite 3.45.1。仓库外临时 HOME 和 TMPDIR，测试进程清空继承环境，合成用户与资料。Python 审计限制为环回和本地套接字，不等于操作系统网络隔离。真实模型、探测和封存账本不参与。保持原有 skip 条件。

```text
# cd00d9e
python -m unittest discover -s tests -v
Ran 139 tests in 215.477s
OK (skipped=5)

# c46df59
python -m unittest -v tests.test_node_store.PostgreSQLNodeTests tests.test_deskbox.DeskBoxIntegration.test_dotnet_fhx_plc_diff_and_recorded_provenance
Ran 5 tests in 4.227s
OK

# 26f0bde, bash scripts/ci-cloud.sh
python -m coverage run -m unittest discover -s tests -v
Ran 151 tests in 179.680s
OK
python -m coverage report --fail-under=82
Name                                 Stmts   Miss Branch BrPart  Cover
backend/deskbox/bridge.py              131      7     22      5    92%
backend/eco/service.py                 235     28    118     15    86%
backend/intelligence/gateway.py         258     25     90     16    88%
TOTAL                                 5406    735   1560    288    84%
python -m pip check
No broken requirements found.
python -m ruff check --no-cache
All checks passed!
```

- 首批隔离虚拟环境用于全套。另用与锁定哈希一致的 26 个运行时和 2 个 QA wheel，在新环境以 `--no-index --require-hashes --only-binary=:all:` 安装两份锁，逐项核对版本相同。Ruff E4/E7/E9/F 覆盖 81 个文件。覆盖率仅含 backend 和 home_node 父进程，含分支。保留 Starlette TestClient 弃用警告。
- 先在 .NET 8.0.428 SDK 上用本地空源编译 local-agent/DeskBox.Reader.csproj 的 Release 目标。4 条上游 CS0649 警告，0 错误。非特权测试进程通过 DESKBOX_READER 指定 DLL，dotnet 在 PATH 中。Reader 解析合成 FHX 和 SCL，验证差异、来源和跨项目拒绝。
- 从仓库根运行 `bash scripts/ci-cloud.sh`。PGBIN 指向独立解包的 PostgreSQL 16.2 工具目录。脚本创建私有临时集群，只开 Unix 套接字，关闭 TCP，结束停库。验证并发幂等、迁移分页、文件续传、修订与账户隔离。回环 HTTPS/WSS 和独立节点测试通过。
- actionlint 1.7.12、bash -n、Dependabot SchemaStore 校验通过。工作流独立提交，仅本地保全。远端运行及更新 PR 未验。哈希锁变更必须复核。离线 QA 脚本要求零跳过，覆盖率门槛为首批的 82%。

## 授权与合成条件

在 cd00d9e 加入最初四项测试后 11.294 秒，6 个失败断言含子测试，1 个错误。观察到异常时间导致解析错误、跨页使用旧授权、字符串和数字被接受成同意、备用模型复用旧上下文。修复后复验，撤权断言进一步收紧至整页与总数均不返回。最终测试包括以下场景。

- 两个真实临时账户加模拟混杂节点回复。其他账户、错误空间、缺失项目关联和不合法有效期不计入排名、分页、详情或导出。本人管理与模型共享范围分开，见 [网关说明](../../../AI_GATEWAY.md)。
- 通过真实 API 在分页及候选回读期间撤权。项目授权复查、模型共享范围变更、敏感标志、摘要、标签、过期、停用、身份和当次同意均有回归。模型只使用 MockTransport、回环夹具或离线帧，语音历史复用用模拟回复验证。
- 显式导入 AST 拓扑检查涵盖 55 个模块，不包含动态导入。合成偏移时间验证 UTC 日报分页，保留原毫秒和微秒精度、提醒时区及单调超时。源码打包过滤临时缓存、数据库边车、覆盖率碎片、归档与轮包。保留前端产物、历史日志、离线依赖专用入口。

## 边界

项目搜索复查及候选回读会增加 RPC，跨服务没有原子快照，导出已发送部分无法撤回。异常旧行可能不可见，未改写历史数据。未引入旧向量索引。Windows、飞牛、公网、正式部署和跨版本回退 BLOCKED。原 DeskBox 现场交互 FAIL 未复验。未制作新签名、安装包、镜像或截图。远端 Actions 和 Dependabot 未运行。

交接目录内的脱敏方法日志 SHA-256 如下。

```text
bcf494395ffc69fbdfa6f43e6592f9134173e9007259e51f536b6483363219b0  cloud-next-baseline.log
b0cc51365b77a3e20296dafd68e5f69b8a9f7da95726347a8a06cf33fdd7277a  cloud-next-final.log
```
