-- Saved keyword lists: the investigator's search criteria (one term per line), run again over the whole case at will.
-- The investigator's work, not evidence. Every create / edit / delete goes into the audit log with the terms themselves.
CREATE TABLE keyword_list (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    terms       TEXT NOT NULL,              -- one term per line; "word*" = word with any ending, several words = phrase
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL
);
