-- Investigator notes: the investigator's own work, never evidence, so they live apart from the imported data.
-- A note belongs to exactly one message or one person. Nothing is ever overwritten: every save and the deletion is a
-- revision, and the audit log records the SHA-256 of each text, so a note cannot be rewritten without a trace.
CREATE TABLE note (
    id          INTEGER PRIMARY KEY,
    message_id  INTEGER REFERENCES message(id) ON DELETE CASCADE,
    person_id   INTEGER REFERENCES person(id),
    body        TEXT NOT NULL,              -- the current text (the latest revision)
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL,
    deleted_at  INTEGER,                    -- deleted notes stay, hidden; their revisions keep the text
    CHECK ((message_id IS NULL) <> (person_id IS NULL))
);
CREATE INDEX note_message ON note(message_id) WHERE message_id IS NOT NULL;
CREATE INDEX note_person ON note(person_id) WHERE person_id IS NOT NULL;

CREATE TABLE note_revision (
    note_id   INTEGER NOT NULL REFERENCES note(id) ON DELETE CASCADE,
    revision  INTEGER NOT NULL,             -- 1 = created
    action    TEXT NOT NULL CHECK (action IN ('create', 'edit', 'delete')),
    body      TEXT NOT NULL,
    ts        INTEGER NOT NULL,
    PRIMARY KEY (note_id, revision)
);
