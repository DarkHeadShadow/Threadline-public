-- A later import can bring a file that an already stored message was missing (a chat exported without media first, with
-- media later). The message keeps its own provenance; these columns record which source brought the file, so removing
-- that source takes the file off again. All NULL for attachments that arrived together with their message.
ALTER TABLE attachment ADD COLUMN added_by_source INTEGER REFERENCES source(id);
ALTER TABLE attachment ADD COLUMN prior_name TEXT;   -- the empty slot's name before it was filled; NULL: the row is new
ALTER TABLE attachment ADD COLUMN prior_mime TEXT;
