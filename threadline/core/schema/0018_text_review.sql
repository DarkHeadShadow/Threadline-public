-- The investigator checks the machine-read texts (OCR, voice transcripts) against the file: marks one as checked, or
-- corrects it. `text` stays the text every part of the program reads (search, keyword lists, extracted data, reports),
-- so after a correction it is the corrected one; `machine_text` keeps what the recogniser produced, untouched.
-- review_status: '' (machine, not checked) | 'checked' (checked against the file, the machine text is right) |
-- 'corrected' (text is the investigator's). A new machine reading keeps a correction; it undoes a 'checked' mark
-- when the machine text changed (what was checked is no longer there). Every review step is kept in text_review and
-- in the audit log.
ALTER TABLE image_text ADD COLUMN machine_text TEXT NOT NULL DEFAULT '';
ALTER TABLE image_text ADD COLUMN review_status TEXT NOT NULL DEFAULT '';
ALTER TABLE image_text ADD COLUMN reviewed_by TEXT NOT NULL DEFAULT '';
ALTER TABLE image_text ADD COLUMN reviewed_at INTEGER;
UPDATE image_text SET machine_text = text;

ALTER TABLE audio_text ADD COLUMN machine_text TEXT NOT NULL DEFAULT '';
ALTER TABLE audio_text ADD COLUMN review_status TEXT NOT NULL DEFAULT '';
ALTER TABLE audio_text ADD COLUMN reviewed_by TEXT NOT NULL DEFAULT '';
ALTER TABLE audio_text ADD COLUMN reviewed_at INTEGER;
UPDATE audio_text SET machine_text = text;

-- Every review step, never changed or deleted: what the text was before and after, who did it, when.
CREATE TABLE text_review (
    id             INTEGER PRIMARY KEY,
    kind           TEXT NOT NULL,                 -- 'image' | 'audio'
    blob_sha256    TEXT NOT NULL,
    action         TEXT NOT NULL,                 -- 'check' | 'correct' | 'revert'
    status         TEXT NOT NULL,                 -- the review_status after the step
    text           TEXT NOT NULL,                 -- the text after the step
    previous_text  TEXT NOT NULL,
    machine_text   TEXT NOT NULL,                 -- the machine text at that moment
    reviewed_by    TEXT NOT NULL DEFAULT '',
    created_at     INTEGER NOT NULL
);
CREATE INDEX text_review_blob ON text_review(kind, blob_sha256, id);
