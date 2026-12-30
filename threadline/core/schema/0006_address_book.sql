-- The owner's address book (e.g. Telegram "contacts"): which name goes with which phone number.
-- It never creates people. It explains accounts that appear only as a phone number, and feeds merge suggestions.

CREATE TABLE address_book_entry (
    id                  INTEGER PRIMARY KEY,
    source_id           INTEGER NOT NULL REFERENCES source(id),
    platform            TEXT NOT NULL,                 -- the app whose address book it is
    name                TEXT NOT NULL,
    phone               TEXT NOT NULL,                 -- normalised digits with country code
    raw                 TEXT NOT NULL,                 -- as written in the export
    account_identifier  TEXT,                          -- the platform id of the account this entry is known to belong to, if the export says
    UNIQUE (platform, name, phone)
);
CREATE INDEX address_book_phone ON address_book_entry(phone);
