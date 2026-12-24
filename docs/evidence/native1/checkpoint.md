# 接续记录
上轮 localhost 的 Swift HTTPS 读写、WSS 流和 Python 回读通过。127.0.0.1 一组在 Mono 探针 60 秒超时，Swift 未运行。本轮修正前记为 FAIL。曾出现客户端 PATCH 缺少 title、测试环境缺少随机源导致重复幂等键、Linux FoundationNetworking 升级请求返回 404、进程退出时 curl multi 释放异常。禁止通过关闭证书检查或自动重发已提交的模型请求来恢复。
重新构建后，DNS / IP 各注入一次握手后 ready 前的 1001 关闭。两个 Swift 进程均恢复、退出码 0，同一轮外部模型夹具只执行一次。IP 组 Tk 退出 1，综合测试仍为 FAIL。见 swift-reconnect-initial.log。

修复后见 tkafter.log 与 voice.log。Tk 按键测试曾复现 2/5 次 WSS 握手超时，改用单事件循环处理 TLS 与 WebSocket 后独立测试 5/5 通过。域名和直接 IP 两组 Python、Tk、Mono、Swift 退出均为 0。Swift 在模拟语音服务发 8 帧、收 3840 字节，并从服务器读回 ECO 记忆。该检查未运行 AVFoundation、SwiftUI 或 Windows 系统 API。

新增 GUI 工具开关后的首次测试暴露局部变量未赋值，修正后重新执行 task-tool.log 的登录、文本、拒绝一次、确认一次、列表读取和退出。guard.log 覆盖后台提议不会直接保存及镜像标识核验。provider.log 中的 external 均为环回 SSE 合成服务。proxy.log 使用独立宿主 Caddy 2.6.2，仅测试证书，未替换 Compose 锁定的镜像。
