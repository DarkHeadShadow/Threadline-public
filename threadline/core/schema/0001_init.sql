-- Threadline case database, schema v1.
-- All timestamps are UTC milliseconds since the epoch; the source's own value and zone live in provenance.

CREATE TABLE source (
    id           INTEGER PRIMARY KEY,
    kind         TEXT NOT NULL,             -- e.g. whatsapp, viber, telegram, messenger, email
    path         TEXT NOT NULL,             -- where the evidence was read from (never written to)
    sha256       TEXT,                      -- hash of the evidence file, when it is a single file
    imported_at  INTEGER NOT NULL,
    note         TEXT NOT NULL DEFAULT ''
);

CREATE TABLE person (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    is_owner    INTEGER NOT NULL DEFAULT 0 CHECK (is_owner IN (0, 1)),
    created_at  INTEGER NOT NULL
);

CREATE TABLE account (
    id            INTEGER PRIMARY KEY,
    source_id     INTEGER NOT NULL REFERENCES source(id),
    platform      TEXT NOT NULL,
    identifier    TEXT NOT NULL,            -- phone number, e-mail address, username or platform id
    display_name  TEXT NOT NULL DEFAULT '',
    UNIQUE (platform, identifier)
);

-- Links an account to a person. Manual merges/splits change person_id and are audited.
CREATE TABLE contact (
    id            INTEGER PRIMARY KEY,
    account_id    INTEGER NOT NULL UNIQUE REFERENCES account(id),
    person_id     INTEGER REFERENCES person(id),
    display_name  TEXT NOT NULL DEFAULT ''
);

CREATE TABLE conversation (
    id           INTEGER PRIMARY KEY,
    source_id    INTEGER NOT NULL REFERENCES source(id),
    platform     TEXT NOT NULL,
    external_id  TEXT NOT NULL,
    title        TEXT NOT NULL DEFAULT '',
    is_group     INTEGER NOT NULL DEFAULT 0 CHECK (is_group IN (0, 1)),
    UNIQUE (source_id, external_id)
);

CREATE TABLE provenance (
    id          INTEGER PRIMARY KEY,
    source_id   INTEGER NOT NULL REFERENCES source(id),
    file_path   TEXT NOT NULL,              -- path inside the evidence
    record_id   TEXT NOT NULL DEFAULT '',   -- row id / line number / message id in that file
    raw_ts      TEXT NOT NULL DEFAULT '',   -- the timestamp exactly as the source wrote it
    raw_tz      TEXT NOT NULL DEFAULT '',   -- zone information, if the source had any
    sha256      TEXT NOT NULL DEFAULT ''    -- hash of the originating file
);

CREATE TABLE message (
    id                  INTEGER PRIMARY KEY,
    conversation_id     INTEGER NOT NULL REFERENCES conversation(id),
    person_id           INTEGER REFERENCES person(id),          -- counterpart the message belongs to
    sender_account_id   INTEGER REFERENCES account(id),
    ts                  INTEGER NOT NULL,
    direction           TEXT NOT NULL CHECK (direction IN ('in', 'out', 'system')),
    kind                TEXT NOT NULL DEFAULT 'text',
    body                TEXT NOT NULL DEFAULT '',
    sender              TEXT NOT NULL DEFAULT '',               -- display name, denormalised for search
    conversation  TEXT NOT NULL DEFAULT '',               -- denormalised for search
    provenance_id       INTEGER NOT NULL REFERENCES provenance(id)
);
CREATE INDEX message_person_ts ON message(person_id, ts, id);
CREATE INDEX message_conversation_ts ON message(conversation_id, ts, id);
CREATE INDEX message_ts ON message(ts, id);

CREATE TABLE attachment (
    id           INTEGER PRIMARY KEY,
    message_id   INTEGER NOT NULL REFERENCES message(id) ON DELETE CASCADE,
    blob_sha256  TEXT,                      -- NULL when the file is missing from the evidence
    name         TEXT NOT NULL DEFAULT '',
    mime         TEXT NOT NULL DEFAULT '',
    size         INTEGER
);
CREATE INDEX attachment_message ON attachment(message_id);
CREATE INDEX attachment_blob ON attachment(blob_sha256);

CREATE TABLE call (
    id               INTEGER PRIMARY KEY,
    conversation_id  INTEGER NOT NULL REFERENCES conversation(id),
    person_id        INTEGER REFERENCES person(id),
    ts               INTEGER NOT NULL,
    duration_s       INTEGER,
    direction        TEXT NOT NULL CHECK (direction IN ('in', 'out', 'missed')),
    provenance_id    INTEGER NOT NULL REFERENCES provenance(id)
);
CREATE INDEX call_person_ts ON call(person_id, ts);

-- Full-text search. unicode61 with remove_diacritics 2 makes "arvizturo" match "árvíztűrő".
CREATE VIRTUAL TABLE message_fts USING fts5(
    body, sender, conversation,
    content = 'message', content_rowid = 'id',
    tokenize = "unicode61 remove_diacritics 2"
);

-- External-content FTS reads body, sender and conversation straight from message, so the columns share those names.
CREATE TRIGGER message_ai AFTER INSERT ON message BEGIN
    INSERT INTO message_fts(rowid, body, sender, conversation) VALUES (new.id, new.body, new.sender, new.conversation);
END;
CREATE TRIGGER message_ad AFTER DELETE ON message BEGIN
    INSERT INTO message_fts(message_fts, rowid, body, sender, conversation) VALUES ('delete', old.id, old.body, old.sender, old.conversation);
END;
CREATE TRIGGER message_au AFTER UPDATE ON message BEGIN
    INSERT INTO message_fts(message_fts, rowid, body, sender, conversation) VALUES ('delete', old.id, old.body, old.sender, old.conversation);
    INSERT INTO message_fts(rowid, body, sender, conversation) VALUES (new.id, new.body, new.sender, new.conversation);
END;
