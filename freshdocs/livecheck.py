"""Credentialed preflight. Read-only GitHub; optionally two billable synthetic model calls.
Never creates, approves or merges a PR. Pass --model-test only after configuring billing.
"""
import argparse, json, sys
from .config import Config
from .github import GitHub, ProviderError, validate_sha
from .engine import evidence_catalog,generate,validate,verify_claims
from . import demo

def checks(cfg,args):
    report={"mode":"live_preflight","github":"NOT_TESTED","model":"NOT_TESTED","human_merge":"NOT_TESTED"}
    if cfg.demo:raise RuntimeError("Disable demo mode before live preflight")
    if not cfg.app_id or not cfg.key:raise ProviderError("GITHUB_APP_NOT_CONFIGURED")
    gh=GitHub(cfg)
    # Query installation identity via app JWT, then use a scoped installation token.
    inst=gh.request("GET",f"/repos/{'/'.join(args.repo.split('/'))}/installation",gh.app_token())
    aid=inst["id"]
    token=gh.installation_token(aid,repo_name=args.repo.split("/")[1])
    info=gh.request("GET",f"/repos/{args.repo}",token)
    repo={"name":info["full_name"],"branch":args.branch or info["default_branch"]}
    token=gh.installation_token(aid,str(info["id"]))
    branch=gh.branch(repo,token);head=branch["commit"]["sha"]
    if not validate_sha(head):raise ProviderError("INVALID_HEAD")
    tree=gh.tree(repo,token,head)
    protected=gh.protected(repo,token)
    report.update(github="PASS",repository=repo["name"],branch=repo["branch"],installation_id=str(aid),commit=head,tree_entries=len(tree),classic_human_review_policy="PASS" if protected else "FAIL_CLOSED")
    if args.source_pr:
        pr=gh.pr(repo,token,args.source_pr);files=gh.files(repo,token,args.source_pr)
        ev=evidence_catalog(files,pr["merge_commit_sha"]) if pr.get("merged") else []
        report["source_pr"]={"merged":bool(pr.get("merged")),"complete":len(files)==pr.get("changed_files"),"code_evidence_count":len(ev)}
    if args.model_test:
        ev=evidence_catalog(demo.fixture(1),demo.ORIGIN);docs=[{"path":"docs/payments.md","text":demo.DOC}]
        output=generate(cfg,docs,ev)
        edits=validate(output,docs,ev,{"include":["docs/*"],"exclude":[],"max_lines":200})
        supported,usage=verify_claims(cfg,edits,ev) if edits else (False,None)
        report["model"]="PASS" if edits and supported else "FAIL_OR_ABSTAIN"
        report["model_test_scope"]="synthetic fixture; no private repository code transferred"
        report["generation_tokens"]=output.get("_usage")
        report["verification_tokens"]=usage
    return report

def main():
    p=argparse.ArgumentParser();p.add_argument("--repo",required=True,help="owner/name of dedicated sandbox");p.add_argument("--branch");p.add_argument("--source-pr",type=int);p.add_argument("--model-test",action="store_true");args=p.parse_args()
    import re
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",args.repo) or ".." in args.repo:raise SystemExit("Invalid repo")
    try:
        r=checks(Config(),args);print(json.dumps(r,indent=2));return 0 if r["github"]=="PASS" and r["classic_human_review_policy"]=="PASS" and (not args.model_test or r["model"]=="PASS") else 2
    except ProviderError as e:print(json.dumps({"status":"FAILED","reason":e.code}));return 2
    except Exception as e:print(json.dumps({"status":"FAILED","reason":type(e).__name__}));return 2
if __name__=="__main__":sys.exit(main())
