import json
import secrets
import tempfile
import unittest
from pathlib import Path
from scripts.device_identity import encode,save
from tests.native_lab import cert


class Provision(unittest.TestCase):
    def test_profiles_and_local_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            cert(folder,"localhost")
            ca=(folder/"ca.crt").read_text()
            token=secrets.token_urlsafe(30)
            def make(profile,url="https://localhost:8443",root=ca):
                return encode(profile,url,root,"clock.example.org","lab","test-only",token)
            for profile in ["s3","esp8266"]:
                data=make(profile)
                path=folder/profile
                save(path,data)
                self.assertEqual(path.stat().st_mode&0o777,0o600)
                self.assertRaises(FileExistsError,save,path,b"do not replace")
                doc=json.loads(path.read_bytes())
                self.assertEqual((doc["port"],doc["token"]),(8443,token))
                if profile=="s3":
                    self.assertEqual(doc["cmd"],"provision")
                    self.assertIn("ca_pem",doc)
                    self.assertIn("wifi_password",doc)
                else:
                    self.assertIn("ca",doc)
                    self.assertIn("wifi",doc)
                    self.assertNotIn("cmd",doc)
                self.assertRaises(ValueError,make,profile,"http://localhost")
                self.assertRaises(ValueError,make,profile,"https://user@localhost")
                self.assertRaises(ValueError,make,profile,root=ca+"\nPRIVATE KEY")
