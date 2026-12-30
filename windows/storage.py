import sqlite3, win32crypt, os, datetime
from pathlib import Path


def lock(s):
    return win32crypt.CryptProtectData(s.encode("utf8"), "VoiceInkLab", None, None, None, 1)


def unlock(blob):
    return win32crypt.CryptUnprotectData(blob, None, None, None, 1)[1].decode("utf8")


class Store:
    def __init__(self, folder):
        from engine import DEFAULT_WORDS
        from hotwords import STARTER

        folder.mkdir(exist_ok=True, parents=True)
        self.db = sqlite3.connect(folder / "voice.db")
        self.db.executescript("""
        PRAGMA secure_delete=ON;
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v BLOB);
        CREATE TABLE IF NOT EXISTS words(w TEXT PRIMARY KEY COLLATE NOCASE,alt TEXT);
        CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY,stamp TEXT,raw BLOB,final BLOB,seconds REAL,asr REAL,ai REAL,total REAL,engine TEXT,note TEXT);
        """)
        if not self.get("initialized"):
            self.db.executemany("INSERT OR IGNORE INTO words VALUES(?,?)", DEFAULT_WORDS)
            self.db.executemany("INSERT OR IGNORE INTO words VALUES(?,?)", [(w, "") for w in STARTER])
            self.set("initialized", "1")
        if not self.get("message_terms_v1"):
            # Do not overwrite an existing mapping or re-add terms after removal.
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO words VALUES(?,?)", ("DeepSeek", ""))
                self.db.execute("INSERT INTO settings VALUES(?,?)", ("message_terms_v1", lock("1")))

    def get(self, k, default=""):
        r = self.db.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
        if r:
            try:
                return unlock(r[0])
            except Exception:
                pass
        return default

    def set(self, k, v):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, lock(v)))

    def words(self):
        return self.db.execute("SELECT w,alt FROM words ORDER BY rowid DESC").fetchall()

    def word(self, w, alt):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO words VALUES(?,?)", (w.strip(), alt.strip()))

    def remove(self, w):
        with self.db:
            self.db.execute("DELETE FROM words WHERE w=?", (w,))

    def record(self, raw, final, secs, asr, ai, total, engine, note):
        with self.db:
            row = self.db.execute(
                "INSERT INTO history(stamp,raw,final,seconds,asr,ai,total,engine,note) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    lock(raw),
                    lock(final),
                    secs,
                    asr,
                    ai,
                    total,
                    engine,
                    note,
                ),
            )
            return row.lastrowid

    def finish_record(self, item, total, note):
        # Do not recreate a history item deleted while delivery was pending.
        with self.db:
            self.db.execute("UPDATE history SET total=?, note=? WHERE id=?", (total, note, item))

    def history(self, query="", limit=100):
        rows = []
        for i, stamp, r, f, *other in self.db.execute("SELECT * FROM history ORDER BY id DESC"):
            raw, final = unlock(r), unlock(f)
            if query.lower() in (raw + " " + final).lower():
                rows.append((i, stamp, raw, final, *other))
            if len(rows) == limit:
                break
        return rows

    def correct(self, i, s):
        with self.db:
            self.db.execute("UPDATE history SET final=? WHERE id=?", (lock(s), i))

    def delete(self, i):
        with self.db:
            self.db.execute("DELETE FROM history WHERE id=?", (i,))
