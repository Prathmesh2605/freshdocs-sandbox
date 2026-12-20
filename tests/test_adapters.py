import json, unittest
from types import SimpleNamespace
from unittest.mock import patch
from freshdocs.github import GitHub,ProviderError
from freshdocs.engine import generate,evidence_catalog
from freshdocs import demo
class AdapterTests(unittest.TestCase):
    def test_proposal_only_creates_dedicated_branch(self):
        calls=[]
        gh=GitHub(None)
        repo={"name":"example/payments","branch":"main"}
        d={"id":"abc-123","base_sha":"a"*40,"source_sha":"b"*40,"source_pr":2,"title":"Update docs","summary":"Test","revision":{"evidence":[{"id":"E1","path":"src/payment.ts","sha":"b"*40}]}}
        changes=[{"path":"docs/payments.md","after":"Updated"}]
        def req(method,path,token,body=None,params=None,allow=()):
            calls.append((method,path,body))
            if "/branches/" in path:return {"commit":{"sha":"a"*40}}
            if "/git/ref/heads/" in path:return None
            if "/git/commits/" in path:return {"tree":{"sha":"t"*40}}
            if path.endswith("/git/blobs"):return {"sha":"l"*40}
            if path.endswith("/git/trees"):return {"sha":"t"*40}
            if path.endswith("/git/commits"):return {"sha":"c"*40}
            if path.endswith("/git/refs"):return {}
            if path.endswith("/pulls") and method=="GET":return []
            if path.endswith("/pulls") and method=="POST":return {"number":3,"html_url":"https://github.com/example/payments/pull/3"}
            raise AssertionError(path)
        with patch.object(gh,"request",side_effect=req):
            result=gh.propose(repo,"mock",d,changes)
        self.assertEqual(result["number"],3)
        writes=[(m,p,b) for m,p,b in calls if m!="GET"]
        self.assertTrue(any(p.endswith("/git/refs") and b["ref"]=="refs/heads/freshdocs/abc123" for m,p,b in writes))
        self.assertFalse(any("/merge" in p or p.endswith("/git/refs/heads/main") or m=="PUT" or m=="PATCH" for m,p,b in writes))
    def test_stale_no_write(self):
        gh=GitHub(None)
        with patch.object(gh,"request",side_effect=[{"commit":{"sha":"b"*40}},None]) as req:
            with self.assertRaisesRegex(ProviderError,"STALE_BASE"):gh.propose({"name":"a/b","branch":"main"},"fake",{"id":"abc","base_sha":"a"*40},[])
            self.assertTrue(all(c.args[0]=="GET" for c in req.call_args_list))
    def test_model_request_uses_schema_and_no_tools(self):
        ev=evidence_catalog(demo.fixture(1),demo.ORIGIN);docs=[{"path":"docs/payments.md","text":demo.DOC}]
        out={"decision":"NO_CHANGE","reason":"fixture","title":"No change","confidence":1,"changes":[]}
        response=SimpleNamespace(status_code=200,json=lambda:{"choices":[{"message":{"content":json.dumps(out)}}]})
        cfg=SimpleNamespace(ai_key="fake",ai_allowed=True,ai_model="fixture")
        with patch("freshdocs.engine.httpx.post",return_value=response) as post:
            self.assertEqual(generate(cfg,docs,ev),out)
        body=post.call_args.kwargs["json"]
        self.assertEqual(body["response_format"]["type"],"json_schema")
        self.assertTrue(body["response_format"]["json_schema"]["strict"])
        self.assertNotIn("tools",body)
    def test_transfer_disabled(self):
        with self.assertRaisesRegex(ProviderError,"MODEL_TRANSFER_NOT_CONFIGURED"):
            generate(SimpleNamespace(ai_key="fake",ai_allowed=False),[{"path":"docs/payments.md","text":demo.DOC}],evidence_catalog(demo.fixture(1),demo.ORIGIN))
