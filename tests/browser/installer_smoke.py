"""用本地 Chromium 验证离线向导和发行版参数解析器。只执行 --dry-run。"""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
HTML = ROOT / "deploy" / "RC2-setup.html"
parser = ROOT / "scripts" / "provision.py"


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(viewport={"width": 1240, "height": 820}, offline=True)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on("request", lambda req: errors.append(req.url) if not req.url.startswith("file:") else None)
        page.set_content(HTML.read_text(encoding="utf-8"))
        cmd = page.locator("#command")

        def rejected():
            assert not cmd.input_value() and page.locator("#copy").is_disabled()

        def valid(*required):
            args = shlex.split(cmd.input_value())
            assert args[:5] == ["sudo", "sh", "install-archive.sh",
                                "ECO-Cloud-Release-v1.0.0-rc.2.tar.gz", "candidate-public.pem"]
            assert all(arg in args[5:] for arg in required)
            result = subprocess.run([sys.executable, str(parser), "deploy", *args[5:], "--dry-run"],
                                    capture_output=True, text=True)
            assert result.returncode == 0, result.stderr
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            print("PASS", page.locator("#mode").input_value(), page.viewport_size["width"])

        rejected()
        page.fill("#ip", "256.1.2.3")
        rejected()
        page.fill("#ip", "192.0.2.7")
        valid("--bootstrap", "standalone")
        assert "ubuntu@192.0.2.7" in page.locator("#access").inner_text()
        page.click("#copy")
        page.wait_for_function("document.querySelector('#notice').textContent.length>0")
        page.fill("#ssh", "-oProxyCommand=x")
        rejected()
        page.select_option("#mode", "local")
        page.fill("#host", "eco.example.com")
        page.fill("#email", "ops@example.com")
        valid("cloud", "--local-data", "ops@example.com")
        if path := os.getenv("ECO_GUIDE_SCREENSHOT"):
            page.screenshot(path=path, full_page=True)
        page.fill("#admin", "ops; whoami")
        rejected()
        page.fill("#admin", "operator")
        page.fill("#email", "a$(echo)@example.com")
        rejected()
        page.fill("#email", "ops@example.com")
        page.set_viewport_size({"width": 430, "height": 932})
        page.select_option("#mode", "remote")
        valid("cloud", "--domain", "eco.example.com")
        assert "--local-data" not in cmd.input_value()
        page.select_option("#mode", "nas")
        valid("nas", "wss://eco.example.com/ws/v1/home-node")
        assert "--bootstrap" not in cmd.input_value() and "--username" not in cmd.input_value()
        for bad in ["https://wrong.example.com", "a.invalid", "127.0.0.1", "a.example.com; id"]:
            page.fill("#host", bad)
            rejected()
        assert not errors, errors
        browser.close()
        print("PASS invalid inputs, local copy control, no external requests or JS errors")


if __name__ == "__main__":
    run()
