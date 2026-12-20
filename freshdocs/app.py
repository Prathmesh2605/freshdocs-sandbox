"""FreshDocs HTTP API and static dashboard."""
import base64, datetime, hashlib, json, secrets, threading, uuid, hmac, re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode
import httpx
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException, Request, Depends, Query
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .config import Config
from .db import DB, now, uid, dump, load, audit, enqueue
from .github import GitHub, ProviderError, signature_valid, validate_sha
from .worker import Worker
from .engine import SECRET,INJECTION,sha
from . import demo

class ImportRepo(BaseModel):
    installation_id: str
    provider_id: str
class Settings(BaseModel):
    state: str
    include: list[str] = Field(min_length=1,max_length=20)
    exclude: list[str] = Field(default_factory=list,max_length=20)
    max_lines: int = Field(default=200,ge=1,le=200)
    version: int
    branch: str|None=None
    reviewers: list[str]=Field(default_factory=list,max_length=10)
    retention_days: int=Field(default=90,ge=1,le=90)
class Feedback(BaseModel):
    rating:str
    reason:str=Field(default="",max_length=500)
    consent:bool=False
class DeleteWorkspace(BaseModel):
    confirmation:str
class DemoEvent(BaseModel):
    kind: str="api"
class DemoReview(BaseModel):
    action: str

