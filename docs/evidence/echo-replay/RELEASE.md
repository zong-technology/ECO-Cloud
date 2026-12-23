# RC2-echo.1 离线候选包

源码 d1203d3c6b20ec4ea2b52495229d0c0b724ce82d，镜像 eco-cloud:1.0.0-rc.2-d1203d3c6b20。沿用应用版本和安装器文件名，以提交号及签名清单区分构建。不要覆盖旧版同名文件。最终检查点只增加验收及恢复材料。

- 修复只影响固定联调答案。12 项离线回归通过。第 9 次普通正文及用量可按脱敏结构重建，第 10 次只能重建 20 帧，缺尾时拒绝成功并保留预算。人工补尾后完整流程模拟通过。两项旧实测仍为 FAIL。新增真实 API 请求 0，11/11 已耗尽。
- 新包包含镜像、依赖轮包、三个工程的锁定源码、客户端和部署资料。离线复用经签名核验的 Native.1 基础运行环境（1f5889e），Dockerfile、依赖锁及本地工程读入器无变更。核对 21 层后移除旧 /app，按 Dockerfile 从 Git 归档置入新 /app，经 docker image import 生成单层镜像。没有联网重新编译 Python 和 .NET。没有带入工作区数据库、真实配置或签名私钥。
- Docker 29.9.2，本地 linux/amd64，禁网、只读根、临时数据目录，用户 1000。镜像中全部 77 个应用文件与 Git 对应内容一致，健康检查 HTTP 200，镜像内回显判据通过。安装器 dry-run、归档解出后的签名及 1389 文件清单、OCI 清单、配置、层和提交校验通过。详见 docker.log。
- 本次未做新机部署、跨机迁移或真实供应商复验。Windows、iPhone、ESP32-S3、ESP8266、飞牛 NAS 和公网实机验收仍 BLOCKED。仅为候选，不作生产放行。

## 独立核验与恢复

使用新的空目录解压外层 ZIP。独立核对签名公钥的 SHA256，应为 c54f4d111c2609bd296e8b20ce8bf1c5ee026ed5ec48629538c2c0e0d28b9970。以下操作不部署服务。完整包和检查点均可执行第一组。

```sh
sha256sum candidate-public.pem
openssl pkeyutl -verify -pubin -inkey candidate-public.pem -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
sha256sum -c SHA256SUMS
git clone -b feat/native1-model-trial ECO-Cloud.bundle recovered
git -C recovered fsck --full
git -C recovered rev-parse HEAD
cat recovered/docs/NEXT.md
```

仅完整包执行第二组。先验签再解包。核验 OCI 内部摘要使用 Python 3。离线镜像另有校验单和签名，位于 ZIP 根目录。服务器安装说明随归档提供，本轮仅预检。

```sh
name=ECO-Cloud-Release-v1.0.0-rc.2
sh install-archive.sh "$name.tar.gz" candidate-public.pem --dry-run
tar -xzf "$name.tar.gz"
openssl pkeyutl -verify -pubin -inkey candidate-public.pem -rawin -in images.sha256 -sigfile images.sha256.sig
(cd "$name" && sha256sum -c ../images.sha256)
python3 verify_oci.py "$name"
```
