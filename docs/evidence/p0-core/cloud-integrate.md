# Cloud 整合第一批验证记录

37a64fd → b3a0ae0。Linux x86_64、CPython 3.12.3、SQLite 3.45.1、临时合成用户、仓库外独立 HOME 和 TMPDIR。清空继承环境，Python 网络审计限环回。模型只用离线帧、模拟传输或本机夹具。保留 unittest 原始汇总行，测试标识和状态按方法提取。未保留请求体、路径、账号、异常原文及调试输出。

## 本机实测

```text
# 37a64fd
python -m unittest discover -s tests -v
Ran 126 tests in 163.771s
OK (skipped=5)

# b3a0ae0
python -m coverage run -m unittest discover -s tests -v
Ran 139 tests in 196.116s
OK (skipped=5)

python -m pip check
No broken requirements found.
python -m ruff check --no-cache
All checks passed!
python -m coverage report
Name                                 Stmts   Miss Branch BrPart  Cover   Missing
backend/deskbox/bridge.py              130      8     22      5    90%   28, 74, 77->66, 90-91, 127-129, 131
backend/eco/__init__.py                  0      0      0      0   100%
backend/eco/api.py                     100      6     10      2    93%   70, 131, 136, 142, 161, 174
backend/eco/import_legacy.py           122     27     46     12    77%   31, 41, 45-48, 64, 72, 75, 96, 104, 109->111, 124, 127, 139-151, 155
backend/eco/memory_rules.py             83      7     36      5    90%   58, 68, 95, 100, 105-106, 113
backend/eco/schemas.py                 131      3      6      3    96%   55, 57, 59
backend/eco/service.py                 191     19     90     12    87%   24->42, 34-35, 41, 52->exit, 103->114, 113, 126, 141->131, 146->144, 150, 173, 209-210, 223-228, 232-235
backend/home_link.py                   274     54     80     25    76%   59, 89, 92-94, 104, 106, 110, 114, 116, 129, 134, 144->149, 153, 157->exit, 159-169, 172->175, 176-177, 195-197, 204, 207, 215-217, 222-223, 229-230, 235-236, 245-248, 250, 253, 259, 265-266, 271->exit, 316, 325, 327, 331-332, 333->335
home_node/queue.py                     141     10     46      8    90%   44, 46, 61->exit, 87, 89, 99, 101, 135-137, 149
home_node/store.py                      96      7     56      6    91%   26, 28, 35, 37, 40, 45, 81
TOTAL                                 5350    786   1528    284    82%
```

基线 121 通过，修复后 134 通过，两轮均无失败或错误，原 126 个方法的通过与跳过状态逐一相同。包括 4 项 P0-D1、临时 HTTPS/WSS 与独立 Home Node 子进程的注册、断线、重连、队列和恢复。覆盖率统计 backend、home_node 的 Python 父进程语句和分支，不含子进程。Ruff 采用 pyproject.toml 设定的 E4、E9、F。

## 修复前后对照及模拟

仅向基线增加首批 11 个测试方法后运行定向检查。计数包含子测试，同一方法可能出现多个失败或错误。失败包括授权返回 200、英文误命中、敏感预览放行、陈旧引用、明文错误落盘。错误包括缺少 scopes、dead、重试列和处理函数。

```text
python -m unittest -v tests.test_eco_business.ECOIntegration.test_grant_shape_and_search_statistics tests.test_eco_business.ECOIntegration.test_memory_query_boundaries_and_list_mode tests.test_eco_business.ECOIntegration.test_normalized_preview_write_edit_and_logs tests.test_eco_business.LegacyMemoryTests tests.test_outbox_replay
Ran 11 tests in 10.485s
FAILED (failures=16, errors=6)

# 开发中修复后，按前四个目标和最后一个目标拆分运行
Ran 5 tests in 8.848s
OK
Ran 6 tests in 3.553s
OK
```

后补超时先于定期清理及旧离线草稿重放两项，在最终全套验收。队列用真实临时 SQLite，异常 RPC、旧授权、时间推进和历史记忆为构造条件。未等待真实退避周期或 24 小时。新增通过项如下。

```text
PASS test_eco_business.ECOIntegration.test_grant_shape_and_search_statistics
PASS test_eco_business.ECOIntegration.test_memory_query_boundaries_and_list_mode
PASS test_eco_business.ECOIntegration.test_normalized_preview_write_edit_and_logs
PASS test_eco_business.LegacyMemoryTests.test_context_rechecks_every_field_and_project_link
PASS test_eco_business.LegacyMemoryTests.test_patch_invalidates_stale_reference
PASS test_eco_migration.AlphaMigration.test_legacy_queued_create_rechecks_sensitivity_without_mutating_request
PASS test_outbox_replay.ReplayTests.test_contract_matches_queue_and_reference
PASS test_outbox_replay.ReplayTests.test_dead_expiry_and_owner_discard
PASS test_outbox_replay.ReplayTests.test_expiry_wins_over_late_failures
PASS test_outbox_replay.ReplayTests.test_flush_skips_exhausted_but_stops_on_business_conflict
PASS test_outbox_replay.ReplayTests.test_legacy_schema_upgrade_and_backoff_survive_reopen
PASS test_outbox_replay.ReplayTests.test_timeout_crosses_ttl_before_sweeper
PASS test_outbox_replay.ReplayTests.test_unknown_error_filtered_before_commit_and_on_legacy_read
```

## SKIP / BLOCKED

```text
SKIP test_deskbox.DeskBoxIntegration.test_dotnet_fhx_plc_diff_and_recorded_provenance
SKIP test_node_store.PostgreSQLNodeTests.test_concurrent_idempotency_and_grant_guard
SKIP test_node_store.PostgreSQLNodeTests.test_file_resume_integrity_versions_and_removal
SKIP test_node_store.PostgreSQLNodeTests.test_isolated_domains_migrations_and_deterministic_paging
SKIP test_node_store.PostgreSQLNodeTests.test_revision_receipt_isolation_history_and_persistence
```

缺 .NET 8 与已构建的 Reader，缺独立 PostgreSQL DSN。CI、Dependabot、浏览器、Windows、飞牛、真实模型、公网、跨版本实机升级回退均未验。DeskBox 现场交互仍为 FAIL。无新包、镜像或界面截图。下一步见 [NEXT](../../NEXT.md)。
