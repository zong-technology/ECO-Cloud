"""启动隔离的真实 API，验证浏览器写入、媒体协议和两个 CSS 视口。"""
from __future__ import annotations

import argparse
import contextlib
from concurrent.futures import ThreadPoolExecutor
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import zlib
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]


def synthetic_png():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 32, 24, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\x00" + b"\x17\x90\x80" * 32) * 24)) + chunk(b"IEND", b""))


@contextlib.contextmanager
def isolated_server(directory: Path, password: str):
    exe = Path(os.getenv("ECO_BACKEND_PYTHON", str(ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))))
    if not exe.is_file():
        exe = Path(sys.executable)
    env = {k:v for k,v in os.environ.items() if k not in {"DATABASE_URL","HOME_NODE_URL","ECO_QUEUE_KEY_FILE","ECO_MODEL_CONFIG","ECO_MODEL_CONFIG_FILE"}}
    secret_file = directory / "test-password"
    secret_file.write_text(password)
    secret_file.chmod(0o600)
    key = directory / "web-key"
    key.write_bytes(__import__("base64").urlsafe_b64encode(secrets.token_bytes(32)))
    env.update(ECO_WEB_MODELS=str(directory),ECO_WEB_MODELS_KEY=str(key))
    env.update(ECO_DATA_DIR=str(directory / "data"), ECO_STORAGE_MODE="local", ECO_QUEUE_ENABLED="false",
               ECO_BOOTSTRAP_PASSWORD_FILE=str(secret_file))
    subprocess.run([str(exe), "-m", "backend.cli", "init-admin", "--username", "browser-operator"],
                   cwd=ROOT, env=env, check=True, stdout=subprocess.DEVNULL)
    secret_file.unlink()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    address = f"http://127.0.0.1:{port}"
    with (directory / "service.log").open("w") as log:
        process = subprocess.Popen([str(exe), "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
                                    "--port", str(port), "--no-access-log"], cwd=ROOT, env=env,
                                   stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(200):
                if process.poll() is not None:
                    raise RuntimeError("隔离 API 启动失败")
                try:
                    with urllib.request.urlopen(address + "/api/v1/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(.1)
            else:
                raise TimeoutError("隔离 API 未就绪")
            yield address
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def login(page: Page, address: str, password: str, product="eco"):
    page.goto(address + "/" + product)
    page.get_by_label("用户名", exact=True).fill("browser-operator")
    page.get_by_label("密码", exact=True).fill(password)
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page.locator("main#content")).to_be_visible()


def nav(page: Page, label: str):
    drawer = page.get_by_role("button", name="展开导航")
    if drawer.is_visible():
        drawer.click()
    page.get_by_role("navigation", name="主导航").get_by_role("link", name=label, exact=True).click()


def layout(page: Page):
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"), page.url


def browser_tests(address, password, evidence):
    results = []
    with sync_playwright() as playwright:
        executable = os.getenv("CHROMIUM_PATH") or shutil.which("chromium") or shutil.which("google-chrome")
        browser = playwright.chromium.launch(executable_path=executable,
                    args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        context = browser.new_context(viewport={"width":1920,"height":1080}, permissions=["microphone"],
                                      color_scheme="light", accept_downloads=True, locale="zh-CN")
        p = context.new_page()
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.set_default_timeout(9000)

        def passed(name):
            results.append(name)
            print(f"PASS {name}", flush=True)

        def shot(name,page=p):
            if evidence:
                page.screenshot(path=str(evidence / (name + ".png")), animations="disabled")

        try:
            p.goto(address+"/eco")
            version = (ROOT / "VERSION").read_text().strip()
            expect(p).to_have_title("首页 · ECO 生活助手 · Aveia Cloud")
            expect(p.locator(".brand")).to_have_text("Aveia Cloud")
            expect(p.locator(".login-foot span").last).to_have_text("v" + version)
            shot("login-desktop")
            login(p,address,password)
            expect(p.get_by_role("button",name="开始对话")).to_be_visible()
            layout(p)
            shot("eco-desktop")
            passed("桌面登录、首页和 1920×1080 布局")
            nav(p,"生活任务")
            p.get_by_role("button",name="新建任务").click()
            p.get_by_label("任务标题").fill("合成本地浏览器任务")
            p.get_by_role("button",name="保存事项").click()
            expect(p.get_by_text("合成本地浏览器任务",exact=True)).to_be_visible()
            p.get_by_role("button",name="完成任务",exact=True).click()
            p.get_by_role("button",name="已完成",exact=True).click()
            expect(p.get_by_role("button",name="重开任务")).to_be_visible()
            passed("任务创建与完成后按状态过滤")
            nav(p,"长期记忆")
            p.get_by_role("button",name="新增记忆").click()
            p.get_by_label("记忆内容", exact=True).fill("合成山茶资料")
            p.get_by_role("button",name="确认保存").click()
            expect(p.get_by_text("合成山茶资料",exact=True)).to_be_visible()
            p.get_by_role("button",name="编辑此条记忆").click()
            p.get_by_role("dialog").locator("textarea[name=content]").fill("合成山茶资料修订")
            p.get_by_role("button",name="确认保存").click()
            expect(p.get_by_text("合成山茶资料修订",exact=True)).to_be_visible()
            with p.expect_download() as downloaded:
                p.get_by_role("button",name="导出全部记忆").click()
            blob = Path(downloaded.value.path()).read_text()
            assert "合成山茶资料修订" in blob or "合成山茶资料修订" in str([json.loads(line) for line in blob.splitlines()])
            p.get_by_role("button",name="删除此条记忆").click()
            p.get_by_role("button",name="确认永久删除").click()
            expect(p.get_by_text("尚无记忆",exact=False)).to_be_visible()
            passed("长期记忆新增、修订、NDJSON 导出、确认删除")
            nav(p,"AI 对话")
            p.get_by_label("消息",exact=True).fill("合成协议验收")
            p.get_by_role("button",name="发送",exact=True).click()
            expect(p.locator(".turn small")).to_contain_text("已完成")
            expect(p.locator(".answer p")).not_to_be_empty()
            passed("聊天 WebSocket 实际返回本地测试流")
            nav(p,"语音对话")
            expect(p.get_by_role("button",name="开始录音")).to_be_enabled()
            p.get_by_role("button",name="开始录音").click()
            expect(p.get_by_role("button",name="停止录音")).to_be_visible()
            p.wait_for_timeout(340)
            p.get_by_role("button",name="停止录音").click()
            expect(p.get_by_role("heading",name="测试回执")).to_be_visible()
            expect(p.get_by_role("button",name="开始录音")).to_be_enabled()
            passed("Chromium 合成音轨、分帧上传、测试 ASR/TTS 回执")
            nav(p,"视觉识别")
            p.locator('input[type=file]').first.set_input_files({"name":"synthetic.png","mimeType":"image/png","buffer":synthetic_png()})
            expect(p.get_by_alt_text("待识别的本地图片")).to_be_visible()
            p.get_by_role("button",name="提交识别").click()
            expect(p.get_by_role("heading",name="本地测试回执")).to_be_visible()
            p.get_by_role("button",name="确认保留此图到 ECO 存储").click()
            expect(p.get_by_text("已保存到 ECO 存储",exact=False)).to_be_visible()
            passed("图片本机预览、压缩、视觉测试回执及单独确认保存")
            nav(p,"实体设备")
            p.get_by_role("button",name="配对设备",exact=True).click()
            p.get_by_label("设备名称").fill("合成终端")
            p.get_by_role("button",name="生成一次性凭据").click()
            expect(p.get_by_label("配对令牌")).not_to_have_value("")
            p.get_by_role("button",name="已保存，关闭").click()
            p.get_by_role("button",name="吊销",exact=True).click()
            p.get_by_role("button",name="确认吊销").click()
            expect(p.get_by_text("已吊销",exact=True)).to_be_visible()
            passed("设备凭据发放与吊销")
            p.get_by_role("button",name="ECO 生活助手",exact=True).click()
            p.get_by_role("button",name="DeskBox 工程工作台",exact=True).click()
            expect(p.get_by_role("heading",name="工程驾驶舱",exact=True)).to_be_visible()
            layout(p)
            shot("deskbox-desktop")
            passed("切换 DeskBox 时继续使用内存会话")
            nav(p,"项目工作区")
            p.get_by_role("button", name="新建项目", exact=True).click()
            p.get_by_label("项目名称", exact=True).fill("合成工程工作区")
            p.get_by_label("项目说明", exact=True).fill("浏览器验收工程")
            p.get_by_role("button", name="保存项目", exact=True).click()
            expect(p.get_by_role("button", name="编辑项目 合成工程工作区", exact=True)).to_be_visible()
            passed("DeskBox 创建并读回真实项目")
            import runpy
            sdk = runpy.run_path(str(ROOT / "scripts/client-check.py"))
            # Playwright owns this thread's event loop. The sync SDK starts its own Runner.
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(sdk["check"], address, "browser-operator", password).result()
            with sdk["Client"](address) as client:
                client.login("browser-operator",password)
                projects=client.engineering_projects()["items"]
                assert projects[0]["data"]["name"]=="合成工程工作区"
                assert client.engineering_tool(projects[0]["id"],"project_summary",confirmed=True)["project_id"]==projects[0]["id"]
                client.logout()
            passed("独立 SDK 会话读取 Web 创建的项目、流式对话和授权工程汇总")
            p.get_by_role("button",name="DeskBox 工程工作台",exact=True).click()
            p.get_by_role("button",name="Aveia Cloud 运维管理",exact=True).click()
            expect(p.locator("main h1")).to_be_visible()
            nav(p,"版本与迁移")
            expect(p).to_have_title("版本与迁移 · Aveia Cloud 运维管理")
            expect(p.get_by_text("运行中的 Aveia Cloud",exact=True)).to_be_visible()
            expect(p.get_by_text(version,exact=True)).to_be_visible()
            shot("admin-version")
            passed("Aveia Cloud 页签、品牌与前后端版本")
            nav(p,"服务器指标")
            expect(p.locator("main h1")).to_be_visible()
            layout(p)
            passed("Admin 切换、指标页面和桌面布局")
            nav(p,"模型与用量")
            p.get_by_role("button",name="添加模型",exact=True).click()
            p.get_by_label("模型编号",exact=True).fill("lab-ui")
            p.get_by_label("API Key",exact=True).fill(secrets.token_urlsafe(24))
            p.locator('input[name="input"]').fill("1")
            p.locator('input[name="output"]').fill("1")
            p.get_by_role("button",name="保存服务器配置",exact=True).click()
            expect(p.get_by_text("lab-ui 已保存，未调用供应商。")).to_be_visible()
            expect(p.get_by_role("button",name="测试连接",exact=True)).to_be_visible()
            p.get_by_role("button",name="编辑",exact=True).click()
            expect(p.get_by_label("API Key",exact=True)).to_have_value("")
            layout(p)
            shot("admin-models")
            passed("管理台新增模型、零预算与密钥不回显")
            nav(p,"服务审计")
            expect(p.get_by_text("device.revoked",exact=False).first).to_be_visible()
            passed("管理员审计显示设备吊销的真实记录")
            p.get_by_label("颜色模式",exact=True).first.select_option("dark")
            assert p.locator("html").get_attribute("data-theme")=="dark"
            p.get_by_role("button",name="退出登录").click()
            expect(p.get_by_role("button",name="登录",exact=True)).to_be_visible()
            passed("深色偏好、注销和清除内存会话")
            mobile=browser.new_context(viewport={"width":430,"height":932},device_scale_factor=1,
                                        is_mobile=True,has_touch=True,color_scheme="dark",locale="zh-CN")
            m=mobile.new_page()
            m.on("pageerror",lambda e:errors.append(str(e)))
            m.set_default_timeout(9000)
            login(m,address,password)
            layout(m);shot("eco-mobile",m)
            nav(m,"生活任务")
            m.get_by_role("button",name="已完成",exact=True).click()
            expect(m.get_by_text("合成本地浏览器任务",exact=True)).to_be_visible()
            layout(m)
            m.reload()
            expect(m.get_by_role("button",name="登录",exact=True)).to_be_visible()
            passed("430×932 触摸导航、真实跨会话任务和刷新重新登录")
            assert not errors, errors
            passed("浏览器流程无未处理页面异常")
            mobile.close()
        except Exception:
            shot("failed")
            print("Page errors:", errors, flush=True)
            print(p.locator("dialog").count(), flush=True)
            raise
        finally:
            context.close()
            browser.close()
    return results


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--evidence",type=Path,help="可选截图与验收结果目录")
    args=parser.parse_args()
    if args.evidence:
        args.evidence.mkdir(parents=True,exist_ok=True)
    if not (ROOT/"apps/dist/index.html").exists():
        raise SystemExit("请先在 apps/ 运行 npm ci 与 npm run build")
    scratch=ROOT/"test-results"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="browser-", dir=scratch) as tmp:
        password=secrets.token_urlsafe(22)
        with isolated_server(Path(tmp),password) as url:
            results=browser_tests(url,password,args.evidence)
    if args.evidence:
        (args.evidence/"web-results.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n")
    print(f"{len(results)} browser checks passed")
