import unittest
from unittest.mock import patch
from scripts import capacity as c


class DiskTests(unittest.TestCase):
    def test_vfs_exhaustion_and_pass(self):
        for free, valid in ((540,False),(1400,True)):
            with patch.object(c,"docker",side_effect=["vfs|/data","343931860"]), \
                 patch.dict(c.os.environ,DOCKER_HOST="unix:///local"), \
                 patch.object(c,"location",return_value=(2,free*c.MIB,100000)):
                plan=c.plan("/instance","local:test")
                self.assertEqual(plan["ok"],valid)
                self.assertEqual(len(plan["volumes"]),1)

    def test_same_disk_aggregate_and_separate_inode_floor(self):
        with patch.object(c,"location",side_effect=[(1,300*c.MIB,9000),(1,300*c.MIB,9000),(2,500*c.MIB,71)]):
            volumes=c.assess([("app","/a",100*c.MIB,200),("backup","/b",100*c.MIB,300),
                              ("tmp","/c",0,100)])
            self.assertEqual([v["ok"] for v in volumes],[False,False])

    def test_remote_refused(self):
        with patch.dict(c.os.environ,DOCKER_HOST="tcp://example.invalid:1234"),self.assertRaises(ValueError):
            c.plan("/instance","ref")

    def test_upgrade_snapshot_counted(self):
        with patch.object(c,"docker",side_effect=["overlay2|/data","345000000"]), \
             patch.dict(c.os.environ,DOCKER_HOST="unix:///local"), \
             patch.object(c,"location",return_value=(1,1050*c.MIB,100000)):
            with self.assertRaisesRegex(ValueError,"空间"):
                c.require("/app","image",restored=450*c.MIB,store="/backup")
