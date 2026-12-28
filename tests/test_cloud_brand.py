"""Keep user-facing names and the checked-in web build aligned with VERSION."""
import json
import unittest

from backend.common import ROOT, VERSION
from backend.main import app


class CloudBrandTests(unittest.TestCase):
    def test_installation_docs(self):
        for path in ("README.md", "DEPLOYMENT.md", "CLOUD_DEPLOYMENT.md", "FNNAS_DEPLOYMENT.md"):
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).read_text().startswith("# Aveia Cloud"))
        self.assertIn(f"`{VERSION}`", (ROOT / "README.md").read_text())
        self.assertIn("<title>Aveia Cloud", (ROOT / "deploy/RC2-setup.html").read_text())

    def test_api_metadata(self):
        contract = json.loads((ROOT / "packages/contracts/openapi-v1.json").read_bytes())
        self.assertEqual(contract["info"], {"title": "Aveia Cloud", "version": VERSION})
        self.assertEqual(app.openapi()["info"], contract["info"])
        self.assertIn("/api/v1/health", contract["paths"])

    def test_application_version(self):
        deployment = json.loads((ROOT / "manifests/deployment.json").read_bytes())
        self.assertEqual(deployment["release"], VERSION)
        for folder in ("apps", "packages/sdk-typescript"):
            for name in ("package.json", "package-lock.json"):
                path = ROOT / folder / name
                with self.subTest(path=path):
                    package = json.loads(path.read_bytes())
                    self.assertEqual(package["version"], VERSION)
                    if "packages" in package:
                        self.assertEqual(package["packages"][""]["version"], VERSION)

    def test_built_web_and_pwa(self):
        web = ROOT / "apps"
        for root in (web, web / "dist"):
            self.assertIn("<title>Aveia Cloud</title>", (root / "index.html").read_text())
        manifest = (web / "public/assets/manifest.webmanifest").read_bytes()
        self.assertEqual(manifest, (web / "dist/assets/manifest.webmanifest").read_bytes())
        pwa = json.loads(manifest)
        self.assertEqual(pwa["short_name"], "Aveia Cloud")
        self.assertEqual(pwa["name"], "Aveia Cloud 工作空间")
        self.assertEqual(pwa["start_url"], "/eco")
        assets = web / "dist/assets"
        entry, = assets.glob("index-*.js")
        admin, = assets.glob("Admin-*.js")
        self.assertIn(VERSION, entry.read_text())
        self.assertIn("Aveia Cloud 运维管理", entry.read_text())
        self.assertIn("运行中的 Aveia Cloud", admin.read_text())
