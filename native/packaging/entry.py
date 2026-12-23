"""Isolated Windows launcher for the official ECO packaging entry point."""
import os
from pathlib import Path
import runpy
import sys

root = Path(__file__).resolve().parent
os.chdir(root)
os.environ["ECO_DATA_DIR"] = str(Path(os.environ["LOCALAPPDATA"]) / "ECO-P1A" / "data")
os.environ["TCL_LIBRARY"] = str(root / "runtime/tcl/tcl8.6")
os.environ["TK_LIBRARY"] = str(root / "runtime/tcl/tk8.6")
sys.path.insert(0, str(root))
runpy.run_path(str(root / "eco_entry.py"), run_name="__main__")
