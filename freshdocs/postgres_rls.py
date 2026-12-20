"""Provision optional database RLS role. Execute with database owner/role-admin
credentials during deployment, not the public API. Requires existing migrations.
The privileged service DB role remains necessary for webhook routing and workers.
"""
import os
from .config import Config
from .db import DB

TENANT_TABLES=("repositories","documents","jobs","drafts","audit","feedback","model_usage","model_reservations","users","workspaces")
def provision(db):
    if not db.pg:raise RuntimeError("RLS requires PostgreSQL")
    with db.tx() as c:
        c.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='freshdocs_tenant') THEN CREATE ROLE freshdocs_tenant NOLOGIN NOBYPASSRLS; END IF; END $$")
        c.execute("ALTER ROLE freshdocs_tenant NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB")
        c.execute("GRANT freshdocs_tenant TO CURRENT_USER")
        c.execute("GRANT USAGE ON SCHEMA public TO freshdocs_tenant")
        for table in TENANT_TABLES:
            col="id" if table=="workspaces" else "workspace_id"
            c.execute("ALTER TABLE "+table+" ENABLE ROW LEVEL SECURITY")
            c.execute("DROP POLICY IF EXISTS tenant_isolation ON "+table)
            c.execute("CREATE POLICY tenant_isolation ON "+table+" TO freshdocs_tenant USING ("+col+"=current_setting('freshdocs.workspace_id',true)) WITH CHECK ("+col+"=current_setting('freshdocs.workspace_id',true))")
            c.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON "+table+" TO freshdocs_tenant")
        c.execute("ALTER TABLE sessions ENABLE ROW LEVEL SECURITY")
        c.execute("DROP POLICY IF EXISTS tenant_sessions ON sessions")
        c.execute("CREATE POLICY tenant_sessions ON sessions TO freshdocs_tenant USING (user_id IN (SELECT id FROM users WHERE workspace_id=current_setting('freshdocs.workspace_id',true)))")
        c.execute("GRANT SELECT,DELETE ON sessions TO freshdocs_tenant")
if __name__=="__main__":
    provision(DB(Config().database));print("Tenant role and policies provisioned; set FRESHDOCS_RLS=1 and run PostgreSQL isolation tests.")
