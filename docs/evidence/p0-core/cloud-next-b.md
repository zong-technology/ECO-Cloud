# Cloud 第二批验证记录

cd00d9e → 86269af。Linux x86_64、CPython 3.12.3、SQLite 3.45.1。隔离 HOME、TMPDIR、合成账号，Python 网络审计限环回。26 个运行依赖和 2 个 QA 版本与锁一致。未重装运行依赖。

## 本地实测

```text
# 基线 cd00d9e
python -m unittest discover -s tests -v
Ran 139 tests in 196.314s

OK (skipped=5)

# 86269af
python -m coverage run -m unittest discover -s tests -v
Ran 147 tests in 234.297s

OK (skipped=5)
python -m coverage report
TOTAL                                 5369    781   1534    281    82%
python -m pip check
No broken requirements found.
python -m ruff check --no-cache
All checks passed!
```

原 139 项状态不变，新增 8 项通过。覆盖率包括 backend 和 home_node 在测试父进程中的语句与分支。新增方法如下。

```text
base: 139
after: 147 unchanged: 139
test_direct_versions_match_runtime_lock (test_dependency_locks.DependencyTests.test_direct_versions_match_runtime_lock)
test_exact_bounds_and_optional_reasoning_counts (test_trial_offline.UsageTypes.test_exact_bounds_and_optional_reasoning_counts)
test_invalid_base_url_never_saved_or_echoed (test_model_admin.AdminTests.test_invalid_base_url_never_saved_or_echoed)
test_legacy_bad_endpoint_does_not_break_catalog_or_release_key (test_model_admin.AdminTests.test_legacy_bad_endpoint_does_not_break_catalog_or_release_key)
test_metering_requires_exact_integers_and_never_partially_writes (test_trial_offline.UsageTypes.test_metering_requires_exact_integers_and_never_partially_writes)
test_mixed_dns_and_site_local_never_connect (test_model_admin.AdminTests.test_mixed_dns_and_site_local_never_connect)
test_pinned_request_redacts_provider_errors_and_timeout (test_model_admin.AdminTests.test_pinned_request_redacts_provider_errors_and_timeout)
test_trial_hostname_root_dot_stays_reserved (test_model_admin.AdminTests.test_trial_hostname_root_dot_stays_reserved)
```

用量类型测试在 E721 修复前后各 2 项通过。启用 E721 后原先的 2 个检查错误归零。本地 YAML 检查 2 项通过，涵盖权限、版本、命令、更新周期和目录。CI 和 Dependabot 文件仅本地保全，实际托管运行与更新 PR 待验证。

## 模拟与限制

在 cd00d9e 增加 4 个网关用例，12.515 秒得到 5 个失败断言。含控制字符的地址、保留域尾点形式误存，单独和混合的 IPv6 站点本地地址抵达模拟发送层，HTTPX INFO 日志含模拟上游状态说明中的随机标记。修复后同四项 10.757 秒通过。另验旧加密目录可读，取密钥前拒绝异常端点。保留原 Host 和 SNI，401 与超时分别映射 502、504。未向真实供应商发请求。

管理台公网限制在连接前执行。受信服务器文件目录仍有独立传输策略。未新增模型发现或难度调度。PostgreSQL 四项和 .NET Reader 一项跳过，Windows、飞牛、公网 BLOCKED。原 DeskBox 交互 FAIL 保留，无新安装包、镜像、界面或上线结论。
