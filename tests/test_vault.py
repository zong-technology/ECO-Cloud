"""Only synthetic bytes and fresh isolated NAS directories."""
import base64
from pathlib import Path
import tempfile
import unittest

from home_node.errors import StorageFault
from home_node.vault import Vault, digest


class VaultTest(unittest.TestCase):
    def setUp(self):
        self.tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.v=Vault(Path(self.tmp))
        self.write=self.v.issue("alice","backup")["ticket"]
        self.read=self.v.issue("alice","restore")["ticket"]
        self.data=dict(root="a"*32,label="资料",path="工艺/test.txt",modified="2026-01-01T00:00:00Z")

    def call(self,action,**fields):
        return self.v.dispatch("alice","transfer",dict(action=action,ticket=self.write,**fields))

    def begin(self,content):
        return self.call("begin",**self.data,sha=digest(content),size=len(content))["upload"]

    def chunk(self,upload,part):
        return self.call("chunk",upload=upload,offset=0,chunk=base64.b64encode(part).decode(),sha=digest(part))

    def test_stale_writer_cannot_overwrite_or_forge(self):
        a,b=self.begin(b"aaa"),self.begin(b"bbb")
        self.chunk(a,b"aaa")
        self.assertEqual(self.chunk(a,b"aaa"),{"offset":3})
        with self.assertRaises(StorageFault):
            self.chunk(a,b"bbb")
        self.chunk(b,b"bbb")
        first=self.call("finish",upload=a)
        self.assertEqual(self.call("finish",upload=a),first)
        with self.assertRaises(StorageFault) as ctx:
            self.call("finish",upload=b)
        self.assertEqual(ctx.exception.status,409)

    def test_bad_hash_and_partial_never_published(self):
        a=self.begin(b"correct")
        with self.assertRaises(StorageFault):
            self.call("finish",upload=a)
        self.chunk(a,b"altered")
        with self.assertRaises(StorageFault) as ctx:
            self.call("finish",upload=a)
        self.assertEqual(ctx.exception.code,"VAULT_HASH")
        self.assertEqual(self.v.dispatch(None,"transfer",dict(ticket=self.read,action="list",after=0))["items"],[])

    def test_scope_owner_paths_and_deletion_denied(self):
        for owner,ticket,action in (("bob",self.read,"list"),(None,self.write,"list"),
                                    (None,self.read,"begin"),(None,self.write,"delete"),(None,self.read,"delete")):
            with self.assertRaises(StorageFault):
                self.v.dispatch(owner,"transfer",dict(ticket=ticket,action=action,after=0))
        for path in ("../bad","x/../../test","/etc","x:ads","a\\b"):
            self.data["path"]=path
            with self.assertRaises(StorageFault):
                self.begin(b"")
        with self.assertRaises(StorageFault):
            self.v.dispatch(None,"issue",dict(scope="backup"))

    def test_empty_and_restart(self):
        a=self.begin(b"")
        self.call("finish",upload=a)
        restarted=Vault(Path(self.tmp))
        with self.assertRaises(StorageFault):
            restarted.dispatch(None,"transfer",dict(ticket=self.read,action="list",after=0))
        key=restarted.issue("alice","restore")["ticket"]
        files=restarted.dispatch(None,"transfer",dict(ticket=key,action="list",after=0))
        self.assertEqual(files["items"][0]["size"],0)

    def test_offline_backup_preserves_versions_and_draft(self):
        from scripts.backup_core import create_backup, restore_backup, verify_backup
        root=Path(self.tmp)
        source=root/"source"
        self.v=Vault(source)
        self.write=self.v.issue("alice","backup")["ticket"]
        key=self.begin(b"abc")
        self.chunk(key,b"abc")
        self.call("finish",upload=key)
        draft=self.begin(b"two")
        self.chunk(draft,b"two")
        (source/"deskbox-vault"/"ignored.txt").write_text("unmanaged")
        folder=create_backup(source,root/"copies",version="test",commit="isolation")
        meta=verify_backup(folder)
        self.assertEqual(len(meta["file_list"]),1)
        restore_backup(folder,root/"new")
        self.v=Vault(root/"new")
        self.write=self.v.issue("alice","backup")["ticket"]
        self.assertEqual(self.call("finish",upload=draft)["version"],2)
        self.assertEqual(self.call("finish",upload=key)["version"],1)
