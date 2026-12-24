"""Read back and compare every NSIS payload. This does not prove Windows execution."""
import os
import hashlib
from pathlib import Path
import subprocess
import tempfile

lab=Path(os.environ["NATIVE"])
with tempfile.TemporaryDirectory(dir=lab) as tmp:
    for name in ("ECO","DeskBox"):
        dest=Path(tmp)/name
        setup=lab/(name+"-P1A-win-x64-Setup.exe")
        src=lab/"payload"/name
        subprocess.run([os.getenv("SEVEN_ZIP","7z"),"x","-y","-o"+str(dest),setup],
                       check=True,stdout=subprocess.DEVNULL)
        files=[p for p in src.rglob("*") if p.is_file()]
        for file in files:
            target=dest/file.relative_to(src)
            if target.read_bytes()!=file.read_bytes():
                raise ValueError(file.name)
            if file.suffix==".py" and file.relative_to(src).parts[0]!="runtime":
                compile(file.read_bytes(),str(file),"exec")
        print("PASS NSIS readback",name,len(files),"files",setup.stat().st_size,"bytes",
              hashlib.sha256(setup.read_bytes()).hexdigest())
