-- E-mail support: one message can concern several people (sender, To, Cc), and it carries header metadata.

-- Every non-owner participant of a message. message.person_id remains the "primary" counterpart; this table holds all of them
-- so a mail shows up in the timeline of everyone who sent or received it.
CREATE TABLE message_participant (
    message_id  INTEGER NOT NULL REFERENCES message(id) ON DELETE CASCADE,
    account_id  INTEGER NOT NULL REFERENCES account(id),
    person_id   INTEGER NOT NULL REFERENCES person(id),
    role        TEXT NOT NULL CHECK (role IN ('from', 'to', 'cc', 'bcc')),
    PRIMARY KEY (message_id, account_id, role)
);
CREATE INDEX message_participant_person ON message_participant(person_id, message_id);
CREATE INDEX message_participant_account ON message_participant(account_id);

CREATE TABLE email_meta (
    message_id     INTEGER PRIMARY KEY REFERENCES message(id) ON DELETE CASCADE,
    subject        TEXT NOT NULL DEFAULT '',
    message_id_hdr TEXT NOT NULL DEFAULT '',   -- Message-ID without the angle brackets, '' when the mail has none
    in_reply_to    TEXT NOT NULL DEFAULT '',
    refs           TEXT NOT NULL DEFAULT '',   -- References, space separated
    labels         TEXT NOT NULL DEFAULT '',   -- X-Gmail-Labels as written
    to_json        TEXT NOT NULL DEFAULT '[]', -- [{"name":..., "addr":...}]
    cc_json        TEXT NOT NULL DEFAULT '[]',
    from_addr      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX email_meta_msgid ON email_meta(message_id_hdr) WHERE message_id_hdr <> '';
