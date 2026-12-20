"""GitHub REST adapter. Deliberately has no merge or default-branch write API."""
import base64, hashlib, hmac, re, time
from urllib.parse import quote
import httpx, jwt

class ProviderError(Exception):
    def __init__(self,code,retry=False): self.code=code; self.retry=retry; super().__init__(code)
def signature_valid(raw,signature,secret):
    return bool(secret and signature and hmac.compare_digest("sha256="+hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest(),signature))
def q(x): return quote(str(x),safe="")
def pathq(x): return quote(x,safe="/")
def validate_sha(x): return bool(re.fullmatch(r"[a-fA-F0-9]{40}",str(x)))
class GitHub:
    def __init__(self,cfg): self.cfg=cfg
    def request(self,method,path,token,body=None,params=None,allow=()):
        try:
            with httpx.Client(timeout=30,follow_redirects=False) as c:
                r=c.request(method,"https://api.github.com"+path,headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"},json=body,params=params)
        except httpx.RequestError: raise ProviderError("PROVIDER_UNAVAILABLE",True)
        if r.status_code in allow: return None
        if r.status_code>=300:
            raise ProviderError("GITHUB_"+str(r.status_code),r.status_code in (429,500,502,503,504) or (r.status_code==403 and r.headers.get("X-RateLimit-Remaining")=="0"))
        return r.json() if r.content else {}
    def app_token(self):
        if not self.cfg.app_id or not self.cfg.key: raise ProviderError("GITHUB_APP_NOT_CONFIGURED")
        return jwt.encode({"iat":int(time.time())-30,"exp":int(time.time())+540,"iss":self.cfg.app_id},self.cfg.key,algorithm="RS256")
    def installation_token(self,install,repo_id=None,write=False,repo_name=None):
        perms={"contents":"write" if write else "read","pull_requests":"write" if write else "read","metadata":"read","administration":"read"}
        body={"permissions":perms}
        if repo_id: body["repository_ids"]=[int(repo_id)]
        elif repo_name:body["repositories"]=[repo_name]
        return self.request("POST",f"/app/installations/{q(install)}/access_tokens",self.app_token(),body)["token"]
    def user(self,token): return self.request("GET","/user",token)
    def installations(self,token):
        result=[]
        for page in range(1,11):
            chunk=self.request("GET","/user/installations",token,params={"per_page":100,"page":page})["installations"];result+=chunk
            if len(chunk)<100:return result
        raise ProviderError("INSTALLATION_LIMIT")
    def user_repos(self,token,install):
        result=[]
        for page in range(1,11):
            chunk=self.request("GET",f"/user/installations/{q(install)}/repositories",token,params={"per_page":100,"page":page})["repositories"];result+=chunk
            if len(chunk)<100:return result
        raise ProviderError("REPO_LIMIT")
    def base(self,repo): return "/repos/"+"/".join(q(p) for p in repo["name"].split("/"))
    def branch(self,repo,token):
        return self.request("GET",self.base(repo)+"/branches/"+q(repo["branch"]),token)
    def pr(self,repo,token,n): return self.request("GET",self.base(repo)+f"/pulls/{int(n)}",token)
    def files(self,repo,token,n):
        allfiles=[]
        for page in range(1,6):
            data=self.request("GET",self.base(repo)+f"/pulls/{int(n)}/files",token,params={"per_page":100,"page":page});allfiles+=data
            if len(data)<100: return allfiles
        raise ProviderError("DIFF_LIMIT")
    def tree(self,repo,token,sha):
        commit=self.request("GET",self.base(repo)+"/git/commits/"+q(sha),token)
        data=self.request("GET",self.base(repo)+"/git/trees/"+q(commit["tree"]["sha"]),token,params={"recursive":"1"})
        if data.get("truncated"):raise ProviderError("INDEX_TRUNCATED")
        return data["tree"]
    def content(self,repo,token,path,sha):
        data=self.request("GET",self.base(repo)+"/contents/"+pathq(path),token,params={"ref":sha})
        if not isinstance(data,dict) or data.get("type")!="file" or data.get("encoding")!="base64" or data.get("size",0)>1000000: raise ProviderError("UNSUPPORTED_DOCUMENT")
        return base64.b64decode(data["content"]).decode("utf-8")
    def protected(self,repo,token):
        # Fail closed for absent/unreadable classic protection or explicit bypass allowances.
        b=self.branch(repo,token)
        if not b.get("protected"):return False
        p=self.request("GET",self.base(repo)+"/branches/"+q(repo["branch"])+"/protection",token,allow=(404,403))
        if not p:return False
        rr=p.get("required_pull_request_reviews") or {}; bypass=rr.get("bypass_pull_request_allowances") or {}
        return bool(rr.get("required_approving_review_count",0)>=1 and rr.get("dismiss_stale_reviews") and (p.get("enforce_admins") or {}).get("enabled") and not any(bypass.get(x) for x in ("users","teams","apps")) and not (p.get("allow_force_pushes") or {}).get("enabled"))
    def propose(self,repo,token,draft,changes):
        base=self.base(repo); branch="freshdocs/"+draft["id"].replace("-","")
        if branch==repo["branch"] or not branch.startswith("freshdocs/"):raise ProviderError("UNSAFE_BRANCH")
        desired=draft["base_sha"]; current=self.branch(repo,token)["commit"]["sha"]
        # If existing branch, validate before reusing; never force-update.
        existing=self.request("GET",base+"/git/ref/heads/"+pathq(branch),token,allow=(404,))
        if existing:
            head=existing["object"]["sha"]
            check=self.request("GET",base+"/git/commits/"+q(head),token)
            if [p["sha"] for p in check.get("parents",[])] != [desired]:raise ProviderError("EXISTING_BRANCH_CONFLICT")
            compare=self.request("GET",base+"/compare/"+q(desired)+"..."+q(head),token)
            if {f["filename"] for f in compare.get("files",[])}!={v["path"] for v in changes}:raise ProviderError("EXISTING_BRANCH_CONFLICT")
            for v in changes:
                if self.content(repo,token,v["path"],head)!=v["after"]:raise ProviderError("EXISTING_BRANCH_CONFLICT")
        else:
            if current!=desired:raise ProviderError("STALE_BASE")
            commit=self.request("GET",base+"/git/commits/"+q(desired),token)
            entries=[]
            for v in changes:
                blob=self.request("POST",base+"/git/blobs",token,{"content":base64.b64encode(v["after"].encode()).decode(),"encoding":"base64"})
                entries.append({"path":v["path"],"mode":"100644","type":"blob","sha":blob["sha"]})
            tree=self.request("POST",base+"/git/trees",token,{"base_tree":commit["tree"]["sha"],"tree":entries})
            commit=self.request("POST",base+"/git/commits",token,{"message":"docs: FreshDocs proposal "+draft["id"],"tree":tree["sha"],"parents":[desired]})
            head=commit["sha"]
            if self.branch(repo,token)["commit"]["sha"]!=desired:raise ProviderError("STALE_BASE")
            self.request("POST",base+"/git/refs",token,{"ref":"refs/heads/"+branch,"sha":head})
        prs=self.request("GET",base+"/pulls",token,params={"head":repo["name"].split("/")[0]+":"+branch,"state":"all"})
        if prs:
            pr=prs[0]
            if pr.get("head",{}).get("sha")!=head or pr.get("base",{}).get("ref")!=repo["branch"]:raise ProviderError("EXISTING_PR_CONFLICT")
        else:
            if self.branch(repo,token)["commit"]["sha"]!=desired:raise ProviderError("STALE_BASE")
            body="FreshDocs proposes a documentation-only update. Human review and merge required.\n\nSource PR: #"+str(draft["source_pr"])+"\nSource commit: "+draft["source_sha"]+"\n\n"+draft["summary"]+"\n\nEvidence:\n"
            for ev in draft["revision"]["evidence"]:body+="- "+ev["id"]+": "+ev["path"]+" ("+ev["sha"]+")\n"
            pr=self.request("POST",base+"/pulls",token,{"title":"docs: "+draft["title"][:100],"body":body,"head":branch,"base":repo["branch"]})
        return {"number":pr["number"],"url":pr["html_url"],"head_sha":head}
    def reviews(self,repo,token,n):
        allreviews=[]
        for page in range(1,11):
            chunk=self.request("GET",self.base(repo)+f"/pulls/{int(n)}/reviews",token,params={"per_page":100,"page":page});allreviews+=chunk
            if len(chunk)<100:return allreviews
        raise ProviderError("REVIEW_LIMIT")

    def request_reviewers(self,repo,token,n,reviewers):
        return self.request("POST",self.base(repo)+f"/pulls/{int(n)}/requested_reviewers",token,{"reviewers":reviewers})
