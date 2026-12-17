"""Append-only configuration revisions, bounded grants and one row per outbound action."""

TABLES = (
    """CREATE TABLE provider_settings(
        kind TEXT NOT NULL, id TEXT NOT NULL, rev INTEGER NOT NULL, created TEXT NOT NULL,
        payload TEXT NOT NULL, proof TEXT NOT NULL, PRIMARY KEY(kind,id,rev))""",
    """CREATE TABLE provider_grants(
        id TEXT PRIMARY KEY, scope TEXT NOT NULL, target TEXT NOT NULL, created TEXT NOT NULL,
        expires INTEGER NOT NULL, cap INTEGER NOT NULL, parallel INTEGER NOT NULL,
        binding TEXT NOT NULL, vault TEXT NOT NULL, status TEXT NOT NULL, proof TEXT NOT NULL)""",
    """CREATE TABLE external_actions(
        id TEXT PRIMARY KEY, run TEXT NOT NULL REFERENCES runs(id), node TEXT NOT NULL,
        seq INTEGER NOT NULL, grant_id TEXT NOT NULL REFERENCES provider_grants(id),
        kind TEXT NOT NULL, connection TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL,
        state TEXT NOT NULL, spec TEXT NOT NULL, digest TEXT, request TEXT, receipt TEXT,
        original TEXT, raw_size INTEGER, image TEXT, output TEXT, fault TEXT, proof TEXT NOT NULL,
        UNIQUE(run,node), UNIQUE(run,seq))""",
    """CREATE TABLE provider_events(
        seq INTEGER PRIMARY KEY, created TEXT NOT NULL, target TEXT NOT NULL,
        event TEXT NOT NULL, details TEXT NOT NULL, proof TEXT NOT NULL)""",
    """CREATE TABLE materials(
        id TEXT NOT NULL, version INTEGER NOT NULL, created TEXT NOT NULL, label TEXT NOT NULL,
        purpose TEXT NOT NULL, image TEXT NOT NULL, proof TEXT NOT NULL, PRIMARY KEY(id,version))""",
    """CREATE INDEX external_usage ON external_actions(grant_id,state)""",
    """CREATE INDEX external_target ON external_actions(connection,state)""",
    """CREATE INDEX provider_history ON provider_events(target,seq)""",
)


def verify_external(db, reader):
    for table in ("provider_settings", "provider_grants", "external_actions", "provider_events", "materials"):
        for record in db.execute("SELECT * FROM " + table):
            data = dict(record)
            reader._verify(table, data, data.pop("proof"))
