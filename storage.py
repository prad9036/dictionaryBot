import json
import sqlite3
from urllib.request import Request, urlopen


class Result(list):
    def fetchone(self):
        return self[0] if self else None


class D1:
    def __init__(self, account, database, token):
        self.url = f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/raw"
        self.headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}

    def execute(self, sql, params=()):
        # D1 accepts string parameters. SQLite sums "1" and "0", but not "True".
        values = [str(int(x)) if isinstance(x, bool) else str(x) for x in params]
        body = json.dumps({"sql": sql, "params": values}).encode()
        with urlopen(Request(self.url, body, self.headers), timeout=15) as response:
            data = json.load(response)
        if not data.get("success") or not data.get("result") or data["result"][0].get("success") is False:
            raise RuntimeError("D1 query failed")
        statement = data["result"][0]
        result = Result((statement.get("results") or {}).get("rows", []))
        return result


def initialize(db):
    statements = [
        """CREATE TABLE IF NOT EXISTS rounds(
            id INTEGER PRIMARY KEY, user INTEGER NOT NULL, title TEXT NOT NULL,
            questions TEXT NOT NULL, state TEXT DEFAULT 'active',
            started TEXT DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE UNIQUE INDEX IF NOT EXISTS current_round ON rounds(user) WHERE state='active'",
        "CREATE UNIQUE INDEX IF NOT EXISTS daily_round ON rounds(user,title) WHERE substr(title,1,6)='Daily '",
        """CREATE TABLE IF NOT EXISTS answers(
            round_id INTEGER REFERENCES rounds(id), position INTEGER, choice INTEGER,
            correct INTEGER, answered TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(round_id, position))""",
        """CREATE TABLE IF NOT EXISTS open_operations(
            user INTEGER, scope TEXT, PRIMARY KEY(user,scope))""",
        "CREATE TABLE IF NOT EXISTS members(user INTEGER PRIMARY KEY, enabled INTEGER DEFAULT 1, sent TEXT DEFAULT '')",
        "CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY, question TEXT)",
        "CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY, user INTEGER, word TEXT, saved INTEGER DEFAULT 0, UNIQUE(user,word))",
        "CREATE TABLE IF NOT EXISTS imports(name TEXT PRIMARY KEY)",
        """CREATE VIEW IF NOT EXISTS mistakes AS
        WITH attempts AS (
          SELECT r.user, r.title, a.correct, a.answered, r.id, a.position,
                 json_extract(r.questions,'$['||a.position||']') AS question
          FROM answers a JOIN rounds r ON a.round_id=r.id
          WHERE a.correct=0 OR r.title='Revision'
        ), words AS (
          SELECT *, lower(json_extract(question,'$[1]['||json_extract(question,'$[2]')||']')) AS word
          FROM attempts
        )
        SELECT user,word,title,question,answered FROM (
          SELECT *,row_number() OVER (PARTITION BY user,word ORDER BY answered DESC,id DESC,position DESC) AS rank
          FROM words
        ) WHERE rank=1 AND correct=0""",
        """CREATE TRIGGER IF NOT EXISTS finish_round AFTER INSERT ON answers
        WHEN NEW.position+1=(SELECT json_array_length(questions) FROM rounds WHERE id=NEW.round_id)
        BEGIN UPDATE rounds SET state='finished' WHERE id=NEW.round_id; END""",
    ]
    for sql in statements:
        db.execute(sql)
    if not db.execute("SELECT name FROM imports WHERE name='numeric-scores-v1'").fetchone():
        db.execute("""UPDATE answers SET correct=CASE correct WHEN 'True' THEN 1 ELSE 0 END
                      WHERE correct IN ('True','False')""")
        db.execute("INSERT OR IGNORE INTO imports VALUES('numeric-scores-v1')")
    return db


def migrate(db, path):
    if db.execute("SELECT name FROM imports WHERE name='sqlite-v1'").fetchone():
        return
    if path.exists():
        old = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            for row in old.execute("SELECT id,user,title,questions,state,started FROM rounds"):
                db.execute("INSERT OR IGNORE INTO rounds(id,user,title,questions,state,started) VALUES(?,?,?,?,?,?)", row)
                check = db.execute("SELECT id,user,title,questions,state,started FROM rounds WHERE id=?", (row[0],)).fetchone()
                if not check or tuple(check) != row:
                    raise RuntimeError("Existing D1 round conflicts with SQLite import")
            for row in old.execute("SELECT round_id,position,choice,correct,answered FROM answers"):
                db.execute("INSERT OR IGNORE INTO answers VALUES(?,?,?,?,?)", row)
                check = db.execute("SELECT * FROM answers WHERE round_id=? AND position=?", row[:2]).fetchone()
                if not check or tuple(check) != row:
                    raise RuntimeError("Existing D1 answer conflicts with SQLite import")
        finally:
            old.close()
    db.execute("INSERT OR IGNORE INTO members(user) SELECT DISTINCT user FROM rounds")
    db.execute("INSERT OR IGNORE INTO imports VALUES('sqlite-v1')")
