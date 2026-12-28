"""Independent append-only DeskBox vault. Never map client filenames onto NAS paths."""
import base64
from contextlib import closing
from datetime import datetime
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from urllib.parse import urlsplit

from backend.clock import utc_now
from .errors import StorageFault

BLOCK = 256 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS versions(
 id INTEGER PRIMARY KEY, root TEXT NOT NULL, label TEXT NOT NULL, path TEXT NOT NULL,
 modified TEXT NOT NULL, size INTEGER NOT NULL, sha TEXT NOT NULL, revision INTEGER NOT NULL,
 saved TEXT NOT NULL, upload TEXT NOT NULL UNIQUE, UNIQUE(root,path,revision));
CREATE TABLE IF NOT EXISTS drafts(
 upload TEXT PRIMARY KEY, root TEXT, label TEXT, path TEXT, modified TEXT,
 size INTEGER, sha TEXT, parent INTEGER, offset INTEGER);
CREATE TABLE IF NOT EXISTS blocks(
 upload TEXT NOT NULL, offset INTEGER NOT NULL, content BLOB NOT NULL, PRIMARY KEY(upload,offset));
"""
READ = {"list", "read"}
WRITE = {"begin", "chunk", "finish"}


def require(ok, code="VAULT_INPUT", status=422):
    if not ok:
        raise StorageFault(status, code, "资料库操作未通过校验")


def text(obj, key, limit=100):
    val = obj.get(key)
    require(isinstance(val, str) and 0 < len(val) <= limit and not any(ord(c)<32 for c in val))
    return val


def num(obj, key):
    val = obj.get(key)
    require(type(val) is int and 0 <= val <= 2**50)
    return val


def digest(b):
    return hashlib.sha256(b).hexdigest()


def logical(path):
    for s in path.split("/"):
        require(s not in ("", ".", "..") and not re.search(r'[\\:*?"<>|]|[. ]$', s))
    return path


class Vault:
    def __init__(self, directory):
        self.path = Path(directory) / "deskbox-vault"
        self.lock = threading.Lock()
        self.sessions = {}

    def issue(self, owner, scope, roots=None):
        if scope == "backup_roots":
            require(isinstance(roots,list) and 0<len(roots)<=128,"VAULT_SCOPE",403)
            scope = "backup"
        else:
            roots = None
        require(scope in ("backup","restore"))
        url = os.getenv("ECO_VAULT_DIRECT_URL","")
        if url:
            u = urlsplit(url)
            require(u.scheme=="https" and u.hostname and u.username is None and u.path in ("","/")
                    and not u.query and not u.fragment and "\\" not in url)
        ticket = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self.lock:
            self.sessions = {k:v for k,v in self.sessions.items() if v[2] > now}
            require(len(self.sessions)<256,"VAULT_BUSY",429)
            self.sessions[digest(ticket.encode())] = (owner,scope,now+300,roots)
        return dict(ticket=ticket, url=url, expires_in=300, block=BLOCK)

    def dispatch(self, owner, op, obj):
        require(isinstance(obj,dict))
        if op=="issue":
            require(owner is not None, "VAULT_SCOPE",403)
            return self.issue(owner,obj.get("scope"),obj.get("roots"))
        require(op=="transfer")
        ticket = text(obj,"ticket")
        with self.lock:
            entry = self.sessions.get(digest(ticket.encode()))
        require(entry and entry[2]>time.monotonic() and owner in (None,entry[0]),"VAULT_SESSION",401)
        owner, scope, _, roots = entry
        action = text(obj,"action")
        require(action in (READ if scope=="restore" else WRITE),"VAULT_SCOPE",403)
        self.path.mkdir(exist_ok=True,parents=True,mode=0o700)
        dbpath = self.path / (digest(owner.encode())+".sqlite3")
        try:
            with closing(sqlite3.connect(dbpath,timeout=10)) as db:
                db.row_factory=sqlite3.Row
                db.executescript(SCHEMA)
                with db:
                    if action in WRITE:
                        db.execute("BEGIN IMMEDIATE")
                    if roots is not None:
                        if action=="begin":
                            require(obj.get("root") in roots,"VAULT_SCOPE",403)
                        else:
                            upload=text(obj,"upload",64)
                            row=db.execute("""SELECT root FROM drafts WHERE upload=?
                                UNION ALL SELECT root FROM versions WHERE upload=?""",(upload,upload)).fetchone()
                            require(row and row[0] in roots,"VAULT_SCOPE",403)
                    return self.apply(db,action,obj)
        except (sqlite3.Error,OSError):
            raise StorageFault(503,"VAULT_STORAGE","资料库存储暂不可用") from None

    def apply(self,db,action,obj):
        if action=="list":
            rows=db.execute("SELECT id,root,label,path,modified,size,sha,revision,saved FROM versions "
                            "WHERE id>? ORDER BY id LIMIT 100",(num(obj,"after"),)).fetchall()
            return {"items":[dict(r) for r in rows]}
        if action=="read":
            block=db.execute("SELECT content FROM blocks JOIN versions USING(upload) WHERE id=? AND offset=?",
                             (num(obj,"version"),num(obj,"offset"))).fetchone()
            require(block,"VAULT_MISSING",404)
            return {"chunk":base64.b64encode(block[0]).decode(),"sha":digest(block[0])}
        if action=="begin":
            root=text(obj,"root",32)
            require(re.fullmatch("[a-f0-9]{32}",root))
            label=logical(text(obj,"label",180))
            require("/" not in label)
            path=logical(text(obj,"path",1024))
            modified=text(obj,"modified",40)
            try:
                require(datetime.fromisoformat(modified).tzinfo is not None)
            except ValueError:
                require(False)
            size=num(obj,"size")
            sha=text(obj,"sha",64)
            require(re.fullmatch("[0-9a-f]{64}",sha))
            head=db.execute("SELECT * FROM versions WHERE root=? AND path=? ORDER BY revision DESC LIMIT 1",
                            (root,path)).fetchone()
            if head and (head["sha"],head["size"],head["modified"])==(sha,size,modified):
                return dict(unchanged=True,version=head["id"],offset=size)
            meta=(root,label,path,modified,size,sha,head["revision"] if head else 0)
            upload=digest(repr(meta).encode())
            db.execute("INSERT OR IGNORE INTO drafts VALUES(?,?,?,?,?,?,?,?,0)",(upload,*meta))
            row=db.execute("SELECT offset FROM drafts WHERE upload=?",(upload,)).fetchone()
            return dict(unchanged=False,upload=upload,offset=row[0])
        upload=text(obj,"upload",64)
        row=db.execute("SELECT * FROM drafts WHERE upload=?",(upload,)).fetchone()
        if row is None and action=="finish":
            done=db.execute("SELECT id,sha FROM versions WHERE upload=?",(upload,)).fetchone()
            if done:
                return dict(version=done[0],sha=done[1])
        require(row,"VAULT_DRAFT",404)
        if action=="chunk":
            offset=num(obj,"offset")
            try:
                data=base64.b64decode(text(obj,"chunk",350000),validate=True)
            except ValueError:
                require(False)
            require(0 < len(data)==min(BLOCK,row["size"]-offset) and digest(data)==obj.get("sha"),
                    "VAULT_HASH",422)
            if offset<row["offset"]:
                old=db.execute("SELECT content FROM blocks WHERE upload=? AND offset=?",(upload,offset)).fetchone()
                require(old and old[0]==data,"VAULT_CONFLICT",409)
                return dict(offset=offset+len(data))
            require(offset==row["offset"],"VAULT_OFFSET",409)
            db.execute("INSERT INTO blocks VALUES(?,?,?)",(upload,offset,data))
            db.execute("UPDATE drafts SET offset=offset+? WHERE upload=?",(len(data),upload))
            return dict(offset=offset+len(data))
        head=db.execute("SELECT COALESCE(MAX(revision),0) FROM versions WHERE root=? AND path=?",
                        (row["root"],row["path"])).fetchone()[0]
        require(head==row["parent"],"VAULT_CONFLICT",409)
        require(row["offset"]==row["size"],"VAULT_INCOMPLETE",409)
        actual=hashlib.sha256()
        for block, in db.execute("SELECT content FROM blocks WHERE upload=? ORDER BY offset",(upload,)):
            actual.update(block)
        require(actual.hexdigest()==row["sha"],"VAULT_HASH",422)
        cur=db.execute("""INSERT INTO versions(root,label,path,modified,size,sha,revision,saved,upload)
                        SELECT root,label,path,modified,size,sha,parent+1,?,upload FROM drafts WHERE upload=?""",
                       (utc_now().isoformat(),upload))
        db.execute("DELETE FROM drafts WHERE upload=?",(upload,))
        return dict(version=cur.lastrowid,sha=row["sha"])
