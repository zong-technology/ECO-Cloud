# ECO Cloud 1.0.0-rc.2 · 健康探针修订验收

**候选版本，采购与正式部署门槛尚未通过。** 原中断点的签名包只用于复核。新包与旧包的应用版本号、文件名一致，务必按目录、签名、提交和 SHA-256 区分。旧包中的验收表反映当时的构建状态，以本次补充记录为准。

| 对象 | 版本和结论 |
| --- | --- |
| 旧包 | `777a0e3` · SHA-256 以 `a8484df6` 开头。FAIL，重启后 Docker 探针超时 |
| 中断提交 | `22c9516` · 包含未采用的 25 秒探针实验，未发布 |
| 修订签名包 | `f17daf69eba964c250c0b068aa37fdbffd11bde8` · 标签 `v1.0.0-rc.2-health.1`，1264 个清单文件 |
| 新压缩包 SHA-256 | `0c4cbe6d502783431a2dfa2c82b615c9d7d7d49f0d3d101e9af479f4845e0df0` |
| 候选公钥文件 SHA-256 | `c54f4d111c2609bd296e8b20ce8bf1c5ee026ed5ec48629538c2c0e0d28b9970` |
| 应用镜像配置摘要 | `sha256:3e6a99926085095ae46786797d7eba5d1c37e589f7b1e01faaf96ecf5a6d10ed`。沿用已经通过的 RC2 镜像，使用新构建标签，签名确认 OCI 和配置摘要 |
| 业务变更 | 本次中断恢复未修改业务数据库、应用 API、模型协议、设备接线或 Windows 工业接口。Git 当前分支另含归档后新增的验收程序和本文 |

## 复现和修复

复用原 Ubuntu 24.04.5 LTS x86_64 虚拟机，QEMU TCG 软件模拟，2 vCPU、2048 MiB、40 GiB 虚拟盘，无 swap，Docker 29.10.2。恢复工作时旧进程已退出，以原磁盘创建写时复制层，继续使用原账号、原项目、记忆和附件。未重新安装系统，也未重复原有 Docker 29 摘要专项测试。外部机器、生产 NAS 和付费接口均未接触。

原构建四次连续报告 `Health check exceeded timeout (5s)`。同容器同接口顺序执行三轮，避免把 docker CLI 启动开销混入命令体。另用独立 HTTP 客户端观测同一时段的服务可用性。

| 探针 | 第 1 轮 | 第 2 轮 | 第 3 轮 |
| --- | ---: | ---: | ---: |
| 原 `python -c` 加载 urllib 并请求 | 9.464 s | 9.276 s | 8.276 s |
| `python -IS` 通过 socket 请求 | 2.148 s | 3.279 s | 2.374 s |
| Bash 内建 TCP 请求及状态行校验 | 0.292 s | 0.140 s | 0.135 s |

旧 Docker 仍判 unhealthy 时，15 次独立 HTTP 检查全部返回 200，中位 99.06 ms，含首次请求最大 1038.37 ms。三个探针在不受 Docker 超时截断时均成功。旧命令自身已超过 5 秒，CPU 受限时启动解释器和加载模块的开销是主要问题。没有证据显示主因是内存耗尽、磁盘写满或应用在就绪后失去响应。未分拆解释器和各模块的单独耗时。

保留 5 秒执行超时、3 次失败阈值和 25 秒正常间隔。仅使用固定的回环地址和常量 HTTP 请求，Bash 内建读取最多等待 3 秒。启动宽限由 10 秒调为 90 秒。宽限期间不产生虚假成功，Docker 必须收到真实的 HTTP 200。受管就绪检查另核对应用 JSON 状态、版本和 Compose 项目中的健康容器。更换基础镜像要保留 Bash 的 /dev/tcp 支持。

## 受影响路径

