"""Persistent owner-controlled execution stop for the BIXO orchestrator."""
from __future__ import annotations
import json, os, tempfile
from datetime import UTC, datetime
from pathlib import Path
STATE_PATH=Path.home()/".local/state/bixoheroai/estop.json"
def get_estop_state() -> dict:
    try:
        v=json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(v,dict): raise ValueError("invalid state")
        return {"enabled":bool(v.get("enabled",False)),"reason":str(v.get("reason",""))[:500],"updated_at":v.get("updated_at")}
    except FileNotFoundError: return {"enabled":False,"reason":"","updated_at":None}
    except (OSError,ValueError,TypeError): return {"enabled":True,"reason":"ESTOP state unreadable; fail-closed","updated_at":None}
def set_estop(enabled: bool,reason: str="") -> dict:
    STATE_PATH.parent.mkdir(parents=True,exist_ok=True)
    payload={"enabled":bool(enabled),"reason":str(reason)[:500],"updated_at":datetime.now(UTC).isoformat()}
    fd,tmp=tempfile.mkstemp(prefix=".estop-",dir=STATE_PATH.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f: json.dump(payload,f,ensure_ascii=False); f.flush(); os.fsync(f.fileno())
        os.chmod(tmp,0o600); os.replace(tmp,STATE_PATH)
    finally:
        try: os.unlink(tmp)
        except FileNotFoundError: pass
    return payload
