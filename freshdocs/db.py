import sqlite3, json, uuid, datetime, contextlib, threading, os
from pathlib import Path

def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def uid(): return str(uuid.uuid4())
def dump(v): return json.dumps(v, separators=(",",":"), ensure_ascii=False)
def load(v): return json.loads(v) if v else {}
SCHEMA="""
CREATE TABLE IF NOT EXISTS workspaces(id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, login TEXT NOT NULL, workspace_id TEXT NOT NULL REFERENCES workspaces(id), role TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),csrf TEXT NOT NULL,token_cipher TEXT,expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS repositories(id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL REFERENCES workspaces(id),installation_id TEXT NOT NULL,provider_id TEXT NOT NULL,name TEXT NOT NULL,branch TEXT NOT NULL,state TEXT NOT NULL,settings TEXT NOT NULL,version INTEGER NOT NULL DEFAULT 1,index_sha TEXT,index_count INTEGER DEFAULT 0,created_at TEXT NOT NULL, UNIQUE(installation_id,provider_id),UNIQUE(workspace_id,id));
CREATE TABLE IF NOT EXISTS documents(repo_id TEXT NOT NULL,workspace_id TEXT NOT NULL,sha TEXT NOT NULL,path TEXT NOT NULL,hash TEXT NOT NULL,headings TEXT NOT NULL,PRIMARY KEY(repo_id,sha,path),FOREIGN KEY(workspace_id,repo_id) REFERENCES repositories(workspace_id,id));
CREATE TABLE IF NOT EXISTS deliveries(delivery_id TEXT PRIMARY KEY,received_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,repo_id TEXT NOT NULL,kind TEXT NOT NULL,dedup_key TEXT NOT NULL UNIQUE,status TEXT NOT NULL,payload TEXT NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,available_at TEXT NOT NULL,lease_at TEXT,error TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,FOREIGN KEY(workspace_id,repo_id) REFERENCES repositories(workspace_id,id));
CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,repo_id TEXT NOT NULL,job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id),source_pr INTEGER NOT NULL,source_sha TEXT NOT NULL,base_sha TEXT NOT NULL,status TEXT NOT NULL,title TEXT NOT NULL,summary TEXT NOT NULL,risk TEXT NOT NULL,confidence REAL,revision TEXT NOT NULL,pr_number INTEGER,pr_url TEXT,head_sha TEXT,review_state TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,FOREIGN KEY(workspace_id,repo_id) REFERENCES repositories(workspace_id,id));
CREATE TABLE IF NOT EXISTS audit(id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,repo_id TEXT,actor TEXT NOT NULL,action TEXT NOT NULL,object_id TEXT NOT NULL,detail TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY,applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feedback(id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,draft_id TEXT NOT NULL REFERENCES drafts(id),repo_id TEXT NOT NULL,actor TEXT NOT NULL,rating TEXT NOT NULL,reason TEXT NOT NULL,created_at TEXT NOT NULL,FOREIGN KEY(workspace_id,repo_id) REFERENCES repositories(workspace_id,id),UNIQUE(draft_id,actor));
CREATE TABLE IF NOT EXISTS model_usage(id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,repo_id TEXT NOT NULL,job_id TEXT NOT NULL REFERENCES jobs(id),call_kind TEXT NOT NULL,input_tokens INTEGER NOT NULL,output_tokens INTEGER NOT NULL,created_at TEXT NOT NULL,FOREIGN KEY(workspace_id,repo_id) REFERENCES repositories(workspace_id,id));
CREATE TABLE IF NOT EXISTS model_reservations(id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,repo_id TEXT NOT NULL,job_id TEXT NOT NULL REFERENCES jobs(id),reserved_tokens INTEGER NOT NULL,created_at TEXT NOT NULL,FOREIGN KEY(workspace_id,repo_id) REFERENCES repositories(workspace_id,id));
CREATE TABLE IF NOT EXISTS oauth_states(state TEXT PRIMARY KEY,expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deleted_identities(user_id TEXT PRIMARY KEY,deleted_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS model_usage_scope ON model_usage(workspace_id,created_at);
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(status,available_at);
CREATE INDEX IF NOT EXISTS draft_scope ON drafts(workspace_id,repo_id,status);
CREATE INDEX IF NOT EXISTS audit_scope ON audit(workspace_id,created_at);
"""
class DB:
    def __init__(self,url):
        self.pg=url.startswith(("postgresql://","postgres://"))
        self.url=url
        self.rls=self.pg and os.environ.get("FRESHDOCS_RLS","0")=="1"
        self.path=url.removeprefix("sqlite:///")
        self.lock=threading.RLock()
        if not self.pg:
            Path(self.path).parent.mkdir(parents=True,exist_ok=True)
        with self.tx() as c:
            if self.pg:c.execute("SELECT pg_advisory_xact_lock(837422011)")
            for sql in SCHEMA.split(";"):
                if sql.strip(): c.execute(sql)
            if not c.one("SELECT version FROM schema_migrations WHERE version=1"):
                c.execute("INSERT INTO schema_migrations VALUES(1,?)",(now(),))
            if not c.one("SELECT version FROM schema_migrations WHERE version=2"):
                for table,col,typ in (("jobs","lease_owner","TEXT"),("jobs","started_at","TEXT"),("documents","blob_sha","TEXT"),("audit","correlation_id","TEXT"),("audit","revision_hash","TEXT"),("drafts","revision_hash","TEXT")):
                    existing=c.one("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=? AND column_name=?",(table,col)) if self.pg else next((r for r in c.all("PRAGMA table_info("+table+")") if r["name"]==col),None)
                    if not existing:c.execute("ALTER TABLE "+table+" ADD COLUMN "+col+" "+typ)
                c.execute("INSERT INTO schema_migrations VALUES(2,?)",(now(),))
    @contextlib.contextmanager
    def tx(self, write=True, workspace=None):
        if self.pg:
            import psycopg
            from psycopg.rows import dict_row
            con=psycopg.connect(self.url,row_factory=dict_row)
        else:
            con=sqlite3.connect(self.path,timeout=20)
            con.row_factory=sqlite3.Row
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("PRAGMA journal_mode=WAL")
        try:
            if not self.pg and write: con.execute("BEGIN IMMEDIATE")
            if self.rls and workspace is not None:
                con.execute("SET LOCAL ROLE freshdocs_tenant")
                con.execute("SELECT set_config('freshdocs.workspace_id', %s, true)",(workspace,))
            yield Conn(con,self.pg)
            con.commit()
        except BaseException:
            con.rollback(); raise
        finally: con.close()
    def one(self,sql,args=(),workspace=None):
        with self.tx(False,workspace) as c: return c.one(sql,args)
    def all(self,sql,args=(),workspace=None):
        with self.tx(False,workspace) as c: return c.all(sql,args)
class Conn:
    def __init__(self,con,pg): self.con=con; self.pg=pg
    def execute(self,sql,args=()): return self.con.execute(sql.replace("?","%s") if self.pg else sql,args)
    def one(self,sql,args=()):
        r=self.execute(sql,args).fetchone()
        return dict(r) if r is not None else None
    def all(self,sql,args=()): return [dict(r) for r in self.execute(sql,args).fetchall()]
def audit(c,w,repo,actor,action,obj,detail="",correlation_id=None,revision_hash=None):
    c.execute("INSERT INTO audit(id,workspace_id,repo_id,actor,action,object_id,detail,created_at,correlation_id,revision_hash) VALUES(?,?,?,?,?,?,?,?,?,?)",(uid(),w,repo,actor,action,obj,detail,now(),correlation_id,revision_hash))
def enqueue(c,repo,kind,key,payload):
    j=uid(); t=now()
    c.execute("INSERT INTO jobs(id,workspace_id,repo_id,kind,dedup_key,status,payload,available_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(dedup_key) DO NOTHING",(j,repo["workspace_id"],repo["id"],kind,key,"QUEUED",dump(payload),t,t,t))
    return c.one("SELECT id,status FROM jobs WHERE dedup_key=?",(key,))
