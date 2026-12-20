import datetime, json, os, tempfile, unittest
from unittest.mock import patch
from test_app import DemoTests as _DemoTests,WebhookTests as _WebhookTests
from freshdocs.db import DB,now,dump,load
from freshdocs.retention import purge
from freshdocs.engine import evidence_catalog,verify_claims
from freshdocs.github import ProviderError

class HardeningTests(unittest.TestCase):
    setUp=_DemoTests.setUp
    tearDown=_DemoTests.tearDown
    event=_DemoTests.event
    # Run only new tests (unittest inherits existing regression cases as well).
    def test_feedback_scope_and_consent(self):
        d=self.event();path="/v1/drafts/"+d["id"]+"/feedback"
        self.assertEqual(self.client.post(path,headers=self.h,json={"rating":"INCORRECT","reason":"missing detail","consent":False}).status_code,422)
        self.assertEqual(self.client.post(path,headers=self.h,json={"rating":"ACCURATE","reason":"confirmed manually","consent":True}).status_code,200)
        self.assertEqual(self.client.get(path).json()["rating"],"ACCURATE")
        self.assertEqual(self.client.post("/v1/drafts/other-draft/feedback",headers=self.h,json={"rating":"ACCURATE","consent":True}).status_code,404)
    def test_regenerate_and_filter(self):
        d=self.event()
        self.client.post("/v1/drafts/"+d["id"]+"/reject",headers=self.h)
        path="/v1/drafts/"+d["id"]+"/regenerate"
        a=self.client.post(path,headers=self.h);b=self.client.post(path,headers=self.h)
        self.assertEqual(a.json()["id"],b.json()["id"])
        self.assertTrue(self.app.state.worker.run_one())
        self.assertEqual(len(self.client.get("/v1/drafts?status=READY").json()),1)
        self.assertEqual(len(self.client.get("/v1/drafts?limit=1&offset=1").json()),1)
        self.assertEqual(self.client.get("/v1/drafts?limit=101").status_code,422)
    def test_revision_integrity_and_correlation(self):
        d=self.event()
        self.assertTrue(d["revision_hash"])
        with self.app.state.db.tx() as c:
            row=c.one("SELECT revision FROM drafts WHERE id=?",(d["id"],));rev=load(row["revision"]);rev["changes"][0]["after"]="tampered"
            c.execute("UPDATE drafts SET revision=? WHERE id=?",(dump(rev),d["id"]))
        self.client.post("/v1/drafts/"+d["id"]+"/propose",headers=self.h)
        self.app.state.worker.run_one()
        self.assertEqual(self.app.state.db.one("SELECT error FROM jobs WHERE kind='PUBLISH'")["error"],"REVISION_HASH_MISMATCH")
        self.assertTrue(any(x["revision_hash"] for x in self.client.get("/v1/audit").json()))
    def test_lease_recovery(self):
        self.client.post("/v1/demo/event",headers=self.h,json={"kind":"api"})
        worker=self.app.state.worker;j=worker.claim();self.assertTrue(j["lease_owner"])
        with self.app.state.db.tx() as c:c.execute("UPDATE jobs SET lease_at=? WHERE id=?",("2000-01-01T00:00:00+00:00",j["id"]))
        newer=worker.claim();self.assertNotEqual(j["lease_owner"],newer["lease_owner"])
        worker.finish(j,"SUCCEEDED")
        self.assertEqual(self.app.state.db.one("SELECT status FROM jobs WHERE id=?",(j["id"],))["status"],"RUNNING")
        worker.finish(newer,"FAILED","TEST")
    def test_budget_cap(self):
        self.client.post("/v1/demo/event",headers=self.h,json={"kind":"api"})
        j=self.app.state.worker.claim();r=self.app.state.db.one("SELECT * FROM repositories WHERE id=?",(j["repo_id"],))
        self.app.state.config.daily_model_tokens=120000
        self.app.state.worker.reserve_model(r,j)
        with self.assertRaisesRegex(ProviderError,"MODEL_BUDGET_LIMIT"):self.app.state.worker.reserve_model(r,j)
    def test_retention_expires_active_revision(self):
        d=self.event()
        with self.app.state.db.tx() as c:c.execute("UPDATE drafts SET created_at=? WHERE id=?",("2000-01-01T00:00:00+00:00",d["id"]))
        self.assertEqual(purge(self.app.state.db)["redacted_revisions"],1)
        detail=self.client.get("/v1/drafts/"+d["id"]).json()
        self.assertEqual(detail["status"],"STALE");self.assertEqual(detail["revision"]["changes"],[])
    def test_export_and_settings(self):
        r=self.client.get("/v1/repositories").json()[0]
        body={"state":"ENABLED","include":["docs/*"],"exclude":[],"max_lines":100,"version":r["version"],"branch":"main","reviewers":["sample-reviewer"],"retention_days":7}
        res=self.client.patch("/v1/repositories/"+r["id"],headers=self.h,json=body)
        self.assertEqual(res.status_code,200);self.assertEqual(res.json()["settings"]["retention_days"],7)
        body["branch"]="freshdocs/test";body["version"]+=1
        self.assertEqual(self.client.patch("/v1/repositories/"+r["id"],headers=self.h,json=body).status_code,422)
        exported=self.client.get("/v1/workspace/export").json()
        self.assertEqual(len(exported["repositories"]),1);self.assertNotIn("token_cipher",json.dumps(exported))
    def test_migration_idempotent(self):
        db=DB(self.app.state.config.database)
        self.assertEqual([x["version"] for x in db.all("SELECT version FROM schema_migrations ORDER BY version")],[1,2])

class ProviderHardeningTests(unittest.TestCase):
    setUp=_WebhookTests.setUp
    tearDown=_WebhookTests.tearDown
    send=_WebhookTests.send
    analyze=_WebhookTests.analyze
    def test_periodic_reconcile_and_revocation_purge(self):
        d=self.analyze();self.app.state.worker.run_one();self.app.state.worker.reconcile_tick()
        self.assertTrue(self.db.one("SELECT id FROM jobs WHERE kind='RECONCILE'"))
        self.send("revoke",{"action":"deleted","installation":{"id":123}},"installation")
        self.assertEqual(load(self.db.one("SELECT revision FROM drafts")["revision"])["changes"],[])
    def test_truncated_hunk_detection(self):
        with self.assertRaisesRegex(ProviderError,"INCOMPLETE_DIFF"):evidence_catalog([{"filename":"src/a.ts","patch":"@@ -1 +1 @@\n-a\n+b","additions":2,"deletions":1}],"a"*40)

del _DemoTests, _WebhookTests