| 状态 | 场景 | 实测 |
| --- | --- | --- |
| PASS | 反例及就绪门槛 | 两项测试，覆盖 7 组响应和 4 组 API 与容器状态，拒绝 503、伪造 2000、截断、空响应、读取超时、版本不符及健康状态不一致 |
| PASS | 部署材料 | 四份 Compose 解析，实际创建后检查容器命令与实测命令一致。签名清单、压缩包外层签名和摘要校验通过 |
| PASS | 原机离线升级 | 自动建立升级前备份，保留旧数据根。升级命令用时 4 分 41.079 秒，使用同机已缓存并经摘要核对的镜像。升级后原账号登录和任务编号读回成功 |
| PASS | 升级后真实 Docker 调度 | 最近三次成功分别为 2.136、1.115、0.957 秒，包含运行时调度。5 次 HTTP 回执全部为 200 |
| PASS | 原机整机重启 | 引导 ID 已变化，Docker 自动启动，原管理员和原任务 ID 仍可读。就绪后连续三次分别为 2.280、1.117、1.148 秒，失败计数 0，5 次 HTTP 回执 200，无 OOM、无异常重启 |
| 观察 | 冷启动阶段 | Docker 保留的日志中有 8 次连接拒绝，最大连续计入 1 次失败，服务端口就绪后恢复。部分失败轮次包含调度的总墙钟时间超过 5 秒，返回的是连接拒绝，未再出现原 Python 命令超时。重启指令至第一条记录到的健康成功约 5 分 57 秒，包含虚拟机关闭、开机和系统服务初始化 |
| 继承 | 全新 Ubuntu 首装 | 上一构建已在未预装 Docker 的原机完成单命令安装，16 分 53 秒。本次按要求在同一实例升级并重启，未重跑修订包的全新系统首装 |

## 实测资源

每约 3 秒读取一次虚拟机 /proc 和根文件系统。CPU 为双核合计忙时占比，上限 100%。内存按 MemTotal 减 MemAvailable 计算。下表为采样最大值，未包含采样器启动前的引导过程，不代表生产容量或硬件最低要求。

| 阶段 | 样本数 | CPU 均值 / 最大 | 整机已用内存最大 | 最低可用 | 根盘已用最大 | iowait 最大 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 旧构建重启后至对照结束 | 66 | 75.02% / 100% | 446.2 MiB | 1520.4 MiB | 3,140,485,120 B | 4.0% |
| 签名升级 | 118 | 57.60% / 99.8% | 451.7 MiB | 1515.0 MiB | 3,143,802,880 B | 1.8% |
| 修订后重启 | 92 | 65.60% / 100% | 417.2 MiB | 1549.4 MiB | 3,161,071,616 B | 1.9% |

三个阶段内存 PSI full avg10 的采样最大值均为 0。重启后服务进程 RSS 为 73,068,544 B。Docker 单次采样占用 85.12 MiB / 512 MiB、CPU 5.60%。容器和整机的内存统计口径不同。

## 迁移及多端结果

| 状态 | 场景 | 结果 |
| --- | --- | --- |
| FAIL → PASS | 独立 Debian 13 目标，Docker 29.9.2 rootless VFS | 第一次在可用约 540 MiB 时创建可写层报 ENOSPC。转移构建缓存和实验文件后，可用 821,239,808 B 时原导入实例成功启动，启动后可用 239,726,592 B。所有转移文件均已还原。这个差值只代表本次 VFS 写放大，不能作为其他存储驱动或整机安装最低值 |
| PASS | Ubuntu 至 Debian 跨系统恢复 | 在隔离 SSH 链路传出校验通过的 251,570 B 数据快照，9 份配置和密钥文件另行加密恢复。源端可再次读取，目标端沿用原账号、任务 ID、项目 ID、记忆及文件 ID。32,768 B 附件两端 SHA-256 相同，均为 `f63a6af72c2c0369f3bd0f702d4f6107ecd4ae429afbd4d7081b0f2cdeed0da7` |
| PASS | Web 客户端 | 从迁移目标重新认证，Chromium 的 1920×1080 和 430×932 两种视口分别验证 ECO 生活任务、DeskBox 项目和 Admin 模型配置入口，6 个场景通过 |
| PASS | SDK 和实际协议 | 发行包内的 Python 和 TypeScript SDK 独立登录目标，读回项目、任务和资料，工程事件列表可查询，WebSocket local-test 流返回完整回执 |
| PASS 仅模拟 | ESP32-S3 | 在恢复实例配对，2 轮语音、16 帧上传、7,680 B 返回、320×240 图像及重连。合成首音频 84.789 ms、图片往返 50.691 ms、重连 17.592 ms |
| PASS 仅模拟 | ESP8266 | 仅协商 telemetry，断线重发、重复确认、音视频越权拒绝通过。两台临时模拟设备的令牌均已吊销 |
| PASS 隔离节点 | 本地 HTTPS/WSS 与独立 Home Node 进程 | 断线时读取记忆返回 503。恢复到另一目录后重连，同一所有者和记忆编号、同幂等键只保留一条记录，204,800 B 工程附件 SHA-256 核对成功。数据库为 SQLite，使用测试证书 |
| BLOCKED | 真实模型转接 | 已授权目标中的启用外部文字模型数为 0。需要服务端供应商密钥、能力匹配、费用许可和预算。未发起收费调用。音视频、工具和真实账单需各自核对 |
| BLOCKED | 原生终端、实体板、飞牛及异地 | 缺少 Windows 原生客户端、iPhone、原接线与实物 ESP32-S3 / ESP8266、飞牛测试节点和独立异地介质。Windows 工程软件及上游原生集成仍需实施与验证。未操作工业设备，未烧录固件 |
| BLOCKED | 正式切换 | 两套系统在同一实验宿主。跨云供应商、实际公网 DNS、HTTPS/WSS 证书签发和续期、正式升级及流量切换均未执行 |

