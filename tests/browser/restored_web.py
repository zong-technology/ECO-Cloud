"""仅访问本机独立迁移演练容器。口令不写入截图、命令行或日志。"""
import argparse
import json
from pathlib import Path
import shutil

from playwright.sync_api import expect, sync_playwright
from web_smoke import nav, layout


def verify(instance, port):
    instance = instance.resolve()
    config = (instance / "config.env").read_text().splitlines()
    if ("ECO_BIND=127.0.0.1" not in config or f"ECO_PORT={port}" not in config or
            not json.loads((instance / "instance.json").read_text()).get("imported")):
        raise ValueError("仅允许本次恢复的环回实例")
    address = f"http://127.0.0.1:{port}"
    password = (instance / "secrets/bootstrap").read_text().strip()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        try:
            for width, height in [(1920, 1080), (430, 932)]:
                for product, label in (("eco", "生活任务"), ("deskbox", "项目工作区"), ("admin", "模型与用量")):
                    ctx = browser.new_context(viewport={"width": width, "height": height},
                                              has_touch=width == 430, locale="zh-CN")
                    page = ctx.new_page()
                    errors = []
                    page.on("pageerror", lambda e: errors.append(type(e).__name__))
                    page.goto(address + "/" + product)
                    page.get_by_label("用户名", exact=True).fill("operator")
                    page.get_by_label("密码", exact=True).fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page.locator("main#content")).to_be_visible()
                    nav(page, label)
                    if product == "eco":
                        expect(page.get_by_text("isolated-boot-check", exact=True)).to_be_visible()
                    elif product == "deskbox":
                        expect(page.get_by_role("button", name="编辑项目 synthetic-cloud-qa", exact=True)).to_be_visible()
                    else:
                        expect(page.get_by_role("button", name="添加模型", exact=True)).to_be_visible()
                    layout(page)
                    assert not errors
                    print("PASS restored Web", product, width, height, flush=True)
                    if page.get_by_role("button", name="展开导航").is_visible():
                        page.get_by_role("button", name="展开导航").click()
                    page.get_by_role("button", name="退出登录").click()
                    expect(page.get_by_role("button", name="登录", exact=True)).to_be_visible()
                    ctx.close()
        finally:
            browser.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--instance", type=Path, required=True)
    p.add_argument("--port", type=int, required=True)
    options = p.parse_args()
    verify(options.instance, options.port)
