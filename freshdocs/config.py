import os
from pathlib import Path

def env(key, default=""): return os.environ.get(key, default)
def flag(key, default=False): return env(key, "1" if default else "0").lower() in ("1","true","yes")
class Config:
    def __init__(self):
        self.demo=flag("FRESHDOCS_DEMO",False)
        self.database=env("DATABASE_URL","sqlite:///freshdocs.db")
        self.secret=env("SESSION_SECRET","")
        self.webhook=env("GITHUB_WEBHOOK_SECRET","")
        self.app_id=env("GITHUB_APP_ID")
        self.app_slug=env("GITHUB_APP_SLUG")
        self.client_id=env("GITHUB_CLIENT_ID")
        self.client_secret=env("GITHUB_CLIENT_SECRET")
        self.key=env("GITHUB_PRIVATE_KEY")
        if env("GITHUB_PRIVATE_KEY_FILE"): self.key=Path(env("GITHUB_PRIVATE_KEY_FILE")).read_text()
        self.url=env("PUBLIC_URL","http://127.0.0.1:8000").rstrip("/")
        self.ai_key=env("OPENAI_API_KEY")
        self.ai_model=env("OPENAI_MODEL","gpt-4.1-mini")
        self.ai_allowed=flag("ALLOW_MODEL_CODE_TRANSFER")
        self.secure=self.url.startswith("https://")
        self.worker=flag("EMBEDDED_WORKER",True)
        self.allow_publish=flag("ENABLE_GITHUB_PROPOSALS")
        self.allowed_users={x.strip() for x in env("ALLOWED_GITHUB_USERS").split(",") if x.strip()}
        self.max_events= int(env("MAX_EVENTS_PER_DAY","100"))
        self.daily_model_tokens=int(env("MAX_MODEL_TOKENS_PER_WORKSPACE_DAY","2000000"))
        self.model_call_ceiling=3
        if not 1<=self.max_events<=10000 or self.daily_model_tokens<120000:raise RuntimeError("Invalid event/token budget")
        if self.demo:
            if not self.secret: self.secret="demo-local-only-not-for-production"
        elif len(self.secret)<32 or self.secret.startswith("REPLACE_"):
            raise RuntimeError("Set SESSION_SECRET (32+ characters); use FRESHDOCS_DEMO=1 only on localhost.")
        if not self.demo and not self.secure and not self.url.startswith("http://127.0.0.1:"): raise RuntimeError("Production PUBLIC_URL must use HTTPS.")
