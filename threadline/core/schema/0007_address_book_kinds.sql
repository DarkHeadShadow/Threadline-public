-- The address book also holds e-mail addresses (Google Takeout contacts, vCard files), so an entry is (name, kind, value).

CREATE TABLE address_book_entry_new (
    id                  INTEGER PRIMARY KEY,
    source_id           INTEGER NOT NULL REFERENCES source(id),
    platform            TEXT NOT NULL,                 -- telegram | vcard | google | whatsapp ...: where the entry came from
    name                TEXT NOT NULL,
    kind                TEXT NOT NULL CHECK (kind IN ('phone', 'email')),
    value               TEXT NOT NULL,                 -- normalised: digits with country code, or a lower-case address
    raw                 TEXT NOT NULL,                 -- as written in the export
    account_identifier  TEXT,
    UNIQUE (platform, name, kind, value)
);
INSERT INTO address_book_entry_new(id, source_id, platform, name, kind, value, raw, account_identifier)
    SELECT id, source_id, platform, name, 'phone', phone, raw, account_identifier FROM address_book_entry;
DROP TABLE address_book_entry;
ALTER TABLE address_book_entry_new RENAME TO address_book_entry;
CREATE INDEX address_book_value ON address_book_entry(kind, value);
