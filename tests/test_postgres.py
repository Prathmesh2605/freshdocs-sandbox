"""Real PostgreSQL/RLS test. Run only against a disposable test database."""
import os,unittest
from unittest.mock import patch
from freshdocs.db import DB,uid,now,dump
from freshdocs.postgres_rls import provision
@unittest.skipUnless(os.getenv("TEST_POSTGRES_URL"),"No disposable PostgreSQL test DB configured")
class PostgresIntegration(unittest.TestCase):
    def test_row_isolation_and_write(self):
        with patch.dict(os.environ,{"FRESHDOCS_RLS":"1"}):
            db=DB(os.environ["TEST_POSTGRES_URL"]);provision(db)
            w1,w2,r1,r2=[uid() for _ in range(4)]
            try:
                with db.tx() as c:
                    for w in (w1,w2):c.execute("INSERT INTO workspaces VALUES(?,?,?)",(w,"Private",now()))
                    for w,r in ((w1,r1),(w2,r2)):
                        c.execute("INSERT INTO repositories(id,workspace_id,installation_id,provider_id,name,branch,state,settings,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(r,w,r,r,"same/name","main","ENABLED",dump({"include":["README.md"]}),now()))
                self.assertEqual([r["id"] for r in db.all("SELECT id FROM repositories WHERE id IN (?,?)",(r1,r2),workspace=w1)],[r1])
                self.assertIsNone(db.one("SELECT * FROM repositories WHERE id=?",(r2,),workspace=w1))
                with db.tx(workspace=w1) as c:self.assertEqual(c.execute("UPDATE repositories SET state='PAUSED' WHERE id=?",(r2,)).rowcount,0)
                self.assertEqual(db.one("SELECT state FROM repositories WHERE id=?",(r2,))["state"],"ENABLED")
            finally:
                with db.tx() as c:
                    c.execute("DELETE FROM repositories WHERE id IN (?,?)",(r1,r2));c.execute("DELETE FROM workspaces WHERE id IN (?,?)",(w1,w2))
