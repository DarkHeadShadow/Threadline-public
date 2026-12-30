-- Messages the investigator marked as relevant: the selection a "marked messages" report is made of.
-- The investigator's work, not evidence. The table holds the current state; every change (with the message ids) is in the audit log.
CREATE TABLE message_mark (
    message_id  INTEGER PRIMARY KEY REFERENCES message(id) ON DELETE CASCADE,
    created_at  INTEGER NOT NULL
);
