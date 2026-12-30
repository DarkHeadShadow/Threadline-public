-- Owner recognition: why a person is believed to be the evidence owner, and an "owner" operation kind in the reversible log.

CREATE TABLE owner_signal (
    id         INTEGER PRIMARY KEY,
    source_id  INTEGER REFERENCES source(id),
    kind       TEXT NOT NULL,              -- telegram_profile | mailbox_headers | whatsapp_partner | frequency | manual
    value      TEXT NOT NULL,              -- a display name or an e-mail address
    weight     REAL NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
CREATE INDEX owner_signal_value ON owner_signal(value);

-- SQLite cannot change a CHECK constraint in place, so the operation table is rebuilt with the extra kind.
CREATE TABLE person_operation_new (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL CHECK (kind IN ('merge', 'split', 'rename', 'owner')),
    ts          INTEGER NOT NULL,
    actor       TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    payload     TEXT NOT NULL,
    undone_ts   INTEGER,
    undone_by   TEXT
);
INSERT INTO person_operation_new SELECT id, kind, ts, actor, note, payload, undone_ts, undone_by FROM person_operation;
DROP TABLE person_operation;
ALTER TABLE person_operation_new RENAME TO person_operation;
CREATE INDEX person_operation_ts ON person_operation(ts);
