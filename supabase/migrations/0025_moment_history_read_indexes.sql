-- Speed up full-history reads used by feed duplicate detection and CMS cache refresh.
-- Both readers sort moments by created_at; the CMS cache fingerprint also reads MAX(updated_at).
CREATE INDEX IF NOT EXISTS moments_created_at_desc_idx
  ON moments (created_at DESC);

CREATE INDEX IF NOT EXISTS moments_updated_at_desc_idx
  ON moments (updated_at DESC);
