-- The report builder: a report being put together (its chapters, in order, with the investigator's own text) and the
-- material picked for it from anywhere in the program. The finished report is a file like every other (report.create).
-- sections: JSON list of {"key", "on", "title", "text"}; custom chapters have keys "custom-<n>".
CREATE TABLE report_draft (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    sections    TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL,
    deleted_at  INTEGER
);

-- kind: message, person, group, shared (an item found with several persons), entity (an extracted item), event
-- (chronology), note; ref: its key (an id, or "<kind>:<value>" for found data).
CREATE TABLE report_item (
    id          INTEGER PRIMARY KEY,
    draft_id    INTEGER NOT NULL REFERENCES report_draft(id),
    kind        TEXT NOT NULL,
    ref         TEXT NOT NULL,
    position    INTEGER NOT NULL,
    comment     TEXT NOT NULL DEFAULT '',
    added_at    INTEGER NOT NULL,
    UNIQUE (draft_id, kind, ref)
);
CREATE INDEX report_item_draft ON report_item(draft_id, position);
