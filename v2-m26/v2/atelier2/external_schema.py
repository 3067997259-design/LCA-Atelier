"""Append-only configuration revisions, semantic library, order snapshots, blind reviews and ledger."""

TABLES_V2 = (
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

TABLES_V3 = (
    """CREATE TABLE semantic_entities(
        id TEXT NOT NULL, rev INTEGER NOT NULL, kind TEXT NOT NULL, world_id TEXT NOT NULL,
        name TEXT NOT NULL, enabled INTEGER NOT NULL, created TEXT NOT NULL,
        payload TEXT NOT NULL, proof TEXT NOT NULL, PRIMARY KEY(id,rev))""",
    """CREATE TABLE asset_bindings(
        id TEXT NOT NULL, rev INTEGER NOT NULL, entity_id TEXT NOT NULL, entity_rev INTEGER NOT NULL,
        material_id TEXT NOT NULL, material_version INTEGER NOT NULL, purpose TEXT NOT NULL,
        variant TEXT NOT NULL, status TEXT NOT NULL, priority INTEGER NOT NULL,
        created TEXT NOT NULL, payload TEXT NOT NULL, proof TEXT NOT NULL, PRIMARY KEY(id,rev))""",
    """CREATE TABLE order_snapshots(
        run TEXT PRIMARY KEY REFERENCES runs(id), release TEXT, release_seal TEXT NOT NULL,
        rule_version TEXT NOT NULL, request_hash TEXT NOT NULL, resolved TEXT NOT NULL,
        created TEXT NOT NULL, proof TEXT NOT NULL)""",
    """CREATE TABLE blind_reviews(
        id TEXT PRIMARY KEY, created TEXT NOT NULL, updated TEXT NOT NULL,
        status TEXT NOT NULL, payload TEXT NOT NULL, proof TEXT NOT NULL)""",
    """CREATE TABLE blind_ballots(
        review_id TEXT NOT NULL REFERENCES blind_reviews(id), seat TEXT NOT NULL,
        created TEXT NOT NULL, payload TEXT NOT NULL, proof TEXT NOT NULL,
        PRIMARY KEY(review_id,seat))""",
    """CREATE TABLE experiments(
        id TEXT PRIMARY KEY, created TEXT NOT NULL, updated TEXT NOT NULL,
        kind TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL, proof TEXT NOT NULL)""",
    """CREATE INDEX semantic_world ON semantic_entities(world_id,kind,id,rev)""",
    """CREATE INDEX binding_entity ON asset_bindings(entity_id,id,rev)""",
    """CREATE INDEX binding_material ON asset_bindings(material_id,material_version)""",
)

TABLES = TABLES_V2 + TABLES_V3

V2_SIGNED = ("provider_settings", "provider_grants", "external_actions", "provider_events", "materials")
V3_SIGNED = ("semantic_entities", "asset_bindings", "order_snapshots", "blind_reviews", "blind_ballots", "experiments")


def verify_external(db, reader, schema_version=3):
    tables = V2_SIGNED + (V3_SIGNED if schema_version >= 3 else ())
    for table in tables:
        for record in db.execute("SELECT * FROM " + table):
            data = dict(record)
            reader._verify(table, data, data.pop("proof"))
