import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from backend.common import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
try:
    import ops
    import provision
finally:
    sys.path.pop(0)


class ServerSetupTests(unittest.TestCase):
    def test_one_domain_can_use_remote_or_local_data(self):
        for mode in ("local", "remote"):
            cfg = provision.validate_settings("cloud", {
                "ECO_DOMAIN_LAYOUT": "single", "ECO_DOMAIN": "Cloud.Example.com",
                "TLS_EMAIL": "ops@example.com", "ECO_CLOUD_STORAGE_MODE": mode,
            })
            self.assertEqual(set(cfg[k] for k in provision.DOMAIN_KEYS), {"cloud.example.com"})
            self.assertEqual(cfg["ECO_CLOUD_STORAGE_MODE"], mode)
        with self.assertRaisesRegex(provision.OpsError, "不可重复"):
            provision.validate_settings("cloud", cfg | {"ECO_PORT": "443"})

    def test_nas_uri_must_be_wss_and_use_versioned_endpoint(self):
        url = "wss://cloud.example.com:8443/ws/v1/home-node"
        self.assertEqual(provision.nas_url(url), url)
        for invalid in (url.replace("wss:", "ws:"), url + "?token=x", url + "/other",
                        url.replace("//", "//user@"), url.replace("8443", "0")):
            with self.subTest(invalid=invalid), self.assertRaises(provision.OpsError):
                provision.nas_url(invalid)

    def test_dry_run_of_fresh_server_never_attempts_bootstrap(self):
        with tempfile.TemporaryDirectory() as location:
            instance = Path(location) / "new"
            cp = subprocess.run([str(ROOT / "scripts/deploy.sh"), "--bootstrap", "--dry-run", "--mode", "cloud",
                                 "--domain", "cloud.example.com", "--tls-email", "ops@example.com",
                                 "--instance", str(instance), "--local-data"],
                                env=dict(os.environ, ECO_PYTHON=sys.executable),
                                check=True, capture_output=True, text=True)
            self.assertIn("https://cloud.example.com/admin", cp.stdout)
            self.assertIn("云主机本机", cp.stdout)
            self.assertFalse(instance.exists())

    def test_online_install_prefers_signed_archive(self):
        with tempfile.TemporaryDirectory() as place:
            release = Path(place)
            (release / "manifests").mkdir()
            (release / "offline").mkdir()
            archive = release / "offline/images.tar.gz"
            archive.touch()
            (release / "manifests/release.json").write_text(json.dumps({"images": {"eco:app": "sha256:image"}}))

            class InstanceStub:
                root = release
                mode = "standalone"
                native = False
                state = {"image": "eco:app"}

                def compose(self, *args, **kwargs):
                    return argparse.Namespace(stdout='{"services":{"api":{"image":"eco:app"}}}')

            with patch.object(ops, "image_id", side_effect=[None, "sha256:image"]), patch.object(ops, "run") as command:
                with patch.object(ops,"check_capacity") as guard:
                    ops.prepare_image(InstanceStub(), release, offline=False)
                    guard.assert_called_once_with(release,"eco:app",importing=True,mode="standalone")
            command.assert_called_once_with(["docker", "image", "load", "-i", archive])

    def test_model_import_restores_credentials_when_profile_is_invalid(self):
        with tempfile.TemporaryDirectory() as location:
            root = Path(location)
            secret = root / "secrets"
            secret.mkdir()
            catalog = secret / "models.json"
            keys = secret / "service.env"
            catalog.write_bytes(b'{"models":[]}')
            keys.write_bytes(b"ECO_TEST_KEY=fixture-before\n")
            imported = root / "import.json"
            imported.write_text('{"models":[{"bad":true}]}')
            imported_env = root / "import.env"
            imported_env.write_text("ECO_TEST_KEY=fixture-after\n")
            imported_env.chmod(0o600)

            class NativeInstance:
                mode = "standalone"
                native = True
                state = {"python": sys.executable}
                code = ROOT

                def __init__(self, base):
                    self.root = base

                def native_env(self):
                    return dict(os.environ, ECO_AI_MODELS_FILE=str(catalog))

                def active(self):
                    return False

            args = argparse.Namespace(instance=root, dry_run=False, file=imported, env_file=imported_env)
            with patch.object(provision, "Instance", NativeInstance), self.assertRaises(subprocess.CalledProcessError):
                provision.models(args)
            self.assertEqual(catalog.read_bytes(), b'{"models":[]}')
            self.assertEqual(keys.read_bytes(), b"ECO_TEST_KEY=fixture-before\n")
            self.assertEqual(keys.stat().st_mode & 0o777, 0o600)

    def test_signed_docker29_manifest_and_classic_config_only(self):
        with tempfile.TemporaryDirectory() as location:
            root=Path(location)
            (root/"manifests").mkdir()
            cfg="sha256:"+"1"*64
            oci="sha256:"+"2"*64
            name="eco-cloud:fixture"
            metadata={"images":{name:cfg},"oci_identities":{name:{"config":cfg,"manifest":oci}}}
            (root/"manifests/release.json").write_text(json.dumps(metadata))
            class Container:
                native=False
                state={"image":name}
                def compose(self,*args,**kwargs):
                    return argparse.Namespace(stdout=json.dumps({"services":{"api":{"image":name}}}))
            for value in (cfg,oci):
                with patch.object(ops,"image_id",return_value=value), patch.object(ops,"run") as command:
                    ops.prepare_image(Container(),root,offline=True)
                    command.assert_not_called()
            with patch.object(ops,"image_id",return_value="sha256:"+"3"*64), self.assertRaises(ops.OpsError):
                ops.prepare_image(Container(),root,offline=True)
