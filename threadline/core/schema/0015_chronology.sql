-- The chronology: the investigator's sequence of events, each with when it happened (as precisely as known), what,
-- and the messages it rests on. Work product, not evidence: every version is kept, a deleted event is hidden, not erased,
-- and every change goes into the audit log.
CREATE TABLE chronology_event (
    id          INTEGER PRIMARY KEY,
    ts          INTEGER NOT NULL,                 -- UTC ms: when it happened (start)
    end_ts      INTEGER,                          -- UTC ms, optional: when it ended (a period)
    precision   TEXT NOT NULL DEFAULT 'time' CHECK (precision IN ('time', 'day', 'month', 'approx')),
    title       TEXT NOT NULL,
    body        TEXT NOT NULL DEFAULT '',
    category    TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL,
    deleted_at  INTEGER
);
CREATE INDEX chronology_event_ts ON chronology_event(ts);

-- The messages an event rests on.
CREATE TABLE chronology_link (
    event_id    INTEGER NOT NULL REFERENCES chronology_event(id),
    message_id  INTEGER NOT NULL REFERENCES message(id),
    PRIMARY KEY (event_id, message_id)
);
CREATE INDEX chronology_link_message ON chronology_link(message_id);

-- The people involved (besides those of the linked messages).
CREATE TABLE chronology_person (
    event_id    INTEGER NOT NULL REFERENCES chronology_event(id),
    person_id   INTEGER NOT NULL REFERENCES person(id),
    PRIMARY KEY (event_id, person_id)
);

-- Every saved version of an event, as JSON.
CREATE TABLE chronology_revision (
    event_id    INTEGER NOT NULL REFERENCES chronology_event(id),
    revision    INTEGER NOT NULL,
    action      TEXT NOT NULL CHECK (action IN ('create', 'edit', 'delete')),
    snapshot    TEXT NOT NULL,
    ts          INTEGER NOT NULL,
    PRIMARY KEY (event_id, revision)
);
