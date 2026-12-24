# 只读复核与现场记录

本轮从本地 qa/p1a-field-22c46f4 的 f408a9c 分支恢复，GitHub 只查分支元数据。以下哈希为核查时快照。

|项目|远端与本地状态|
|---|---|
|ECO|main 6a6585b，feat/eco-alpha cb81857，feat/eco-embodiment-v1 4ec114d 与工作副本及锁定版本一致|
|DeskBox|main bc9f0ed，codex/deskbox-v5-p0 7758d5d，codex/deskbox-v5-recovery 9000764。后者为实际装配基线。本地 Recovery 为 detached，原有未跟踪 Python 缓存未处理|
|Cloud|公开 main 75a81b5 为脱敏快照，delivery/p1a-22c46f4 a05149b 为附件工作流。原始 c2407ab 到 22c46f4 仅新增验收文档与证据，再到 f408a9c 仅新增 field/p1a，勿用公开 main 覆盖历史|

现场截图显示飞牛 x86_64、Docker 28.5.2，创建耗时 27.45 秒，两容器 running，HTTPS health ok。Windows PowerShell 初次拦截脚本，核对脚本哈希后解除下载标记，随后出现异地内网访问超时。用户最新报告两款客户端登录和 local-test 已通过，云项目与文件上传下载 SHA 一致。没有新上传的现场 JSONL、文件摘要明细或后续界面截图，不据此判断超时根因、所有网络条件或项目生命周期通过。无需重测已通过项目。

现场 FAIL 的代码依据：Recovery src/Engineering/WorkspaceStore.cs 的 Add 路径以 ws_ 加十位十六进制生成 ID，当前项由工作区状态管理。native/windows/CloudPage.cs 的 AddProject 另发只含名称的 POST，RefreshProjects 只恢复已有选择，LoadRows 清空列表后没有空态。native/assemble.py 把 CloudPage 挂入设置。backend/deskbox/entities.py 普通 POST 由节点另分配 ID。imports.py 旧版台账导入带 native_project_id，可复用，不能假设它覆盖现场双建问题。

ECO 最小可验收切片：以“查询授权项目未完成任务”为单次真实指令，复用 backend/deskbox/bridge.py 项目授权与读取、tools.py 只读工具和账户隔离。必须从 ECO 进入，按当前项目 ID 每步复核授权，不允许借用 DeskBox 本人全权限工具绕过 grant。对照已知真实任务 ID、状态、修订和来源核验，记录操作号、耗时、工具和脱敏结果。撤权后同一请求不得读到数据或缓存；断线只重试安全读，失败不报成功。当前存在授权读取和提议入口，未证实自主执行闭环。该项排在 DeskBox 统一项目之后。
