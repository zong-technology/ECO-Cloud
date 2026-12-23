"""使用临时 HOME、隔离显示和合成账号，点击已组装 ECO 的实际 Tk 控件。"""
import os
from pathlib import Path
import sys
import time
import tkinter as tk
from tkinter import ttk

sys.path.insert(0,str(Path(os.environ["NATIVE"])/"build/ECO"))
from eco.cloud_window import Window

root=tk.Tk()
window=Window(root)


def click(area,label):
    next(w for w in area.winfo_children() if isinstance(w,ttk.Button) and w["text"]==label).invoke()
    deadline=time.monotonic()+15
    while window.busy:
        root.update()
        time.sleep(.01)
        if time.monotonic()>deadline:
            raise TimeoutError(label)


window.origin.delete(0,"end")
window.origin.insert(0,sys.argv[1])
window.name.insert(0,"tester")
window.password.insert(0,input())
click(window.body,"连接并登录")
tabs=next(w for w in window.body.winfo_children() if isinstance(w,ttk.Notebook))
window.model.set("local-test")
window.prompt.insert(0,"test")
click(window.prompt.master,"发送")
assert window.status.get().endswith("test")
for i,needle in [(1,"personal"),(2,"client interop")]:
    tabs.select(i)
    page=root.nametowidget(tabs.select())
    click(page,"刷新云端")
    box=next(w for w in page.winfo_children() if isinstance(w,tk.Listbox))
    assert needle in box.get(0)
click(window.body.winfo_children()[0],"退出登录")
assert window.client is None and window.path.read_text().strip()==sys.argv[1]
root.destroy()
print("PASS Tk login, chat, refresh tasks and memory, logout")
