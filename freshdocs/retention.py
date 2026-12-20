"""Daily retention maintenance; run using the deployment environment."""
import datetime
from .config import Config
from .db import DB,now,dump,load,audit
def cutoff(days):return (datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(days=days)).isoformat()
def purge(db):
    with db.tx() as c:
        sessions=c.execute("DELETE FROM sessions WHERE expires_at<?",(now(),)).rowcount
        states=c.execute("DELETE FROM oauth_states WHERE expires_at<?",(now(),)).rowcount
        revisions=0;feedback=0;indexes=0
        expired=dump({"changes":[],"evidence":[],"checks":[],"model":"expired"})
        for r in c.all("SELECT * FROM repositories"):
            days=min(90,max(1,int(load(r["settings"]).get("retention_days",90))))
            threshold=cutoff(days)
            # Stale proposals past retention are no longer verifiable. Never auto-close or merge.
            revisions+=c.execute("UPDATE drafts SET revision=?,status=CASE WHEN status IN ('READY','PR_OPEN') THEN 'STALE' ELSE status END WHERE repo_id=? AND created_at<? AND revision<>?",(expired,r["id"],threshold,expired)).rowcount
            feedback+=c.execute("DELETE FROM feedback WHERE repo_id=? AND created_at<?",(r["id"],threshold)).rowcount
            if r["state"]=="REVOKED":
                indexes+=c.execute("DELETE FROM documents WHERE repo_id=?",(r["id"],)).rowcount
            # Index metadata for inactive repositories expires, reindex needed on enable.
            elif r["state"]=="PAUSED" and r["created_at"]<threshold:
                indexes+=c.execute("DELETE FROM documents WHERE repo_id=?",(r["id"],)).rowcount
                c.execute("UPDATE repositories SET index_sha=NULL,index_count=0 WHERE id=?",(r["id"],))
        audits=c.execute("DELETE FROM audit WHERE created_at<?",(cutoff(180),)).rowcount
        deliveries=c.execute("DELETE FROM deliveries WHERE received_at<?",(cutoff(30),)).rowcount
        return {"expired_sessions":sessions,"expired_oauth_states":states,"redacted_revisions":revisions,"expired_feedback":feedback,"deleted_index_rows":indexes,"expired_audit":audits,"expired_deliveries":deliveries}
if __name__=="__main__": print(purge(DB(Config().database)))
