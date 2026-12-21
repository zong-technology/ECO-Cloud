import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class FirmwareHostTests(unittest.TestCase):
    def test_buffer_sequence_gain_offline_and_unknown_pins(self):
        compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
        if not compiler:
            self.skipTest("此主机没有 C++ 编译器")
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "eco-board-host-check"
            subprocess.run([compiler,"-std=c++14","-Wall","-Wextra","-Werror",
                            str(root/"firmware/host/check.cpp"),"-o",str(binary)],check=True)
            subprocess.run([str(binary)],check=True,timeout=5)
