import threading,signal
from .config import Config
from .db import DB
from .worker import Worker
cfg=Config(); stop=threading.Event()
signal.signal(signal.SIGTERM,lambda *_:stop.set())
signal.signal(signal.SIGINT,lambda *_:stop.set())
Worker(DB(cfg.database),cfg).loop(stop)
