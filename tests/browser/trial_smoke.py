"""Only contact the temporary loopback service. The upstream is an in-memory transport."""

import os
import secrets
import shutil
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser.web_smoke import layout, login, nav


def run(address, pw):
    with sync_playwright() as pwright:
        browser = pwright.chromium.launch(
            executable_path=shutil.which("chromium"),
            args=[
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-sync",
                "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1",
            ],
        )
        page = browser.new_page(
            viewport={"width": 1440, "height": 1000},
            locale="zh-CN",
            service_workers="block",
        )
        page.route(
            "**/*",
            lambda r: (
                r.continue_() if r.request.url.startswith(address + "/") else r.abort()
            ),
        )
        errors = []
        page.on("pageerror", lambda e: errors.append(type(e).__name__))
        page.on("dialog", lambda d: d.accept())
        page.set_default_timeout(7000)
        login(page, address, pw, "admin")
        nav(page, "模型与用量")
        panel = page.locator(".trial")
        button = lambda title: panel.get_by_role("button", name=title, exact=True)
        expect(button("启用联调")).to_be_visible()
        field = panel.get_by_label("手动输入模型 ID")
        field.fill("not-authorized")
        expect(button("保存白名单与预算")).to_be_disabled()
        panel.get_by_role("checkbox").first.uncheck()
        field.fill("deepseek-v4.1-flash")
        panel.get_by_label("预算上限").fill("0.5")
        button("保存白名单与预算").click()
        expect(panel).to_contain_text("已保存上限 ¥0.500000")
        expect(panel.get_by_role("checkbox").first).to_be_checked()
        button("启用联调").click()
        expect(button("获取模型列表")).to_be_enabled()
        button("获取模型列表").click()
        expect(panel).to_contain_text("上次发现 3 个模型")
        panel.locator("summary").click()
        expect(panel.locator(".trial-ids")).to_contain_text("not-authorized")
        assert button("普通测试").count() == 2
        button("普通测试").first.click()
        expect(panel).to_contain_text("普通已计数")
        button("流式测试").last.click()
        expect(panel).to_contain_text("流式已计数")
        expect(panel).to_contain_text("3 / 10")
        expect(panel.locator(".trial-receipt")).to_have_count(3)
        layout(page)
        page.set_viewport_size({"width": 430, "height": 932})
        layout(page)
        button("撤销本轮授权").click()
        expect(panel).to_contain_text("本轮已撤销")
        button("读回台账").click()
        expect(panel).to_contain_text("3 / 10")
        assert not errors
        print(
            "PASS isolated Chromium UI 1440×1000 and 430×932: manual ID, allowlist, save, list, REST, stream, audit, revoke"
        )
        browser.close()


if __name__ == "__main__":
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    credential = secrets.token_urlsafe(24)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("ECO_") and k != "DATABASE_URL"
    }
    proc = subprocess.Popen(
        [str(Path(".venv/bin/python")), "-m", "tests.trial_lab", "--ui", str(port)],
        stdin=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        proc.stdin.write(credential + "\n")
        proc.stdin.close()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(200):
            if proc.poll() is not None:
                raise RuntimeError("local gateway startup failed")
            try:
                with opener.open(origin + "/api/v1/health", timeout=1) as reply:
                    if reply.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError
        run(origin, credential)
    finally:
        proc.terminate()
        proc.wait(timeout=8)
