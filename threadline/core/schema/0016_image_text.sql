-- Text recognised in stored images (OCR): one reading per image file (blob), so a picture sent many times is read once.
-- Derived data, not evidence: the engine and language that produced it are kept with it, a new reading replaces the old
-- one, and every run goes into the audit log. An empty text means nothing was found; error says why a file could not
-- be read.
CREATE TABLE image_text (
    id              INTEGER PRIMARY KEY,
    blob_sha256     TEXT NOT NULL UNIQUE,
    engine          TEXT NOT NULL,                 -- 'windows' | 'tesseract'
    engine_version  TEXT NOT NULL DEFAULT '',
    language        TEXT NOT NULL DEFAULT '',
    text            TEXT NOT NULL DEFAULT '',
    error           TEXT NOT NULL DEFAULT '',
    width           INTEGER,
    height          INTEGER,
    created_at      INTEGER NOT NULL
);

-- Searchable like the messages: accents do not matter ("delutan" finds "délután").
CREATE VIRTUAL TABLE image_text_fts USING fts5(
    text,
    content = 'image_text', content_rowid = 'id',
    tokenize = "unicode61 remove_diacritics 2"
);
CREATE TRIGGER image_text_ai AFTER INSERT ON image_text BEGIN
    INSERT INTO image_text_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER image_text_ad AFTER DELETE ON image_text BEGIN
    INSERT INTO image_text_fts(image_text_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER image_text_au AFTER UPDATE ON image_text BEGIN
    INSERT INTO image_text_fts(image_text_fts, rowid, text) VALUES ('delete', old.id, old.text);
    INSERT INTO image_text_fts(rowid, text) VALUES (new.id, new.text);
END;
