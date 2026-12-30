-- Manual person merges and splits are logged, reversible operations (never silent updates).

-- A merged-away person stays as a row (so an undo can bring it back); it is hidden from lists while merged_into is set.
ALTER TABLE person ADD COLUMN merged_into INTEGER REFERENCES person(id);

CREATE TABLE person_operation (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL CHECK (kind IN ('merge', 'split', 'rename')),
    ts          INTEGER NOT NULL,
    actor       TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    payload     TEXT NOT NULL,                 -- JSON with exactly what moved, so the operation can be reversed
    undone_ts   INTEGER,                       -- set when the operation was undone; the row itself is never deleted
    undone_by   TEXT
);
CREATE INDEX person_operation_ts ON person_operation(ts);
CREATE INDEX person_merged_into ON person(merged_into);
