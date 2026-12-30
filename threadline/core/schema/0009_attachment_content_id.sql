-- The MIME Content-ID of an e-mail part (without < >), so the original HTML view can show inline "cid:" images.
-- Empty for everything else and for mail imported before this column existed (the view then falls back to the file name).
ALTER TABLE attachment ADD COLUMN content_id TEXT NOT NULL DEFAULT '';
