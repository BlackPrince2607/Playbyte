-- Demand-aware inventory settings and generation-run attribution.
-- Requires 0019_content_intelligence.sql. Additive only.

ALTER TABLE content_category_policies
  ADD COLUMN IF NOT EXISTS min_inventory integer NOT NULL DEFAULT 6 CHECK (min_inventory >= 0),
  ADD COLUMN IF NOT EXISTS target_inventory integer NOT NULL DEFAULT 12 CHECK (target_inventory >= 0),
  ADD COLUMN IF NOT EXISTS max_inventory integer NOT NULL DEFAULT 24 CHECK (max_inventory >= 0),
  ADD COLUMN IF NOT EXISTS generation_batch_size integer NOT NULL DEFAULT 4 CHECK (generation_batch_size > 0),
  ADD COLUMN IF NOT EXISTS category_priority real NOT NULL DEFAULT 1 CHECK (category_priority >= 0),
  ADD COLUMN IF NOT EXISTS cooldown_hours integer NOT NULL DEFAULT 4 CHECK (cooldown_hours >= 0),
  ADD COLUMN IF NOT EXISTS freshness_hours integer;

ALTER TABLE generation_runs
  ADD COLUMN IF NOT EXISTS category text,
  ADD COLUMN IF NOT EXISTS language text,
  ADD COLUMN IF NOT EXISTS trigger_reason text,
  ADD COLUMN IF NOT EXISTS estimated_cost_usd real,
  ADD COLUMN IF NOT EXISTS model_calls integer NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS generation_runs_category_language_idx
  ON generation_runs (category, language, started_at DESC);

ALTER TABLE content_category_policies ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE content_category_policies FROM anon, authenticated;
ALTER TABLE generation_runs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE generation_runs FROM anon, authenticated;