def create_app(cfg=None):
    cfg=cfg or Config();db=DB(cfg.database);gh=GitHub(cfg);worker=Worker(db,cfg,gh)
    cipher=Fernet(base64.urlsafe_b64encode(hashlib.sha256(cfg.secret.encode()).digest()))
    if cfg.demo:demo.seed(db)
    stop=threading.Event()
    @asynccontextmanager
    async def lifespan(app):
        stop.clear(); t=None
        if cfg.worker:t=threading.Thread(target=worker.loop,args=(stop,),daemon=True);t.start()
        yield
        stop.set()
        if t:t.join(timeout=3)
    app=FastAPI(title="FreshDocs",version="0.2.0",lifespan=lifespan)
    app.state.db=db;app.state.worker=worker;app.state.config=cfg
    static=Path(__file__).parent/"static";app.mount("/static",StaticFiles(directory=static),name="static")
    @app.middleware("http")
    async def headers(request,call_next):
        response=await call_next(request)
        response.headers["X-Content-Type-Options"]="nosniff";response.headers["Referrer-Policy"]="same-origin";response.headers["X-Frame-Options"]="DENY"
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self' https://github.com"
        if cfg.secure:response.headers["Strict-Transport-Security"]="max-age=31536000"
        if request.url.path.startswith(("/v1","/auth")):response.headers["Cache-Control"]="no-store"
        return response
    @app.exception_handler(ProviderError)
    async def provider_error(request,e): return JSONResponse({"detail":e.code},status_code=503 if e.retry else 409)
    def expire(hours=8):return (datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(hours=hours)).isoformat()
    def make_session(user_id,token=None):
        sid=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(24)
        with db.tx() as c:c.execute("INSERT INTO sessions VALUES(?,?,?,?,?)",(sid,user_id,csrf,cipher.encrypt(token.encode()).decode() if token else None,expire()))
        return sid
    def cookie(response,sid):response.set_cookie("fd_session",sid,httponly=True,secure=cfg.secure,samesite="lax",max_age=28800,path="/");return response
    def user(request:Request):
        sid=request.cookies.get("fd_session");row=db.one("SELECT s.*,u.login,u.workspace_id,u.role,u.id AS uid,w.name AS workspace_name FROM sessions s JOIN users u ON s.user_id=u.id JOIN workspaces w ON u.workspace_id=w.id WHERE s.id=? AND s.expires_at>?",(sid or "",now()))
        if not row:raise HTTPException(401,"Sign in required")
        if request.method not in ("GET","HEAD","OPTIONS") and not hmac.compare_digest(request.headers.get("X-CSRF-Token",""),row["csrf"]):raise HTTPException(403,"Invalid CSRF token")
        if not cfg.demo and row["login"] not in cfg.allowed_users and cfg.allowed_users:raise HTTPException(403,"User not authorized")
        return row
    def token(u):
        try:return cipher.decrypt(u["token_cipher"].encode()).decode()
        except Exception:raise HTTPException(401,"Sign in again")
    def grant(u,r):
        if cfg.demo:return
        try: matching=[x for x in gh.user_repos(token(u),r["installation_id"]) if str(x["id"])==r["provider_id"] and x.get("permissions",{}).get("admin")]
        except ProviderError:raise HTTPException(403,"Repository entitlement could not be verified")
        if not matching:raise HTTPException(404,"Repository not found")
    def repos_for(u):
        result=db.all("SELECT * FROM repositories WHERE workspace_id=? ORDER BY name",(u["workspace_id"],),workspace=u["workspace_id"])
        if cfg.demo:return result
        visible=[]
        for r in result:
            try:grant(u,r);visible.append(r)
            except HTTPException:pass
        return visible
    def repo(u,rid):
        r=db.one("SELECT * FROM repositories WHERE workspace_id=? AND id=?",(u["workspace_id"],rid),workspace=u["workspace_id"])
        if not r:raise HTTPException(404,"Repository not found")
        grant(u,r);return r
    def draft(u,did):
        d=db.one("SELECT * FROM drafts WHERE workspace_id=? AND id=?",(u["workspace_id"],did),workspace=u["workspace_id"])
        if not d:raise HTTPException(404,"Draft not found")
        r=repo(u,d["repo_id"]);d["revision"]=load(d["revision"]);return d,r
    def public_repo(r):return {**r,"settings":load(r["settings"])}
    @app.get("/")
    def root():return FileResponse(static/"index.html")
    @app.get("/health")
    def health():return {"status":"ok","demo":cfg.demo}
    @app.post("/auth/demo")
    def demo_login():
        if not cfg.demo:raise HTTPException(404)
        return cookie(JSONResponse({"ok":True}),make_session("demo-user"))
    @app.get("/auth/github/start")
    def start_auth():
        if cfg.demo or not cfg.client_id or not cfg.client_secret:raise HTTPException(503,"GitHub OAuth not configured")
        state=secrets.token_urlsafe(32); redirect=cfg.url+"/auth/github/callback"
        with db.tx() as c:c.execute("INSERT INTO oauth_states VALUES(?,?)",(sha(state),expire(1/6)))
        res=RedirectResponse("https://github.com/login/oauth/authorize?"+urlencode({"client_id":cfg.client_id,"redirect_uri":redirect,"state":state}))
        res.set_cookie("fd_oauth",state,httponly=True,secure=cfg.secure,samesite="lax",max_age=600);return res
    @app.get("/auth/github/callback")
    def callback(request:Request,code:str="",state:str=""):
        if not code or not state or not hmac.compare_digest(request.cookies.get("fd_oauth",""),state):raise HTTPException(403,"Invalid OAuth state")
        with db.tx() as c:
            consumed=c.execute("DELETE FROM oauth_states WHERE state=? AND expires_at>?",(sha(state),now()))
            if not consumed.rowcount:raise HTTPException(403,"Expired or replayed OAuth state")
        try:
            r=httpx.post("https://github.com/login/oauth/access_token",headers={"Accept":"application/json"},json={"client_id":cfg.client_id,"client_secret":cfg.client_secret,"code":code,"redirect_uri":cfg.url+"/auth/github/callback"},timeout=20)
            access=r.json()["access_token"]; profile=gh.user(access)
        except Exception:raise HTTPException(401,"GitHub sign-in failed")
        login=profile["login"]
        if cfg.allowed_users and login not in cfg.allowed_users:raise HTTPException(403,"User not authorized")
        who="github-"+str(profile["id"]);w="ws-"+str(profile["id"])
        with db.tx() as c:
            c.execute("INSERT INTO workspaces VALUES(?,?,?) ON CONFLICT(id) DO NOTHING",(w,login+" workspace",now()))
            c.execute("INSERT INTO users VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET login=excluded.login",(who,login,w,"owner"))
        res=cookie(RedirectResponse("/"),make_session(who,access));res.delete_cookie("fd_oauth");return res
    @app.post("/auth/logout")
    def logout(u=Depends(user)):
        with db.tx() as c:c.execute("DELETE FROM sessions WHERE id=?",(u["id"],))
        res=JSONResponse({"ok":True});res.delete_cookie("fd_session");return res
    @app.get("/v1/session")
    def session(u=Depends(user)):
        return {"login":u["login"],"workspace_id":u["workspace_id"],"workspace_name":u["workspace_name"],"role":u["role"],"csrf":u["csrf"],"demo":cfg.demo,"proposal_enabled":cfg.demo or cfg.allow_publish,"ai_enabled":cfg.demo or bool(cfg.ai_key and cfg.ai_allowed),"install_url":"https://github.com/apps/"+cfg.app_slug+"/installations/new" if cfg.app_slug else None}
    @app.get("/v1/available-repositories")
    def available(u=Depends(user)):
        if cfg.demo:return []
        items=[]
        for inst in gh.installations(token(u)):
            for x in gh.user_repos(token(u),inst["id"]):
                if x.get("permissions",{}).get("admin"):items.append({"installation_id":str(inst["id"]),"provider_id":str(x["id"]),"name":x["full_name"],"branch":x["default_branch"]})
        return items
    @app.post("/v1/repositories")
    def import_repo(body:ImportRepo,u=Depends(user)):
        if cfg.demo:raise HTTPException(409,"Demo repository already connected")
        if not body.installation_id.isdigit() or not body.provider_id.isdigit():raise HTTPException(422,"Invalid provider IDs")
        matches=[r for r in gh.user_repos(token(u),body.installation_id) if str(r["id"])==body.provider_id and r.get("permissions",{}).get("admin")]
        if not matches:raise HTTPException(404,"Repository not granted")
        x=matches[0];rid=uid()
        with db.tx(workspace=u["workspace_id"]) as c:
            c.execute("INSERT INTO repositories(id,workspace_id,installation_id,provider_id,name,branch,state,settings,created_at) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(installation_id,provider_id) DO NOTHING",(rid,u["workspace_id"],body.installation_id,body.provider_id,x["full_name"],x["default_branch"],"PAUSED",dump({"include":["README.md","docs/*"],"exclude":[],"max_lines":200}),now()))
            r=c.one("SELECT * FROM repositories WHERE workspace_id=? AND installation_id=? AND provider_id=?",(u["workspace_id"],body.installation_id,body.provider_id))
            if not r:raise HTTPException(409,"Repository already assigned")
            audit(c,u["workspace_id"],r["id"],u["login"],"repository.connected",r["id"])
        return public_repo(r)
    @app.get("/v1/repositories")
    def repositories(u=Depends(user)):return [public_repo(r) for r in repos_for(u)]
    @app.patch("/v1/repositories/{rid}")
    def settings(rid:str,body:Settings,u=Depends(user)):
        r=repo(u,rid)
        branch=body.branch or r["branch"]
        if r["state"]=="REVOKED":raise HTTPException(409,"Installation revoked; reconnect through GitHub")
        if not re.fullmatch(r"(?!freshdocs/)(?!.*\.\.)(?!.*//)[A-Za-z0-9][A-Za-z0-9._/-]{0,149}",branch) or branch.endswith(("/",".",".lock")):raise HTTPException(422,"Invalid monitored branch")
        if any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})",x) for x in body.reviewers):raise HTTPException(422,"Invalid GitHub reviewer name")
        if branch!=r["branch"] and not cfg.demo:
            if not gh.branch({**r,"branch":branch},gh.installation_token(r["installation_id"],r["provider_id"])):raise HTTPException(422,"Branch not found")
        if body.state not in ("ENABLED","PAUSED") or any(not isinstance(g,str) or len(g)>200 or ".." in g or g.startswith(("/",".")) or "\\" in g for g in body.include+body.exclude):raise HTTPException(422,"Invalid document settings")
        with db.tx(workspace=u["workspace_id"]) as c:
            n=c.execute("UPDATE repositories SET state=?,branch=?,settings=?,version=version+1 WHERE id=? AND workspace_id=? AND version=?",(body.state,branch,dump({"include":body.include,"exclude":body.exclude,"max_lines":body.max_lines,"reviewers":body.reviewers,"retention_days":body.retention_days}),rid,u["workspace_id"],body.version))
            if n.rowcount!=1:raise HTTPException(412,"Settings changed. Refresh.")
            if body.state=="PAUSED":c.execute("UPDATE jobs SET status='CANCELED',updated_at=? WHERE repo_id=? AND status='QUEUED'",(now(),rid))
            c.execute("UPDATE drafts SET status='STALE',updated_at=? WHERE repo_id=? AND status IN ('READY','PR_OPEN')",(now(),rid))
            nr=c.one("SELECT * FROM repositories WHERE id=?",(rid,))
            if body.state=="ENABLED":enqueue(c,nr,"INDEX","index:"+rid+":"+str(nr["version"]),{})
            audit(c,u["workspace_id"],rid,u["login"],"repository.settings",rid,body.state)
        return public_repo(nr)
    @app.post("/v1/repositories/{rid}/reindex")
    def reindex(rid:str,u=Depends(user)):
        r=repo(u,rid)
        if r["state"]!="ENABLED":raise HTTPException(409,"Enable repository first")
        with db.tx(workspace=u["workspace_id"]) as c:
            existing=c.one("SELECT id,status FROM jobs WHERE repo_id=? AND kind='INDEX' AND status IN ('QUEUED','RUNNING')",(rid,))
            return existing or enqueue(c,r,"INDEX","index:"+rid+":"+uid(),{})
    def scoped(u,table,limit=100,offset=0,status=None):
        ids=[r["id"] for r in repos_for(u)]
        if not ids:return []
        query="SELECT * FROM "+table+" WHERE workspace_id=? AND repo_id IN ("+",".join("?" for _ in ids)+")"
        args=[u["workspace_id"],*ids]
        if status and table in ("drafts","jobs"):query+=" AND status=?";args.append(status)
        return db.all(query+" ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",(*args,limit,offset),workspace=u["workspace_id"])
    @app.get("/v1/drafts")
    def drafts(limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0),status:str|None=None,u=Depends(user)):
        return [{k:v for k,v in d.items() if k!="revision"} for d in scoped(u,"drafts",limit,offset,status)]
    @app.get("/v1/drafts/{did}")
    def details(did:str,u=Depends(user)):return draft(u,did)[0]
    @app.get("/v1/jobs")
    def jobs(limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0),status:str|None=None,u=Depends(user)):return [{k:v for k,v in j.items() if k not in ("payload","lease_owner")} for j in scoped(u,"jobs",limit,offset,status)]
    @app.get("/v1/audit")
    def audits(limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0),u=Depends(user)):return scoped(u,"audit",limit,offset)
    @app.get("/v1/overview")
    def overview(u=Depends(user)):
        rs=repos_for(u);ids=[r["id"] for r in rs]
        counts={};jobs={};tokens=0;latency=[]
        if ids:
            scope="workspace_id=? AND repo_id IN ("+",".join("?" for _ in ids)+")";args=(u["workspace_id"],*ids)
            counts={i["status"]:i["n"] for i in db.all("SELECT status,COUNT(*) AS n FROM drafts WHERE "+scope+" GROUP BY status",args,workspace=u["workspace_id"])}
            jobs={(i["kind"],i["status"]):i["n"] for i in db.all("SELECT kind,status,COUNT(*) AS n FROM jobs WHERE "+scope+" GROUP BY kind,status",args,workspace=u["workspace_id"])}
            tokens=db.one("SELECT COALESCE(SUM(input_tokens+output_tokens),0) AS n FROM model_usage WHERE "+scope,args,workspace=u["workspace_id"])["n"]
            for d in db.all("SELECT created_at,updated_at FROM jobs WHERE "+scope+" AND kind='ANALYZE' AND status='SUCCEEDED' ORDER BY created_at DESC LIMIT 1000",args,workspace=u["workspace_id"]):
                latency.append((datetime.datetime.fromisoformat(d["updated_at"])-datetime.datetime.fromisoformat(d["created_at"])).total_seconds())
        latency.sort()
        return {"repositories":len(rs),"enabled":sum(r["state"]=="ENABLED" for r in rs),"indexed":sum(r["index_count"] or 0 for r in rs),"pending":counts.get("READY",0)+counts.get("PR_OPEN",0),"published":counts.get("PUBLISHED",0),"analyzed":jobs.get(("ANALYZE","SUCCEEDED"),0),"abstained":counts.get("ABSTAINED",0),"failed":sum(n for (k,s),n in jobs.items() if s=="FAILED"),"draft_outcomes":counts,"model_tokens":tokens,"analysis_latency_p90_seconds":round(latency[max(0,(9*len(latency)+9)//10-1)],2) if latency else None,"latency_sample":len(latency)}
    @app.post("/v1/drafts/{did}/feedback")
    def feedback(did:str,body:Feedback,u=Depends(user)):
        d,r=draft(u,did)
        if not body.consent or body.rating not in ("ACCURATE","INCORRECT","NOT_NEEDED"):raise HTTPException(422,"Explicit feedback consent and valid rating required")
        if SECRET.search(body.reason) or INJECTION.search(body.reason):raise HTTPException(422,"Feedback contains restricted content")
        with db.tx(workspace=u["workspace_id"]) as c:
            c.execute("INSERT INTO feedback VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(draft_id,actor) DO UPDATE SET rating=excluded.rating,reason=excluded.reason,created_at=excluded.created_at",(uid(),u["workspace_id"],did,r["id"],u["uid"],body.rating,body.reason,now()))
            audit(c,u["workspace_id"],r["id"],u["login"],"draft.feedback",did,body.rating,revision_hash=d.get("revision_hash"))
        return {"ok":True}
    @app.get("/v1/drafts/{did}/feedback")
    def get_feedback(did:str,u=Depends(user)):
        d,r=draft(u,did)
        return db.one("SELECT rating,reason,created_at FROM feedback WHERE workspace_id=? AND draft_id=? AND actor=?",(u["workspace_id"],did,u["uid"]),workspace=u["workspace_id"]) or {}
    @app.post("/v1/drafts/{did}/regenerate")
    def regenerate(did:str,u=Depends(user)):
        d,r=draft(u,did)
        if d["status"] not in ("STALE","REJECTED","ABSTAINED") or r["state"]!="ENABLED":raise HTTPException(409,"Draft not eligible for regeneration")
        if d["pr_number"] and d["status"]=="STALE" and not cfg.demo:raise HTTPException(409,"Close the existing GitHub PR and wait for reconciliation first")
        if d["pr_number"] and cfg.demo and d["status"]=="STALE":raise HTTPException(409,"Resolve the existing demo PR first")
        with db.tx(workspace=u["workspace_id"]) as c:
            return enqueue(c,r,"ANALYZE","regenerate:"+did+":"+str(r["version"]),{"pr":d["source_pr"],"sha":d["source_sha"]})
    @app.get("/v1/workspace/export")
    def export_workspace(u=Depends(user)):
        # Only currently entitled repositories; never export session tokens or provider secrets.
        rs=repos_for(u)
        return {"workspace":u["workspace_name"],"repositories":[public_repo(r) for r in rs],"drafts":scoped(u,"drafts",10000),"audit":scoped(u,"audit",10000),"feedback":scoped(u,"feedback",10000),"limit_per_collection":10000}
    @app.delete("/v1/workspace")
    def delete_workspace(body:DeleteWorkspace,u=Depends(user)):
        if body.confirmation!="DELETE WORKSPACE" or u["role"]!="owner" or cfg.demo:raise HTTPException(403,"Owner confirmation required; demo cannot be deleted")
        w=u["workspace_id"]
        with db.tx(workspace=u["workspace_id"]) as c:
            if db.pg:c.execute("SELECT id FROM workspaces WHERE id=? FOR UPDATE",(w,))
            if c.one("SELECT id FROM repositories WHERE workspace_id=? AND state='ENABLED'",(w,)):raise HTTPException(409,"Pause or revoke every repository first")
            if c.one("SELECT id FROM jobs WHERE workspace_id=? AND status='RUNNING'",(w,)):raise HTTPException(409,"Wait for active jobs to finish")
            if c.one("SELECT d.id FROM drafts d JOIN repositories r ON r.id=d.repo_id WHERE d.workspace_id=? AND d.pr_number IS NOT NULL AND d.status IN ('PR_OPEN','STALE') AND r.state<>'REVOKED'",(w,)):raise HTTPException(409,"Close or reconcile outstanding GitHub PRs first")
            c.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE workspace_id=?)",(w,))
            for table in ("feedback","model_usage","model_reservations","documents","audit","drafts","jobs","repositories","users"):c.execute("DELETE FROM "+table+" WHERE workspace_id=?",(w,))
            c.execute("DELETE FROM workspaces WHERE id=?",(w,))
        response=JSONResponse({"ok":True,"message":"Live workspace data deleted. External GitHub artifacts and backups have separate retention."});response.delete_cookie("fd_session");return response
    @app.post("/v1/drafts/{did}/propose")
    def propose(did:str,u=Depends(user)):
        d,r=draft(u,did)
        if d["status"]!="READY" or r["state"]!="ENABLED":raise HTTPException(409,"Draft is not ready")
        if not cfg.demo and not cfg.allow_publish:raise HTTPException(409,"Live proposals are disabled")
        with db.tx(workspace=u["workspace_id"]) as c:return enqueue(c,r,"PUBLISH","publish:"+did,{"draft_id":did})
    @app.post("/v1/drafts/{did}/reject")
    def reject(did:str,u=Depends(user)):
        d,r=draft(u,did)
        if d["status"]!="READY":raise HTTPException(409,"Close an open PR in GitHub instead")
        with db.tx(workspace=u["workspace_id"]) as c:
            if c.one("SELECT id FROM jobs WHERE repo_id=? AND kind='PUBLISH' AND status IN ('QUEUED','RUNNING') AND dedup_key=?",(r["id"],"publish:"+did)):raise HTTPException(409,"Proposal is processing")
            c.execute("UPDATE drafts SET status='REJECTED',updated_at=? WHERE id=? AND status='READY'",(now(),did));audit(c,u["workspace_id"],r["id"],u["login"],"draft.rejected",did)
        return {"ok":True}
    @app.post("/v1/jobs/{jid}/retry")
    def retry(jid:str,u=Depends(user)):
        j=db.one("SELECT * FROM jobs WHERE workspace_id=? AND id=?",(u["workspace_id"],jid),workspace=u["workspace_id"])
        if not j:raise HTTPException(404)
        r=repo(u,j["repo_id"])
        if j["status"]!="FAILED" or r["state"]!="ENABLED":raise HTTPException(409,"Job not retryable")
        with db.tx(workspace=u["workspace_id"]) as c:
            c.execute("UPDATE jobs SET status='QUEUED',attempts=0,error=NULL,available_at=?,updated_at=? WHERE id=? AND status='FAILED'",(now(),now(),jid));audit(c,u["workspace_id"],r["id"],u["login"],"job.retry",jid)
        return {"ok":True}
    @app.post("/v1/demo/event")
    def demo_event(body:DemoEvent,u=Depends(user)):
        if not cfg.demo:raise HTTPException(404)
        r=repo(u,demo.DEMO_REPO)
        if r["state"]!="ENABLED":raise HTTPException(409,"Enable demo repository")
        n=secrets.randbelow(900000)+100
        n=n-(n%2)+(1 if body.kind=="api" else 0)
        with db.tx(workspace=u["workspace_id"]) as c:return enqueue(c,r,"ANALYZE","demo:"+str(n),{"pr":n,"sha":demo.ORIGIN})
    @app.post("/v1/demo/drafts/{did}/review")
    def demo_review(did:str,body:DemoReview,u=Depends(user)):
        if not cfg.demo:raise HTTPException(404)
        d,r=draft(u,did)
        if d["status"]!="PR_OPEN":raise HTTPException(409,"Open a demo PR first")
        if body.action=="approve":status="PR_OPEN";review="APPROVED"
        elif body.action=="merge" and d["review_state"]=="APPROVED":status="PUBLISHED";review="APPROVED"
        elif body.action=="close":status="REJECTED";review="CLOSED"
        else:raise HTTPException(409,"Human approval required before simulated merge")
        with db.tx(workspace=u["workspace_id"]) as c:
            c.execute("UPDATE drafts SET status=?,review_state=?,updated_at=? WHERE id=?",(status,review,now(),did));audit(c,u["workspace_id"],r["id"],u["login"],"demo."+body.action,did,"Simulated GitHub; no external write")
        return {"status":status,"review_state":review}
    @app.post("/webhooks/github",status_code=202)
    async def webhook(request:Request):
        if cfg.demo:raise HTTPException(404)
        chunks=[]; size=0
        async for chunk in request.stream():
            size+=len(chunk)
            if size>2_000_000:raise HTTPException(413)
            chunks.append(chunk)
        raw=b"".join(chunks)
        if not signature_valid(raw,request.headers.get("X-Hub-Signature-256"),cfg.webhook):raise HTTPException(401,"Invalid signature")
        delivery=request.headers.get("X-GitHub-Delivery","");typ=request.headers.get("X-GitHub-Event","")
        if not delivery or len(delivery)>100:raise HTTPException(400,"Missing delivery ID")
        try:p=json.loads(raw);inst=str(p.get("installation",{}).get("id",""));pid=str(p.get("repository",{}).get("id",""))
        except Exception:raise HTTPException(400,"Malformed webhook")
        with db.tx() as c:
            inserted=c.execute("INSERT INTO deliveries VALUES(?,?) ON CONFLICT(delivery_id) DO NOTHING",(delivery,now()))
            if not inserted.rowcount:return {"status":"duplicate"}
            if typ in ("installation","installation_repositories"):
                ids=[str(x["id"]) for x in p.get("repositories_removed",[])];action=p.get("action")
                rows=c.all("SELECT * FROM repositories WHERE installation_id=?",(inst,))
                for r in rows:
                    if action in ("deleted","suspend") or r["provider_id"] in ids:
                        c.execute("UPDATE repositories SET state='REVOKED',version=version+1 WHERE id=?",(r["id"],));c.execute("UPDATE jobs SET status='CANCELED',updated_at=? WHERE repo_id=? AND status='QUEUED'",(now(),r["id"]));c.execute("DELETE FROM documents WHERE repo_id=?",(r["id"],));c.execute("UPDATE drafts SET revision=?,status=CASE WHEN status IN ('READY','PR_OPEN') THEN 'STALE' ELSE status END,updated_at=? WHERE repo_id=?",(dump({"changes":[],"evidence":[],"checks":[],"model":"revoked"}),now(),r["id"]));c.execute("DELETE FROM feedback WHERE repo_id=?",(r["id"],));audit(c,r["workspace_id"],r["id"],"github","repository.revoked",r["id"])
                return {"status":"recorded"}
            r=c.one("SELECT * FROM repositories WHERE installation_id=? AND provider_id=?",(inst,pid))
            if not r or r["state"]=="REVOKED":return {"status":"ignored"}
            if typ not in ("pull_request","pull_request_review"):return {"status":"ignored"}
            pr=p.get("pull_request") or {};n=pr.get("number");head=pr.get("head",{}).get("ref","")
            if not isinstance(n,int):return {"status":"ignored"}
            d=c.one("SELECT id FROM drafts WHERE repo_id=? AND pr_number=?",(r["id"],n))
            if d:
                enqueue(c,r,"RECONCILE","reconcile:"+delivery,{"draft_id":d["id"]});return {"status":"queued"}
            if r["state"]!="ENABLED" or typ!="pull_request" or p.get("action")!="closed" or not pr.get("merged") or pr.get("base",{}).get("ref")!=r["branch"] or head.startswith("freshdocs/") or pr.get("user",{}).get("type")=="Bot":return {"status":"ignored"}
            sha=pr.get("merge_commit_sha")
            if not validate_sha(sha):return {"status":"ignored"}
            day=now()[:10]+"%"
            count=c.one("SELECT COUNT(*) AS n FROM jobs WHERE workspace_id=? AND kind='ANALYZE' AND created_at LIKE ?",(r["workspace_id"],day))["n"]
            if count>=cfg.max_events:
                audit(c,r["workspace_id"],r["id"],"github","event.budget_limit",delivery);return {"status":"rate_limited"}
            j=enqueue(c,r,"ANALYZE","merge:"+r["id"]+":"+str(n)+":"+sha,{"pr":n,"sha":sha});return {"status":"queued","job_id":j["id"]}
    return app