**磁盘风险**　受管脚本现有空间检查仍不能推断 Docker VFS 复制层所需容量。迁移前执行 `docker info --format '{{.Driver}} {{.DockerRootDir}}'`，在 Docker 守护进程所在主机核对 Docker 根目录、实例、备份位置和临时目录的 `df -h` 及 `df -i`。预留镜像展开、暂存包、容器可写层、原数据、恢复副本和升级前完整备份所需空间。不同卷分别核算。迁移失败先保留快照并核实导入记录，处理容量后使用目标实例 `ecoctl start` 重试。禁止直接删除 Docker 内部文件和原有数据。

## 使用修订包

把 `ECO-Cloud-Release-v1.0.0-rc.2.tar.gz` 和 `ECO-Cloud-RC2-Install.zip` 放到管理员目录。另从可信渠道取得公钥和已签名的 `RC2-SHA256SUMS` 及 `.sig`，先核对上文的公钥文件指纹。以下假设在掌握文件权限的可信机器上使用 OpenSSL 3 和 unzip。分开发布可以单独更新说明、保留归档原签名。

```sh
sha256sum candidate-public.pem
openssl pkeyutl -verify -pubin -inkey candidate-public.pem -rawin -in RC2-SHA256SUMS -sigfile RC2-SHA256SUMS.sig
sha256sum --ignore-missing -c RC2-SHA256SUMS
unzip -n ECO-Cloud-RC2-Install.zip
sha256sum -c ECO-Cloud-Release-v1.0.0-rc.2.tar.gz.sha256
sh install-archive.sh ECO-Cloud-Release-v1.0.0-rc.2.tar.gz candidate-public.pem --dry-run
```

确认校验输出包括安装附件包和发行包且没有失败项。新机可先打开 RC2-setup.html 获取命令。终端方式如下。

```sh
sudo sh install-archive.sh ECO-Cloud-Release-v1.0.0-rc.2.tar.gz candidate-public.pem --bootstrap
```

已安装旧 RC2 时使用升级入口。相同版本重复安装会复用原实例，不能代替升级。先单独备份密钥，确认空间和停写窗口，核验上面的签名及摘要后，在独立空目录解包。下列命令是供获授权环境使用的复现步骤。

```sh
mkdir rc2-health1
tar --no-same-owner -xzf ECO-Cloud-Release-v1.0.0-rc.2.tar.gz -C rc2-health1
R="$PWD/rc2-health1/ECO-Cloud-Release-v1.0.0-rc.2"
sudo python3 -B "$R/scripts/ops.py" upgrade --release "$R" --public-key "$PWD/candidate-public.pem" --instance /opt/eco-cloud --channel candidate
sudo /opt/eco-cloud/ecoctl healthcheck
```

核对升级返回的 commit 为 `f17daf69eba964c250c0b068aa37fdbffd11bde8`。在新旧两个目录分别保存公钥、安装器和各自的清单。实验升级时本地镜像已缓存并加了修订标签，额外指定了 `--offline`。公网代理和 NAS 数据库镜像需另行提供。新建公网实例见 RC2_QUICKSTART.md。没有通过本次授权的生产系统请勿执行。

解压 RC2-checks.zip，用 Python 3.12 和锁定的 httpx 0.28.1、websockets 16.0 运行以下命令。只在私密终端输入密码，不把供应商密钥交给客户端。

```sh
python scripts/acceptance-check.py https://你的域名 测试用户名
python scripts/client-check.py https://你的域名 测试用户名
```

第一条默认只查登录、模型清单、当前节点及历史设备记录。若另有真实费用授权，可以用管理员账号加 `--paid-model 已登记的文字模型编号`，确认编号后才会请求服务器转发 ping。付费分支未实测。第二条验证 local-test 对话和当前用户有权限读取的资料。完整回归程序在 Git bundle，额外验收程序位于修订标签之后，未改动验签后的服务器内容。
