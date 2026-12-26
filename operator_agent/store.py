"""Durable state in one SQLite file: inbox, pipeline, memory, approvals, effects and traces."""
import json, sqlite3, time

DDL = """
CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, day INT, kind TEXT, prospect TEXT, payload TEXT, status TEXT DEFAULT 'new');
CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, prospect TEXT, direction TEXT, day INT, body TEXT, meta TEXT);
CREATE TABLE IF NOT EXISTS memory(id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT, subject TEXT, key TEXT, value TEXT, source TEXT, day INT, replaced_by INT, forgotten_day INT);
CREATE TABLE IF NOT EXISTS effects(key TEXT PRIMARY KEY, type TEXT, payload TEXT, status TEXT, result TEXT, day INT, attempts INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY, day INT, kind TEXT, prospect TEXT, action TEXT, product_version INT, status TEXT DEFAULT 'waiting', decided_day INT, note TEXT);
CREATE TABLE IF NOT EXISTS pipeline(prospect TEXT PRIMARY KEY, stage TEXT, reason TEXT, score INT, day INT);
CREATE TABLE IF NOT EXISTS followups(prospect TEXT PRIMARY KEY, due INT);
CREATE TABLE IF NOT EXISTS orders(order_id TEXT PRIMARY KEY, prospect TEXT, state TEXT, day INT, detail TEXT);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS traces(id INTEGER PRIMARY KEY AUTOINCREMENT, day INT, doc TEXT);
"""


class Store:
    def __init__(self, path):
        self.path = str(path)
        self.db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(DDL)

    def q(self, sql, *a):
        return [dict(r) for r in self.db.execute(sql, a)]

    def one(self, sql, *a):
        r = self.db.execute(sql, a).fetchone()
        return dict(r) if r else None

    def x(self, sql, *a):
        return self.db.execute(sql, a)

    # inbox: the same event id is stored once, so a repeated delivery does nothing
    def add_event(self, id, day, kind, prospect=None, **payload):
        return self.x("INSERT OR IGNORE INTO events(id,day,kind,prospect,payload) VALUES(?,?,?,?,?)", id, day, kind, prospect, json.dumps(payload)).rowcount == 1

    def next_event(self):
        r = self.one("SELECT * FROM events WHERE status!='done' ORDER BY (status='processing') DESC, seq LIMIT 1")
        if r:
            r["payload"] = json.loads(r["payload"])
        return r

    # memory: an entry is replaced, never overwritten; forgetting removes the value and leaves the marker
    def remember(self, scope, subject, key, value, source, day):
        old = self.one("SELECT id,value FROM memory WHERE scope=? AND subject=? AND key=? AND replaced_by IS NULL AND forgotten_day IS NULL", scope, subject, key)
        if old and old["value"] == str(value):
            return old["id"]
        new = self.x("INSERT INTO memory(scope,subject,key,value,source,day) VALUES(?,?,?,?,?,?)", scope, subject, key, str(value), source, day).lastrowid
        if old:
            self.x("UPDATE memory SET replaced_by=? WHERE id=?", new, old["id"])
        return new

    def recall(self, scope, subject):
        return self.q("SELECT key,value,source,day FROM memory WHERE scope=? AND subject=? AND replaced_by IS NULL AND forgotten_day IS NULL ORDER BY id", scope, subject)

    def forget(self, subject, day):
        n = self.x("UPDATE memory SET value='[forgotten]',source='[forgotten]',forgotten_day=? WHERE scope='prospect' AND subject=? AND key!='opted_out'", day, subject).rowcount
        self.x("UPDATE messages SET body='[forgotten]' WHERE prospect=? AND direction='in'", subject)
        self.x("UPDATE events SET payload='{}' WHERE prospect=? AND kind='reply.received' AND status='done'", subject)
        return n

    def flag(self, k, v=None):
        if v is None:
            r = self.one("SELECT v FROM settings WHERE k=?", k)
            return json.loads(r["v"]) if r else None
        self.x("INSERT INTO settings VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, json.dumps(v))

    def stage(self, prospect, stage, reason, day, score=None):
        self.x("INSERT INTO pipeline VALUES(?,?,?,?,?) ON CONFLICT(prospect) DO UPDATE SET stage=excluded.stage,reason=excluded.reason,day=excluded.day,score=COALESCE(excluded.score,score)", prospect, stage, reason, score, day)

    def trace(self, day, **doc):
        self.x("INSERT INTO traces(day,doc) VALUES(?,?)", day, json.dumps({"day": day, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **doc}))

    def tokens_today(self, day, agent=None):
        docs = [json.loads(r["doc"]) for r in self.q("SELECT doc FROM traces WHERE day=?", day)]
        return sum(d.get("tokens", {}).get("total", 0) for d in docs if agent in (None, d.get("agent")))
