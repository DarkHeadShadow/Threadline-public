-- Editable identities: identifiers added by hand to a person, merge-suggestion dismissals, and more operation kinds.

-- Identifiers that come from imports are read from the accounts themselves; only hand-made ones are stored here.
CREATE TABLE person_identifier (
    id          INTEGER PRIMARY KEY,
    person_id   INTEGER NOT NULL REFERENCES person(id),
    kind        TEXT NOT NULL CHECK (kind IN ('phone', 'email', 'username')),
    value       TEXT NOT NULL,                 -- normalised: digits with country code, lower-case address, lower-case handle
    raw         TEXT NOT NULL,                 -- as the investigator typed it
    created_at  INTEGER NOT NULL,
    removed_ts  INTEGER                        -- soft delete, so the edit can be undone and stays visible in the history
);
CREATE UNIQUE INDEX person_identifier_active ON person_identifier(person_id, kind, value) WHERE removed_ts IS NULL;
CREATE INDEX person_identifier_value ON person_identifier(kind, value) WHERE removed_ts IS NULL;

-- "These two are different people": the pair is not suggested again.
CREATE TABLE suggestion_dismissal (
    person_a   INTEGER NOT NULL REFERENCES person(id),
    person_b   INTEGER NOT NULL REFERENCES person(id),
    ts         INTEGER NOT NULL,
    PRIMARY KEY (person_a, person_b)
);

-- The operation log accepts new kinds without another table rebuild: the application validates them.
CREATE TABLE person_operation_new (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL,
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
