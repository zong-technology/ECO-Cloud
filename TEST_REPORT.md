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
