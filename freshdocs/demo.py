"""Deterministic fixture data. No network, no actual GitHub publication."""
from .db import uid,now,dump,audit
DEMO_ID="demo-workspace"; DEMO_REPO="demo-payments"; BASE="a"*40; ORIGIN="b"*40
DOC="# Payment API\n\nCreate a payment using the request below.\n\n## Request\n\nRequired fields: amount\n\nSend amounts in minor units.\n"
def seed(db):
    with db.tx() as c:
        c.execute("INSERT INTO workspaces VALUES(?,?,?) ON CONFLICT(id) DO NOTHING",(DEMO_ID,"Studio Engineering",now()))
        c.execute("INSERT INTO users VALUES(?,?,?,?) ON CONFLICT(id) DO NOTHING",("demo-user","demo-owner",DEMO_ID,"owner"))
        c.execute("INSERT INTO repositories(id,workspace_id,installation_id,provider_id,name,branch,state,settings,created_at) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",(DEMO_REPO,DEMO_ID,"demo","42","studio/payments-api","main","ENABLED",dump({"include":["README.md","docs/*"],"exclude":[],"max_lines":200}),now()))
def fixture(n):
    return [{"filename":"src/payment.ts","patch":"@@ -1,3 +1,4 @@\n export interface PaymentRequest {\n   amount: number;\n+  currency: string;\n }"}] if n%2 else [{"filename":"src/internal.ts","patch":"@@ -1 +1 @@\n-const localValue = 1;\n+const localValue = 2;"}]
