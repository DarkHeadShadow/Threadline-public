-- The members of a chat as the export lists them (Messenger / Instagram "participants"), also those who never wrote.
-- Names as written; they are matched to people when read (core/groups.py), never turned into people themselves.
-- Filled on import, or for evidence imported earlier by re-reading it (ingest.backfill_members, logged).
CREATE TABLE conversation_member (
    conversation_id  INTEGER NOT NULL REFERENCES conversation(id),
    name             TEXT NOT NULL,
    PRIMARY KEY (conversation_id, name)
);
