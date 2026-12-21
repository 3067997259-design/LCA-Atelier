"""Append-only local scene sessions, selections and derived visual assets."""
from .common import check, encode, parse, utc

TABLES = ("""CREATE TABLE IF NOT EXISTS scene_records(
    category TEXT NOT NULL, id TEXT NOT NULL, rev INTEGER NOT NULL,
    created TEXT NOT NULL, payload TEXT NOT NULL, proof TEXT NOT NULL,
    PRIMARY KEY (category,id,rev))""",)


def read(db, tx, category, key, rev=None, *, optional=False):
    query = "SELECT rev,created,payload,proof FROM scene_records WHERE category=? AND id=?"
    args = (category, key)
    if rev is not None:
        query += " AND rev=?"
        args += (rev,)
    raw = tx.execute(query + " ORDER BY rev DESC LIMIT 1", args).fetchone()
    if not raw and optional:
        return None
    check(raw, "本库中没有对应的工作台记录。", "record_missing", 404)
    row = dict(category=category, id=key, rev=raw[0], created=raw[1], data=parse(raw[2]))
    db._verify("scene-record", row, raw[3])
    return row


def latest(db, tx, category):
    return [read(db, tx, category, k) for k, in tx.execute(
        "SELECT id FROM scene_records WHERE category=? GROUP BY id ORDER BY MAX(rowid) DESC", (category,))]


def hidden(db, tx):
    """Do not reveal the original-to-route key while a blind round is still open."""
    return [member["run"] for row in latest(db, tx, "compare") if not row["data"].get("vote")
            for member in row["data"]["members"]]


def ensure_visible(db,tx,run):
    check(run not in hidden(db,tx), "此运行还在匿名对照中。请先记录选择或弃权。","compare_blind",409)


def append(db, tx, category, key, data, expected=0):
    prior = read(db, tx, category, key, optional=True)
    check(type(expected) is int and expected == (prior["rev"] if prior else 0),
          "记录已有变化，请重新打开后核对。", "conflict", 409)
    row = dict(category=category, id=key, rev=expected+1, created=utc(), data=data)
    tx.execute("INSERT INTO scene_records VALUES(?,?,?,?,?,?)",
               (category, key, row["rev"], row["created"], encode(data), db.sign("scene-record", row)))
    return row


def inspect_records(tx, db, visit):
    total, seen = 0, {}
    for category, key, rev in tx.execute("SELECT category,id,rev FROM scene_records ORDER BY category,id,rev"):
        check(seen.get((category, key), 0)+1 == rev, "工作台记录不连续。", "archive_mismatch", 409)
        row = read(db, tx, category, key, rev)
        seen[category, key] = rev
        visit(row["data"])
        total += 1
    return dict(scene_records=total)
