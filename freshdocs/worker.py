import datetime, time, threading, uuid
from .db import now,uid,dump,load,audit,enqueue
from .engine import allowed,sha,headings,evidence_catalog,rank,generate,validate,verify_claims,SECRET,INJECTION
from .github import GitHub,ProviderError,validate_sha
from . import demo
class Worker:
    def __init__(self,db,cfg,github=None): self.db=db;self.cfg=cfg;self.gh=github or GitHub(cfg)
    def claim(self):
        # One job per repo; row locks in PostgreSQL; SQLite BEGIN IMMEDIATE.
        with self.db.tx() as c:
            cutoff=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(minutes=30)).isoformat()
            c.execute("UPDATE jobs SET status='QUEUED',lease_at=NULL,lease_owner=NULL WHERE status='RUNNING' AND lease_at<?",(cutoff,))
            sql="SELECT j.* FROM jobs j WHERE j.status='QUEUED' AND j.available_at<=? AND NOT EXISTS(SELECT 1 FROM jobs k WHERE k.repo_id=j.repo_id AND k.status='RUNNING') ORDER BY j.created_at LIMIT 1"
            if self.db.pg:sql+=" FOR UPDATE SKIP LOCKED"
            j=c.one(sql,(now(),))
            if not j:return None
            if self.db.pg:
                c.execute("SELECT id FROM repositories WHERE id=? FOR UPDATE",(j["repo_id"],))
                if c.one("SELECT id FROM jobs WHERE repo_id=? AND status='RUNNING'",(j["repo_id"],)):return None
            owner=uid();c.execute("UPDATE jobs SET status='RUNNING',attempts=attempts+1,lease_at=?,lease_owner=?,started_at=COALESCE(started_at,?),updated_at=? WHERE id=?",(now(),owner,now(),now(),j["id"]))
            j["attempts"]+=1;j["lease_owner"]=owner;return j
    def run_one(self):
        j=self.claim()
        if not j:return False
        stop=threading.Event()
        def heartbeat():
            while not stop.wait(15):
                try:
                    with self.db.tx() as c:c.execute("UPDATE jobs SET lease_at=? WHERE id=? AND status='RUNNING' AND lease_owner=?",(now(),j["id"],j["lease_owner"]))
                except Exception:pass
        heartbeat_thread=threading.Thread(target=heartbeat,daemon=True);heartbeat_thread.start()
        self.active_job=j
        try:
            repo=self.db.one("SELECT * FROM repositories WHERE id=? AND workspace_id=?",(j["repo_id"],j["workspace_id"]))
            if not repo or (repo["state"]!="ENABLED" and not (repo["state"]=="PAUSED" and j["kind"]=="RECONCILE")):raise ProviderError("REPOSITORY_NOT_ENABLED")
            payload=load(j["payload"])
            if j["kind"]=="INDEX":self.index(repo,for_analysis=False)
            elif j["kind"]=="ANALYZE": self.analyze(repo,j,payload)
            elif j["kind"]=="PUBLISH":self.publish(repo,payload["draft_id"])
            elif j["kind"]=="RECONCILE":self.reconcile(repo,payload["draft_id"])
            else:raise ProviderError("UNKNOWN_JOB")
            self.finish(j,"SUCCEEDED")
        except ProviderError as e:
            if e.retry and j["attempts"]<5:
                available=(datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(seconds=30*2**(j["attempts"]-1))).isoformat()
                with self.db.tx() as c:c.execute("UPDATE jobs SET status='QUEUED',error=?,available_at=?,lease_at=NULL,lease_owner=NULL,updated_at=? WHERE id=? AND lease_owner=?",(e.code,available,now(),j["id"],j["lease_owner"]))
            else:self.finish(j,"FAILED",e.code)
        except Exception:
            self.finish(j,"FAILED","INTERNAL_PROCESSING_ERROR")
        finally:
            stop.set();heartbeat_thread.join(timeout=1);self.active_job=None
        return True
    def finish(self,j,status,error=None):
        with self.db.tx() as c:
            changed=c.execute("UPDATE jobs SET status=?,error=?,lease_at=NULL,lease_owner=NULL,updated_at=? WHERE id=? AND lease_owner=?",(status,error,now(),j["id"],j["lease_owner"]))
            if changed.rowcount:audit(c,j["workspace_id"],j["repo_id"],"worker","job."+status.lower(),j["id"],error or j["kind"],j["id"])
    def enabled(self,repo):
        j=getattr(self,"active_job",None)
        if j and not self.db.one("SELECT id FROM jobs WHERE id=? AND status='RUNNING' AND lease_owner=?",(j["id"],j["lease_owner"])):raise ProviderError("LEASE_LOST")
        current=self.db.one("SELECT * FROM repositories WHERE id=? AND workspace_id=?",(repo["id"],repo["workspace_id"]))
        if not current or current["state"]!="ENABLED" or current["version"]!=repo["version"]:raise ProviderError("REPOSITORY_CHANGED")
    def index(self,repo,for_analysis=True):
        settings=load(repo["settings"]); documents=[];meta=[]
        if self.cfg.demo:base=demo.BASE;documents=[{"path":"docs/payments.md","text":demo.DOC}]
        else:
            token=self.gh.installation_token(repo["installation_id"],repo["provider_id"])
            base=self.gh.branch(repo,token)["commit"]["sha"]
            if not validate_sha(base):raise ProviderError("INVALID_COMMIT")
            tree=self.gh.tree(repo,token,base)
            paths=[v for v in tree if v["type"]=="blob" and v.get("mode")=="100644" and allowed(v["path"],settings)]
            if len(paths)>1000:raise ProviderError("INDEX_LIMIT")
            total=0
            previous={d["path"]:d for d in self.db.all("SELECT * FROM documents WHERE repo_id=? AND workspace_id=?",(repo["id"],repo["workspace_id"]))}
            for node in paths:
                path=node["path"];blob=node.get("sha")
                self.enabled(repo)
                old=previous.get(path)
                if not for_analysis and blob and old and old.get("blob_sha")==blob:
                    meta.append({"path":path,"hash":old["hash"],"headings":old["headings"],"blob_sha":blob});continue
                text=self.gh.content(repo,token,path,base);total+=len(text)
                if total>2_000_000:raise ProviderError("INDEX_BYTES_LIMIT")
                if SECRET.search(text) or INJECTION.search(text):continue
                documents.append({"path":path,"text":text,"blob_sha":blob})
        documents=[d for d in documents if allowed(d["path"],settings)]
        self.enabled(repo)
        with self.db.tx() as c:
            if self.db.pg:c.execute("SELECT id FROM repositories WHERE id=? FOR UPDATE",(repo["id"],))
            current=c.one("SELECT state,version FROM repositories WHERE id=?",(repo["id"],))
            if not current or current["state"]!="ENABLED" or current["version"]!=repo["version"]:raise ProviderError("REPOSITORY_CHANGED")
            c.execute("DELETE FROM documents WHERE repo_id=? AND workspace_id=?",(repo["id"],repo["workspace_id"]))
            meta.extend({"path":d["path"],"hash":sha(d["text"]),"headings":dump(headings(d["text"])),"blob_sha":d.get("blob_sha")} for d in documents)
            for d in meta:c.execute("INSERT INTO documents(repo_id,workspace_id,sha,path,hash,headings,blob_sha) VALUES(?,?,?,?,?,?,?)",(repo["id"],repo["workspace_id"],base,d["path"],d["hash"],d["headings"],d["blob_sha"]))
            c.execute("UPDATE repositories SET index_sha=?,index_count=? WHERE id=? AND workspace_id=? AND version=?",(base,len(meta),repo["id"],repo["workspace_id"],repo["version"]))
            c.execute("UPDATE drafts SET status='STALE',updated_at=? WHERE repo_id=? AND base_sha<>? AND status IN ('READY','PR_OPEN')",(now(),repo["id"],base))
        return base,documents
    def analyze(self,repo,j,p):
        existing=self.db.one("SELECT id,status FROM drafts WHERE job_id=?",(j["id"],))
        if existing:return
        n=int(p["pr"]);source=p["sha"]
        if self.cfg.demo:files=demo.fixture(n)
        else:
            token=self.gh.installation_token(repo["installation_id"],repo["provider_id"]);pr=self.gh.pr(repo,token,n)
            if not pr.get("merged") or pr["merge_commit_sha"]!=source or pr["base"]["ref"]!=repo["branch"]:raise ProviderError("SOURCE_NOT_ELIGIBLE")
            files=self.gh.files(repo,token,n)
            if len(files)!=pr.get("changed_files"):raise ProviderError("INCOMPLETE_DIFF")
        base,docs=self.index(repo)
        output={"title":"Analysis abstained","reason":"Insufficient evidence","confidence":0}
        ev=[];changes=[];status="ABSTAINED"
        try:
            ev=evidence_catalog(files,source);candidates=rank(docs,ev)
            if not self.cfg.demo:
                for e in ev:e["source_pr"]=n;e["base_sha"]=(pr.get("base") or {}).get("sha");e["head_sha"]=(pr.get("head") or {}).get("sha")
            reservation=None
            if candidates and ev and not self.cfg.demo and self.cfg.ai_key and self.cfg.ai_allowed:
                reservation=self.reserve_model(repo,j)
            output=generate(self.cfg,candidates,ev,self.cfg.demo)
            if reservation and isinstance(output.get("_usage"),dict):
                usage=output["_usage"]
                with self.db.tx() as c:
                    c.execute("INSERT INTO model_usage VALUES(?,?,?,?,?,?,?,?)",(reservation,repo["workspace_id"],repo["id"],j["id"],"generation",max(0,usage["input_tokens"]),max(0,usage["output_tokens"]),now()))
                    c.execute("UPDATE model_reservations SET reserved_tokens=? WHERE id=?",(max(0,usage["input_tokens"]+usage["output_tokens"]),reservation))
            changes=validate(output,candidates,ev,load(repo["settings"]))
            if changes and not self.cfg.demo and self.cfg.ai_key and self.cfg.ai_allowed:
                # Cross-check changed line evidence against the actual immutable merge snapshot.
                bypath={f["filename"]:f for f in files}
                for e in ev:
                    if e["id"] not in {i for d in changes for i in d["evidence_ids"]}:continue
                    if bypath[e["path"]].get("status") not in ("added","modified","renamed"):raise ProviderError("UNVERIFIABLE_SOURCE_FILE")
                    merged_text=self.gh.content(repo,token,e["path"],source)
                    if SECRET.search(merged_text):raise ProviderError("SOURCE_SECRET")
                    for line in (line[1:] for line in e["patch"].splitlines() if line.startswith("+") and not line.startswith("+++")):
                        if line.strip() and line.strip() not in merged_text:raise ProviderError("SOURCE_ANCHOR_MISMATCH")
                check_reservation=self.reserve_model(repo,j)
                supported,usage=verify_claims(self.cfg,changes,ev)
                if usage:
                    with self.db.tx() as c:
                        c.execute("INSERT INTO model_usage VALUES(?,?,?,?,?,?,?,?)",(check_reservation,repo["workspace_id"],repo["id"],j["id"],"verification",max(0,usage["input_tokens"]),max(0,usage["output_tokens"]),now()))
                        c.execute("UPDATE model_reservations SET reserved_tokens=? WHERE id=?",(max(0,usage["input_tokens"]+usage["output_tokens"]),check_reservation))
                if not supported:raise ProviderError("UNSUPPORTED_CLAIMS")
            status="READY" if changes else ("NO_CHANGE" if output.get("decision")=="NO_CHANGE" else "ABSTAINED")
        except ProviderError as e:
            if e.retry:raise
            output={"title":"Analysis abstained","reason":e.code,"confidence":0};changes=[]
        self.enabled(repo)
        rev={"changes":changes,"evidence":[e for e in ev if any(e["id"] in a["evidence_ids"] for a in changes)],"checks":["Allowed Markdown path","Exact unique replacement","Evidence IDs resolved","Secret and size checks"] if changes else [],"model":"deterministic-demo" if self.cfg.demo else self.cfg.ai_model,"prompt_version":"v1","settings_version":repo["version"]}
        if changes and not self.cfg.demo and self.cfg.ai_key and self.cfg.ai_allowed:rev["checks"]+=["Merged source line anchors checked","Independent model claim review passed (not proof of accuracy)"]
        # Never trust prose from model for PR titles or summary; use safe bounded claim.
        title="Documentation update for #"+str(n) if changes else str(output.get("title","No change"))[:120]
        summary="Proposed documentation changes based on merged PR #"+str(n) if changes else str(output.get("reason","No impact"))[:250]
        if SECRET.search(title+" "+summary):title="Analysis withheld";summary="Sensitive output withheld"
        d=uid();t=now()
        with self.db.tx() as c:
            if self.db.pg:c.execute("SELECT id FROM repositories WHERE id=? FOR UPDATE",(repo["id"],))
            current=c.one("SELECT state,version FROM repositories WHERE id=?",(repo["id"],))
            if not current or current["state"]!="ENABLED" or current["version"]!=repo["version"]:raise ProviderError("REPOSITORY_CHANGED")
            c.execute("INSERT INTO drafts(id,workspace_id,repo_id,job_id,source_pr,source_sha,base_sha,status,title,summary,risk,confidence,revision,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(d,repo["workspace_id"],repo["id"],j["id"],n,source,base,status,title,summary,"MEDIUM" if changes else "LOW",float(output.get("confidence",0)) if isinstance(output.get("confidence"),(int,float)) else 0,dump(rev),t,t))
            c.execute("UPDATE drafts SET revision_hash=? WHERE id=?",(sha(dump(rev)),d))
            audit(c,repo["workspace_id"],repo["id"],"worker","draft."+status.lower(),d,summary,j["id"],sha(dump(rev)))
            if status=="READY" and self.cfg.allow_publish and not self.cfg.demo:
                enqueue(c,repo,"PUBLISH","publish:"+d,{"draft_id":d})
    def reserve_model(self,repo,j):
        # Bound spending even after crash or ambiguous timeout. Reserve conservative
        # maximum for a bounded 100k-character request; settle only on reported usage.
        with self.db.tx() as c:
            if self.db.pg:c.execute("SELECT id FROM workspaces WHERE id=? FOR UPDATE",(repo["workspace_id"],))
            count=c.one("SELECT COUNT(*) AS n FROM model_reservations WHERE job_id=?",(j["id"],))["n"]
            total=c.one("SELECT COALESCE(SUM(reserved_tokens),0) AS n FROM model_reservations WHERE workspace_id=? AND created_at LIKE ?",(repo["workspace_id"],now()[:10]+"%"))["n"]
            if count>=self.cfg.model_call_ceiling or total+120000>self.cfg.daily_model_tokens:raise ProviderError("MODEL_BUDGET_LIMIT")
            rid=uid();c.execute("INSERT INTO model_reservations VALUES(?,?,?,?,?,?)",(rid,repo["workspace_id"],repo["id"],j["id"],120000,now()));return rid
    def get_draft(self,repo,d):
        item=self.db.one("SELECT * FROM drafts WHERE id=? AND workspace_id=? AND repo_id=?",(d,repo["workspace_id"],repo["id"]))
        if not item:raise ProviderError("DRAFT_NOT_FOUND")
        item["revision"]=load(item["revision"]);return item
    def publish(self,repo,d):
        item=self.get_draft(repo,d)
        if item["status"]=="PR_OPEN":return
        if item["status"]!="READY":raise ProviderError("DRAFT_NOT_READY")
        if item.get("revision_hash") and sha(dump(item["revision"]))!=item["revision_hash"]:raise ProviderError("REVISION_HASH_MISMATCH")
        if item["revision"]["settings_version"]!=repo["version"]:raise ProviderError("STALE_SETTINGS")
        for a in item["revision"]["changes"]:
            if not allowed(a["path"],load(repo["settings"])) or sha(a["before"])!=a["base_hash"]:raise ProviderError("INVALID_REVISION")
        self.enabled(repo)
        if self.cfg.demo:result={"number":item["source_pr"]+1000,"url":None,"head_sha":"c"*40}
        else:
            if not self.cfg.allow_publish:raise ProviderError("GITHUB_PROPOSALS_DISABLED")
            token=self.gh.installation_token(repo["installation_id"],repo["provider_id"],write=True)
            if not self.gh.protected(repo,token):raise ProviderError("HUMAN_REVIEW_POLICY_UNVERIFIED")
            self.enabled(repo)
            if self.get_draft(repo,d)["status"]!="READY":raise ProviderError("DRAFT_NOT_READY")
            try:result=self.gh.propose(repo,token,item,item["revision"]["changes"])
            except ProviderError as e:
                if e.code in ("STALE_BASE","EXISTING_BRANCH_CONFLICT","EXISTING_PR_CONFLICT"):
                    with self.db.tx() as c:c.execute("UPDATE drafts SET status='STALE',updated_at=? WHERE id=?",(now(),d))
                raise
        with self.db.tx() as c:
            c.execute("UPDATE drafts SET status='PR_OPEN',pr_number=?,pr_url=?,head_sha=?,review_state='PENDING',updated_at=? WHERE id=?",(result["number"],result["url"],result["head_sha"],now(),d))
            audit(c,repo["workspace_id"],repo["id"],"worker","draft.pr_open",d,"Review required; no automatic merge",(getattr(self,"active_job",None) or {}).get("id"),item.get("revision_hash"))
        reviewers=load(repo["settings"]).get("reviewers",[])
        if reviewers and not self.cfg.demo:
            try:
                self.enabled(repo);self.gh.request_reviewers(repo,token,result["number"],reviewers)
            except ProviderError as e:
                with self.db.tx() as c:audit(c,repo["workspace_id"],repo["id"],"worker","reviewer.routing_failed",d,e.code)
    def reconcile(self,repo,d):
        item=self.get_draft(repo,d)
        if item["status"] not in ("PR_OPEN","STALE"):return
        if self.cfg.demo:return
        token=self.gh.installation_token(repo["installation_id"],repo["provider_id"])
        pr=self.gh.pr(repo,token,item["pr_number"]); head=pr["head"]["sha"]; status=item["status"]; review="PENDING"
        latest={}
        for r in self.gh.reviews(repo,token,item["pr_number"]):
            if r.get("commit_id")==head and r.get("user",{}).get("type")=="User" and r.get("state") in ("APPROVED","CHANGES_REQUESTED","DISMISSED"):
                latest[r["user"]["id"]]=r["state"]
        if "CHANGES_REQUESTED" in latest.values():review="CHANGES_REQUESTED"
        elif "APPROVED" in latest.values():review="APPROVED"
        if pr.get("merged"):
            verified=bool(item["revision"].get("changes")) and head==item["head_sha"] and review=="APPROVED" and (pr.get("merged_by") or {}).get("type")=="User"
            if verified:
                for a in item["revision"]["changes"]:
                    if self.gh.content(repo,token,a["path"],pr["merge_commit_sha"])!=a["after"]:verified=False;break
            status="PUBLISHED" if verified else "PUBLISHED_UNVERIFIED"
        elif pr.get("state")=="closed":status="REJECTED"
        elif head!=item["head_sha"] or self.gh.branch(repo,token)["commit"]["sha"]!=item["base_sha"]:status="STALE"
        with self.db.tx() as c:
            c.execute("UPDATE drafts SET status=?,review_state=?,updated_at=? WHERE id=?",(status,review,now(),d))
            audit(c,repo["workspace_id"],repo["id"],"worker","draft.reconciled",d,status+" / "+review)
    def reconcile_tick(self):
        if self.cfg.demo:return
        bucket=int(time.time()//300)
        with self.db.tx() as c:
            for r in c.all("SELECT * FROM repositories WHERE state IN ('ENABLED','PAUSED')"):
                for d in c.all("SELECT id FROM drafts WHERE repo_id=? AND status IN ('PR_OPEN','STALE') AND pr_number IS NOT NULL",(r["id"],)):
                    enqueue(c,r,"RECONCILE",f"poll:{d['id']}:{bucket}",{"draft_id":d["id"]})
    def loop(self,stop):
        tick=0
        while not stop.is_set():
            if time.monotonic()-tick>60:
                try:self.reconcile_tick()
                except Exception:pass
                tick=time.monotonic()
            try:worked=self.run_one()
            except Exception:worked=False
            stop.wait(.1 if worked else 1)
