from pathlib import Path
import subprocess
import tempfile
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
import hashlib


class ArchiveTests(unittest.TestCase):
    def test_signed_digest_is_checked_before_extraction(self):
        with tempfile.TemporaryDirectory() as where:
            root=Path(where)
            key=Ed25519PrivateKey.generate()
            pub=root/"trusted.pem"
            pub.write_bytes(key.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
            blob=root/"ECO-Cloud-Release-v1.0.0-rc.2.tar.gz"
            blob.write_bytes(b"synthetic")
            digest=root/(blob.name+".sha256")
            sig=root/(digest.name+".sig")
            digest.write_text(hashlib.sha256(blob.read_bytes()).hexdigest()+"  "+blob.name+"\n")
            sig.write_bytes(key.sign(digest.read_bytes()))
            def verify():
                return subprocess.run(["sh",Path(__file__).resolve().parents[1]/"scripts/install-archive.sh",
                                       blob,pub,"--bootstrap","--dry-run"],capture_output=True).returncode
            self.assertEqual(verify(),0)
            blob.write_bytes(b"altered")
            self.assertNotEqual(verify(),0)
            digest.write_text(hashlib.sha256(blob.read_bytes()).hexdigest()+"  "+blob.name+"\n")
            self.assertNotEqual(verify(),0)
