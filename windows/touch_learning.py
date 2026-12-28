"""Per-pair encrypted nine-key samples. Never store clipboard or preview text."""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing

import win32crypt


def validate(sample):
    if sample in ("clear", "profile", "glide-profile"):
        return
    if not isinstance(sample, dict) or set(sample)-{"trace"} != {
        "id", "kind", "points", "deleted", "choices", "picked", "rank", "target", "cycles"
    }:
        raise ValueError()
    if "trace" in sample:
        trace = sample["trace"]
        if (not isinstance(trace,list) or not 2<=len(trace)<=96 or sample["points"]
                or any(not isinstance(p,list) or len(p)!=3
                       or any(type(n) is not int or not 0<=n<=limit
                              for n,limit in zip(p,(10000,10000,60000))) for p in trace)):
            raise ValueError()
    if not re.fullmatch("[a-f0-9]{32}", sample["id"]):
        raise ValueError()
    if sample["kind"] not in ("typing", "select", "confirm", "auto", "discard", "undo"):
        raise ValueError()
    for field in ("points", "deleted"):
        data = sample[field]
        if not isinstance(data, list) or len(data)>48:
            raise ValueError()
        for p in data:
            if (not isinstance(p, list) or len(p)!=5 or any(type(v) is not int for v in p)
                    or not 2<=p[0]<=9 or not all(0<=v<=10000 for v in p[1:3])
                    or not 0<=p[3]<=60000 or not 0<=p[4]<=500):
                raise ValueError()
    words = sample["choices"]
    if (not isinstance(words,list) or len(words)>6
            or any(not isinstance(w,str) or len(w)>128 for w in words+[sample["picked"]])
            or not re.fullmatch("[a-z]{0,32}" if "trace" in sample else "[2-9]{0,48}",sample["target"])
            or any(type(sample[k]) is not int or not 0<=sample[k]<=999 for k in ("rank","cycles"))):
        raise ValueError()


def database(folder, key):
    tag = hashlib.sha256(bytes.fromhex(key)).hexdigest()[:20]
    return folder / ("nine-"+tag+".db")


def recent(conn, limit=200):
    for (blob,) in conn.execute("SELECT data FROM samples ORDER BY rowid DESC LIMIT ?", (limit,)):
        yield json.loads(win32crypt.CryptUnprotectData(blob,None,None,None,1)[1])


def exchange(folder, key, sample):
    validate(sample)
    with closing(sqlite3.connect(database(folder,key),timeout=.3)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS samples(id TEXT UNIQUE, data BLOB NOT NULL)")
        if sample=="clear":
            db.execute("PRAGMA secure_delete=ON")
            db.execute("DELETE FROM samples")
            return "cleared"
        if sample in ("profile", "glide-profile"):
            # Compact, confirmed dictionary entries only. Never restore draft sentences.
            rows=[]
            for s in recent(db,400):
                if ("trace" in s)==(sample=="glide-profile") and s["kind"]=="select" and s["target"] and len(s["picked"])<=20:
                    rows.append([s["target"],s["picked"],[p[1:3] for p in s["points"]]])
                    if len(rows)>=48:
                        break
            return "profile:"+json.dumps(rows[::-1],ensure_ascii=False)
        record = dict(sample,updated=time.time())
        blob=win32crypt.CryptProtectData(json.dumps(record,ensure_ascii=False).encode(),
                                        "Inko Touch",None,None,None,1)
        db.execute("INSERT OR REPLACE INTO samples(id,data) VALUES (?,?)",(sample["id"],blob))
        if db.execute("SELECT count(*) FROM samples").fetchone()[0]>5000:
            db.execute("DELETE FROM samples WHERE rowid=(SELECT min(rowid) FROM samples)")
        return "saved"
