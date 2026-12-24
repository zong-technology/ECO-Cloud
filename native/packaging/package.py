"""Cross-package the actual assembled Windows projects. Never include local state."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import zipfile

here=Path(__file__).resolve().parent
lab=Path(os.environ["NATIVE"]).resolve()
work=lab/"payload"
work.mkdir()
eco,desk=work/"ECO",work/"DeskBox"
eco.mkdir()
desk.mkdir()
runtime=eco/"runtime"
runtime.mkdir()
for line in (here/"windows.sha256").read_text().splitlines():
    sha,name=line.split()
    path=lab/name
    if hashlib.sha256(path.read_bytes()).hexdigest()!=sha:
        raise ValueError("依赖哈希不符 "+name)
    if path.suffix==".msi":
        subprocess.run(["msiextract","-C",runtime,path],check=True,stdout=subprocess.DEVNULL)
    else:
        with zipfile.ZipFile(path) as z:
            if any(".data/" in n for n in z.namelist()):
                raise ValueError("需要 wheel 安装映射 "+name)
            z.extractall(runtime/"Lib/site-packages")
for name in ["pythonw.exe","python.exe","DLLs/_tkinter.pyd","tcl/tk8.6/tk.tcl","Lib/site-packages/fastapi/__init__.py"]:
    if not (runtime/name).is_file():
        raise ValueError(name)
base=lab/"build/ECO"
for name in ("eco","eco_cloud"):
    shutil.copytree(base/name,eco/name,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
for name in ("runtime-notices.txt","eco_entry.py"):
    shutil.copy2(base/"packaging/windows"/name,eco)
shutil.copy2(here/"entry.py",eco)
shutil.copy2(lab/"DeskBox.exe",desk)
(desk/"tools").mkdir()
shutil.copy2(lab/"build/DeskBox/tools/install-document-skills.ps1",desk/"tools")
for product in (desk,eco):
    entries=list(product.rglob("*"))
    if any(p.suffix.lower() in (".db",".sqlite3",".key",".pem.key") or p.name==".env" or p.is_symlink() for p in entries):
        raise ValueError("Unexpected payload")
    remove=work/(product.name+".nsh")
    with remove.open("w",encoding="utf-8-sig") as f:
        for p in sorted(entries,key=lambda p:len(p.parts),reverse=True):
            rel=str(p.relative_to(product)).replace("/",chr(92)).replace("$","$$")
            f.write(('RMDir' if p.is_dir() else 'Delete')+' "$INSTDIR'+chr(92)+rel+'"\n')
    output=lab/(product.name+"-P1A-win-x64-Setup.exe")
    subprocess.run(["makensis","-V2","-INPUTCHARSET","UTF8","-DPRODUCT="+product.name,
        "-DOUTPUT="+str(output),"-DPAYLOAD="+str(product),"-DREMOVE="+str(remove),
        *(["-DDESK"] if product==desk else []),str(here/"windows.nsi")],check=True)
    print(product.name,output.stat().st_size,"bytes")
