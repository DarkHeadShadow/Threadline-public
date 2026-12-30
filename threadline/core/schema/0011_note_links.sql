-- Notes may also be general (about the case: neither a message nor a person), and a note's text can link to messages
-- with [[üzenet:<id>]]; note_link lists those links so a message shows the notes that point to it.
-- The note table is rebuilt to relax its CHECK (the migration runner turns foreign keys off for this, so the
-- revisions are kept, and checks the foreign keys before committing).
CREATE TABLE note_new (
    id          INTEGER PRIMARY KEY,
    message_id  INTEGER REFERENCES message(id) ON DELETE CASCADE,
    person_id   INTEGER REFERENCES person(id),
    body        TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL,
    deleted_at  INTEGER,
    CHECK (message_id IS NULL OR person_id IS NULL)       -- one message, one person, or neither (a general note)
);
INSERT INTO note_new(id, message_id, person_id, body, created_at, updated_at, deleted_at)
    SELECT id, message_id, person_id, body, created_at, updated_at, deleted_at FROM note;
DROP TABLE note;
ALTER TABLE note_new RENAME TO note;
CREATE INDEX note_message ON note(message_id) WHERE message_id IS NOT NULL;
CREATE INDEX note_person ON note(person_id) WHERE person_id IS NOT NULL;

CREATE TABLE note_link (
    note_id     INTEGER NOT NULL REFERENCES note(id) ON DELETE CASCADE,
    message_id  INTEGER NOT NULL REFERENCES message(id) ON DELETE CASCADE,
    PRIMARY KEY (note_id, message_id)
);
CREATE INDEX note_link_message ON note_link(message_id);
