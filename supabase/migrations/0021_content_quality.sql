-- Quality evaluation details and the human review queue.
-- Requires 0019_content_intelligence.sql. Additive only.

ALTER TABLE generation_rejections
  ADD COLUMN IF NOT EXISTS quality_score real,
  ADD COLUMN IF NOT EXISTS details jsonb,
  ADD COLUMN IF NOT EXISTS payload jsonb,
  ADD COLUMN IF NOT EXISTS review_status text;

CREATE INDEX IF NOT EXISTS generation_rejections_review_idx
  ON generation_rejections (review_status, created_at DESC);

ALTER TABLE moments
  ADD COLUMN IF NOT EXISTS quality_details jsonb;

ALTER TABLE generation_rejections ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE generation_rejections FROM anon, authenticated;
