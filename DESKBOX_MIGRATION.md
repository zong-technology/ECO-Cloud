# DeskBox 迁移路径

基线为 V5 Recovery `900076410c65c41a239c45f76cb0d4f81a5c2d2a`，V5 P0 `7758d5d912670f4ef52c3f96bd8bd5bc57df8225` 用于对照。检查了 WinForms 窗体、AgentRuntime、McpGateway、WorkspaceStore、TagCenter、工程分析、验证与仪表入口。

| 能力 | Cloud 实施 |
| --- | --- |
| 工程核心 | 引入 FhxParser、EngineeringData、AmlTopology、SclEditing、PlcEngineering 等上游 C# 源码。标准输入接口按类型读取显式输入，返回结构化诊断。 |
| 数据迁移 | `local-agent/import_v5.py` 读取工作区导出及经校验 Tag 台账，生成迁移预览，显式确认后导入。保留项目和 Tag 编号及原修订来源。 |
| 业务台账 | 使用项目范围的任务、事件、Tag、仪表、验证结果和资料版本。上传分块与完成哈希确认。 |
| 联动 | DeskBox 发布项目授权和只读工具。ECO 可读取批准项目，写入普通待办或工程问题前再次确认。 |
| 原生能力 | 保留原仓库的 WinForms、Explorer、TIA 厂商 SDK 与完整验证工作流。Cloud 没有工业控制写入服务。 |

运行 `python local-agent/import_v5.py --help` 检查具体选项。应在只读副本预览，核对项目 ID、校验和及迁移范围。先恢复到独立测试实例。当前原生迁移覆盖项目和当前 Tag 数据，旧历史仅保留源记录；原生 Windows 实测等待相应环境。
