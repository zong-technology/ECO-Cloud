# 本地实测记录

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

- 本地 Cloud 主回归 50 项用例，46 项通过，4 项 PostgreSQL 用例在独立容器中单独执行并全部通过。包含 WebSocket 取消、模型超时/失败/预算、合成媒体、项目授权和版本冲突。使用 .NET 8 实际编译和运行 FHX/PLC 解析。主机 C++ 测试验证音频缓冲、序号及未知引脚保护。
- 早期回归发现配对响应模型缺字段、迁移记录部分编辑遗漏原属性及关闭 WS 时的取消竞争。本轮补齐字段、在事务中合并修订并让连接清理完整结束。
- ESP32 网络模拟器在真实 TCP 回环完成两轮语音，上传 16 帧并收到 7680 字节音频，完成 320×240 单图、打断和重新连接。实际主控、音频、相机与 OTA 未测试。
- 单次隔离演练的空闲 RSS 为网关 64.49 MiB、家庭节点 24.96 MiB，采样峰值为 68.92 / 35.82 MiB，对应短测试窗口 CPU 57.8% / 21.3%（单核口径）。20 次 HTTPS 状态请求中位 2.90 ms，WSS 节点记忆读取中位 6.06 ms，事件往返中位 0.55 ms。合成流首段 22.00 ms，停止录音到首音频 63.41 ms，小图上传回执 27.16 ms，重启至同步 359.14 ms，SQLite 计数中位 0.004 ms。
- 两个备份均通过格式、库完整性和附件校验。网关逻辑快照 114688 字节，家庭节点逻辑快照 492746 字节。切换新地址后项目和记忆可读，原附件逐字节一致。恢复仅使用隔离合成资料。
- 生产外部 API 首 Token、真实语音首音频、真实 NAS 和广域网性能、Windows PowerShell 实机均未测试。
