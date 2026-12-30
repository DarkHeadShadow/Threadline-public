-- The case's own description: title, reference number, status, the person whose name goes on the reports and their role.
-- Kept inside the case so it travels with the case folder. Every change is in the audit log (case.update).
CREATE TABLE case_meta (
    key         TEXT PRIMARY KEY,           -- title | reference | status | description | author_name | author_role
    value       TEXT NOT NULL,
    updated_at  INTEGER NOT NULL
);
