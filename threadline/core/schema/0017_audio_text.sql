-- Speech in voice messages (and, when asked, in videos) written out by a speech recogniser: one transcript per audio
-- file (blob), so a recording forwarded many times is transcribed once. Derived data, not evidence: the engine, model and
-- language that produced it are kept with it, a new transcript replaces the old one, and every run goes into the audit
-- log. An empty text means no speech was found; error says why a file could not be transcribed.
CREATE TABLE audio_text (
    id                INTEGER PRIMARY KEY,
    blob_sha256       TEXT NOT NULL UNIQUE,
    engine            TEXT NOT NULL,               -- 'whisper'
    engine_version    TEXT NOT NULL DEFAULT '',
    model             TEXT NOT NULL DEFAULT '',    -- e.g. 'large-v3-turbo'
    language          TEXT NOT NULL DEFAULT '',    -- what was asked: 'hu', 'en', … or 'auto'
    detected_language TEXT NOT NULL DEFAULT '',    -- what the recogniser heard (with 'auto')
    duration_ms       INTEGER,
    text              TEXT NOT NULL DEFAULT '',
    segments          TEXT NOT NULL DEFAULT '[]',  -- JSON: [{"start": ms, "end": ms, "text": "…"}]
    error             TEXT NOT NULL DEFAULT '',
    created_at        INTEGER NOT NULL
);

-- Searchable like the messages: accents do not matter.
CREATE VIRTUAL TABLE audio_text_fts USING fts5(
    text,
    content = 'audio_text', content_rowid = 'id',
    tokenize = "unicode61 remove_diacritics 2"
);
CREATE TRIGGER audio_text_ai AFTER INSERT ON audio_text BEGIN
    INSERT INTO audio_text_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER audio_text_ad AFTER DELETE ON audio_text BEGIN
    INSERT INTO audio_text_fts(audio_text_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER audio_text_au AFTER UPDATE ON audio_text BEGIN
    INSERT INTO audio_text_fts(audio_text_fts, rowid, text) VALUES ('delete', old.id, old.text);
    INSERT INTO audio_text_fts(rowid, text) VALUES (new.id, new.text);
END;
