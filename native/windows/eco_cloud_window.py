"""ECO Windows 安装版 --cloud 入口。密钥和会话仅由本进程持有。"""
import os
from pathlib import Path
import queue
import ssl
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from eco_cloud import Client, APIError


class WindowsClient(Client):
    def request(self, method, path, **kwargs):
        for attempt in range(3):
            try:
                return super().request(method, path, **kwargs)
            except (httpx.NetworkError, httpx.TimeoutException, APIError) as exc:
                if method != "GET" or attempt == 2 or (
                    isinstance(exc, APIError) and exc.status not in (502, 503, 504)
                ):
                    raise
                time.sleep(0.5 * (2 ** attempt))


def login(origin, username, password):
    if urlsplit(origin).scheme != "https":
        raise ValueError("需要 HTTPS")
    transport = httpx.HTTPTransport(verify=ssl.create_default_context(), trust_env=False)
    client = WindowsClient(origin, transport=transport, timeout=30)
    try:
        client.login(username, password)
        models = client.request("GET", "/api/v1/models")
        return client, models
    except Exception:
        client.close()
        raise


class Window:
    def __init__(self, root):
        self.root = root
        self.client = None
        self.events = queue.Queue()
        self.busy = False
        self.path = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ECO-P1A" / "cloud-server.txt"
        root.title("ECO · 云端工作区")
        root.geometry("840x600")
        root.minsize(560, 420)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.status = tk.StringVar(value="输入受信任的服务器地址。云端记录与本机资料分开。")
        ttk.Label(root, textvariable=self.status, padding=10).pack(side="bottom", fill="x")
        self.body = ttk.Frame(root, padding=18)
        self.body.pack(fill="both", expand=True)
        self.signin()
        root.after(40, self.pump)

    def clear(self):
        for w in self.body.winfo_children():
            w.destroy()

    def signin(self):
        self.clear()
        for name, key in [("服务器 HTTPS 地址", "origin"), ("用户名", "name"), ("密码", "password")]:
            ttk.Label(self.body, text=name).pack(anchor="w")
            field = ttk.Entry(self.body, show="*" if key == "password" else "")
            field.pack(fill="x", pady=7)
            setattr(self, key, field)
        self.origin.insert(0, self.path.read_text("utf-8") if self.path.is_file() else "https://")
        ttk.Button(self.body, text="连接并登录", command=self.connect).pack(anchor="w")

    def run(self, work, done):
        if self.busy:
            return
        self.busy = True
        self.status.set("正在连接…")
        def worker():
            try:
                self.events.put((done, work(), True))
            except Exception as exc:
                reason = exc.code if isinstance(exc, APIError) else "请检查服务器、证书和网络，写入结果请刷新核对"
                self.events.put((self.status.set, "未完成 · " + reason, True))
        threading.Thread(target=worker, daemon=True).start()

    def pump(self):
        while not self.events.empty():
            action, data, final = self.events.get()
            if final:
                self.busy = False
                self.status.set("已收到服务器回执")
            action(data)
        self.root.after(40, self.pump)

    def connect(self):
        origin, user, pw = self.origin.get().strip(), self.name.get().strip(), self.password.get()
        self.password.delete(0, "end")
        def show(result):
            self.client, models = result
            self.clear()
            try:
                self.path.parent.mkdir(exist_ok=True, parents=True)
                self.path.write_text(origin, encoding="utf-8")
            except OSError:
                self.status.set("已登录，地址未保存")
            top = ttk.Frame(self.body)
            top.pack(fill="x")
            ttk.Label(top, text=user + "  ·  " + origin).pack(side="left")
            ttk.Button(top, text="退出登录", command=self.logout).pack(side="right")
            tabs = ttk.Notebook(self.body)
            tabs.pack(fill="both", expand=True, pady=12)
            page = ttk.Frame(tabs, padding=8)
            tabs.add(page, text="对话")
            ids = [m["id"] for m in models["models"] if m["enabled"] and {"text","streaming"} <= set(m["capabilities"])]
            self.task_models = {m["id"] for m in models["models"] if "function_calling" in m["capabilities"]}
            self.propose = tk.BooleanVar(value=False)
            self.model = ttk.Combobox(page, state="readonly", values=ids)
            self.model.set(models["default_model"] if models["default_model"] in ids else "local-test")
            self.model.pack(anchor="w")
            ttk.Checkbutton(page,text="本轮允许生成待办提议（另行确认才保存）",variable=self.propose).pack(anchor="w")
            self.transcript = tk.Text(page, wrap="word", state="disabled", height=8)
            self.transcript.pack(fill="both", expand=True, pady=8)
            self.prompt = ttk.Entry(page)
            self.prompt.pack(side="left", fill="x", expand=True)
            ttk.Button(page, text="发送", command=self.chat).pack(side="right")
            for kind, label in (("tasks","生活任务"),("memory","长期记忆")):
                self.records(tabs, kind, label)
            self.engineering(tabs)
        self.run(lambda: login(origin, user, pw), show)

    def engineering(self, tabs):
        page = ttk.Frame(tabs, padding=8)
        tabs.add(page, text="DeskBox 授权资料")
        ttk.Label(page, text="只显示已获授权的云项目。文件仅显示索引。").pack(anchor="w")
        projects = ttk.Combobox(page, state="readonly")
        projects.pack(fill="x", pady=8)
        rows = tk.Listbox(page)
        rows.pack(fill="both", expand=True)
        ids = []

        def all_rows(path):
            results = []
            while True:
                data = self.client.request("GET", path, params={"limit":100,"offset":len(results)})
                results.extend(data["items"])
                if not data["items"] or len(results) >= data["total"]:
                    return results

        def show(entries):
            ids[:] = [r["id"] for r in entries]
            projects["values"] = [r["data"]["name"]+" · "+r["id"][:8] for r in entries]
            projects.set("")
            if entries:
                projects.current(0)
            else:
                self.status.set("暂无授权，请在 DeskBox 中选择项目并授权 ECO")

        base = "/api/v1/eco/deskbox/projects"
        def load(kind):
            if self.busy:
                return
            rows.delete(0,"end")
            if not kind:
                self.run(lambda: all_rows(base), show)
                return
            index = projects.current()
            if index < 0:
                self.status.set("请先刷新并选择已授权项目")
                return
            path = base+"/"+ids[index]+"/"+kind
            def display(entries):
                if index == projects.current():
                    for r in entries:
                        data = r["data"]
                        rows.insert("end", data.get("title", data.get("name",""))+"  "+data.get("status",""))
            self.run(lambda: all_rows(path), display)

        projects.bind("<<ComboboxSelected>>", lambda _: rows.delete(0,"end"))
        for key,title in [("", "刷新授权项目"), ("tasks","工程任务"), ("files","工程文件索引")]:
            ttk.Button(page, text=title, command=lambda k=key: load(k)).pack(side="left")

    def append(self, text):
        self.transcript.configure(state="normal")
        self.transcript.insert("end", text)
        self.transcript.see("end")
        self.transcript.configure(state="disabled")

    def chat(self):
        text, model = self.prompt.get().strip(), self.model.get()
        if not text or self.busy:
            return
        propose=self.propose.get()
        if propose and model not in self.task_models:
            self.status.set("此模型未登记待办提议能力，请切换模型或取消勾选")
            return
        if model != "local-test" and not messagebox.askyesno("外部模型授权", f"将本次内容发给 {model}，可能计费。继续？"):
            return
        self.propose.set(False)
        self.prompt.delete(0,"end")
        self.append(f"\n我  {text}\n{model}  ")
        def send():
            for part in self.client.stream_chat(text, model=model, propose_task=propose, authorized_models=[model] if model!="local-test" else []):
                if part["type"] == "delta":
                    self.events.put((self.append, part["text"], False))
                if part["type"] == "done":
                    if part.get("model")!=model or part["mode"]!=("test" if model=="local-test" else "external"):
                        raise ConnectionError()
                    return part
            raise ConnectionError()
        def received(part):
            self.status.set("模型回执 · " + part["mode"])
            proposal=part.get("task_proposal")
            if not propose or not proposal:
                return
            title=proposal["title"]
            if messagebox.askyesno("待办提议","确认将以下待办写入当前账号？\n"+title):
                key=uuid4().hex
                self.run(lambda:self.client.create_task(title,confirmed=True,key=key),
                         lambda row:self.status.set("已保存生活任务 · "+row["item"]["id"]))
            else:
                self.status.set("已放弃待办提议")
        self.run(send,received)

    def records(self, tabs, kind, label):
        page = ttk.Frame(tabs, padding=8)
        tabs.add(page,text=label)
        box = tk.Listbox(page, exportselection=False)
        box.pack(fill="both",expand=True)
        entry = ttk.Entry(page)
        entry.pack(fill="x",pady=8)
        rows = []
        def show(data):
            rows[:] = data["items"]
            box.delete(0,"end")
            for row in rows:
                value = row["data"]
                box.insert("end", value["content"] if kind=="memory" else
                           ("✓ " if value.get("completed") else "○ ") + value["title"])
        def fetch():
            return self.client.tasks() if kind=="tasks" else self.client.memories()
        def create():
            text = entry.get().strip()
            if not text or self.busy or not messagebox.askyesno(label,"确认写入云端？\n"+text):
                return
            key = uuid4().hex
            def save():
                if kind=="tasks":
                    self.client.create_task(text,confirmed=True,key=key)
                else:
                    self.client.save_memory(content=text,confirmed=True,key=key)
                return fetch()
            self.run(save, lambda data:(entry.delete(0,"end") if entry.get().strip()==text else None,show(data)))
        def finish():
            if self.busy or not box.curselection():
                return
            row=rows[box.curselection()[0]]
            def update():
                self.client.request("PATCH","/api/v1/eco/tasks/"+row["id"],
                                    data={"revision":row["revision"],"completed":True},key=uuid4().hex)
                return fetch()
            self.run(update,show)
        ttk.Button(page,text="刷新云端",command=lambda:self.run(fetch,show)).pack(side="left")
        ttk.Button(page,text="新增"+label,command=create).pack(side="left")
        if kind=="tasks":
            ttk.Button(page,text="完成所选",command=finish).pack(side="right")

    def logout(self, close=False):
        if self.busy:
            self.status.set("请等待当前请求结束")
            return
        def revoke():
            try:
                self.client.logout()
                return "已退出"
            except Exception:
                return "本机已退出，远端会话撤销未确认"
            finally:
                self.client.close()
        def done(msg):
            self.client=None
            self.status.set(msg)
            self.root.destroy() if close else self.signin()
        self.run(revoke,done)

    def close(self):
        if self.busy:
            self.status.set("请等待当前请求结束")
        elif self.client:
            self.logout(True)
        else:
            self.root.destroy()


def main():
    root=tk.Tk()
    Window(root)
    root.mainloop()
    return 0
