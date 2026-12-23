# P1-A 验收矩阵

起点 35b2b58。锁定 ECO 4ec114d 和 DeskBox Recovery 9000764。只在独立装配目录修改副本。旧项目与数据原样保留。

| 阶段 | 状态 | 范围 |
|---|---|---|
| 基线 | PASS | 两份 AGENTS、源码锚点和原生云端适配已核对 |
| Windows 实机、飞牛 NAS | BLOCKED | 需要隔离 Windows 账户和授权测试 NAS，不连接生产 |
| A1 正式 Windows 接入 | PASS 隔离 | [日志](evidence/p1a/windows.log)。基于已签名包装配原工程，DeskBox C#5 net48 WinExe 交叉编译。临时 CA 下实际 HTTPS 登录、两个客户端本地测试模式 WSS 发送前断开再连接、145000 字节分块双向校验、授权项目、任务与文件索引可见、撤权拒绝、记忆读写。未调用供应商 |
