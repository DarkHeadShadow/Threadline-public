-- Reactions (emoji) on messages: Messenger/Instagram ({actor, reaction}, no time) and Telegram (emoji, count, recent[from, from_id, date]).
-- One row per reacting person and emoji. A reaction is evidence about the message it sits on, so it shares that message's provenance.

CREATE TABLE reaction (
    id                INTEGER PRIMARY KEY,
    message_id        INTEGER NOT NULL REFERENCES message(id) ON DELETE CASCADE,
    emoji             TEXT NOT NULL,
    actor             TEXT NOT NULL DEFAULT '',               -- display name as exported; '' = the export counted the reaction but did not name who
    actor_account_id  INTEGER REFERENCES account(id),         -- set when the actor is a known account of this platform
    ts                INTEGER,                                -- UTC ms; NULL when the export gives no time (Messenger)
    raw_ts            TEXT NOT NULL DEFAULT '',               -- the time exactly as the export wrote it
    raw_tz            TEXT NOT NULL DEFAULT ''                -- how ts was derived from raw_ts
);
CREATE INDEX reaction_message ON reaction(message_id);
CREATE INDEX reaction_actor_account ON reaction(actor_account_id);
