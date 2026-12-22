-- Topic lifecycle, category expiry policies, generation runs, rejection tracking,
-- moment metadata, interaction details, and game question exposure.
-- Requires 0018_feed_views_video.sql (moment_views and moments.prompt_video_url).
-- Apply 0018 before this migration.
-- Additive only: existing rows keep null metadata and remain readable.

CREATE TABLE IF NOT EXISTS content_category_policies (
  category_slug text PRIMARY KEY,
  validity_hours integer CHECK (validity_hours IS NULL OR validity_hours > 0),
  expiry_mode text NOT NULL DEFAULT 'time'
    CHECK (expiry_mode IN ('time', 'event', 'inventory', 'evergreen')),
  min_quality real NOT NULL DEFAULT 0.5 CHECK (min_quality >= 0 AND min_quality <= 1),
  evergreen_allowed boolean NOT NULL DEFAULT false,
  updated_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO content_category_policies
  (category_slug, validity_hours, expiry_mode, min_quality, evergreen_allowed)
VALUES
  ('cricket', 24, 'event', 0.5, false),
  ('football', 24, 'event', 0.5, false),
  ('bollywood', 72, 'event', 0.5, false),
  ('tv-serials', 48, 'event', 0.5, false),
  ('kpop', 48, 'event', 0.5, false),
  ('indian-foods', 168, 'time', 0.5, true),
  ('general-knowledge', NULL, 'evergreen', 0.5, true),
  ('boys-girls', 72, 'time', 0.5, true),
  ('mythology', NULL, 'evergreen', 0.5, true),
  ('math-puzzles', NULL, 'inventory', 0.5, true),
  ('word-puzzles', NULL, 'inventory', 0.5, true),
  ('maths', NULL, 'inventory', 0.5, true),
  ('memory-games', NULL, 'inventory', 0.5, true),
  ('news', 12, 'time', 0.5, false)
ON CONFLICT (category_slug) DO NOTHING;

CREATE TABLE IF NOT EXISTS generation_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  status text NOT NULL DEFAULT 'running'
    CHECK (status IN ('running', 'published', 'failed', 'partial')),
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  candidates integer NOT NULL DEFAULT 0,
  published integer NOT NULL DEFAULT 0,
  rejected integer NOT NULL DEFAULT 0,
  notes text
);

CREATE TABLE IF NOT EXISTS content_topics (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  topic_key text NOT NULL UNIQUE,
  topic_name text NOT NULL,
  category text NOT NULL,
  source_type text NOT NULL,
  source_reference text,
  source_published_at timestamptz,
  discovered_at timestamptz NOT NULL DEFAULT now(),
  last_verified_at timestamptz,
  topic_status text NOT NULL DEFAULT 'DISCOVERED'
    CHECK (topic_status IN ('DISCOVERED', 'VERIFIED', 'ACTIVE', 'EXPIRING', 'EXPIRED', 'INVALIDATED', 'ARCHIVED')),
  freshness_score real NOT NULL DEFAULT 0 CHECK (freshness_score >= 0 AND freshness_score <= 1),
  relevance_score real NOT NULL DEFAULT 0 CHECK (relevance_score >= 0 AND relevance_score <= 1),
  content_class text NOT NULL DEFAULT 'opinion'
    CHECK (content_class IN ('trending', 'current_event', 'evergreen', 'opinion', 'educational')),
  expires_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS content_topics_status_expiry_idx
  ON content_topics (topic_status, expires_at);
CREATE INDEX IF NOT EXISTS content_topics_category_idx
  ON content_topics (category, topic_status);

CREATE TABLE IF NOT EXISTS content_topic_history (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  topic_id uuid NOT NULL REFERENCES content_topics (id) ON DELETE CASCADE,
  source_reference text,
  headline text NOT NULL,
  source_published_at timestamptz,
  observed_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS content_topic_history_topic_idx
  ON content_topic_history (topic_id, observed_at DESC);

CREATE TABLE IF NOT EXISTS generation_rejections (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  generation_run_id uuid REFERENCES generation_runs (id) ON DELETE SET NULL,
  category text,
  language text,
  prompt text,
  stage text NOT NULL,
  reason text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS generation_rejections_run_idx
  ON generation_rejections (generation_run_id, created_at);

ALTER TABLE moments
  ADD COLUMN IF NOT EXISTS topic_id uuid REFERENCES content_topics (id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS content_concept_id text,
  ADD COLUMN IF NOT EXISTS generation_batch_id uuid REFERENCES generation_runs (id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS source_reference text,
  ADD COLUMN IF NOT EXISTS quality_score real,
  ADD COLUMN IF NOT EXISTS last_verified_at timestamptz,
  ADD COLUMN IF NOT EXISTS content_class text;

CREATE INDEX IF NOT EXISTS moments_ends_at_idx ON moments (ends_at);
CREATE INDEX IF NOT EXISTS moments_topic_id_idx ON moments (topic_id);
CREATE INDEX IF NOT EXISTS moments_concept_idx ON moments (content_concept_id);
CREATE INDEX IF NOT EXISTS moments_batch_idx ON moments (generation_batch_id);

ALTER TABLE moment_views
  ADD COLUMN IF NOT EXISTS interaction_status text NOT NULL DEFAULT 'SEEN'
    CHECK (interaction_status IN ('FETCHED', 'SEEN', 'SKIPPED', 'ANSWERED')),
  ADD COLUMN IF NOT EXISTS first_seen_at timestamptz,
  ADD COLUMN IF NOT EXISTS last_seen_at timestamptz,
  ADD COLUMN IF NOT EXISTS skipped_at timestamptz,
  ADD COLUMN IF NOT EXISTS answered_at timestamptz,
  ADD COLUMN IF NOT EXISTS impression_count integer NOT NULL DEFAULT 1;

UPDATE moment_views
SET first_seen_at = COALESCE(first_seen_at, seen_at),
    last_seen_at = COALESCE(last_seen_at, seen_at)
WHERE first_seen_at IS NULL OR last_seen_at IS NULL;

ALTER TABLE content_items
  ADD COLUMN IF NOT EXISTS content_concept_id text,
  ADD COLUMN IF NOT EXISTS expires_at timestamptz;
CREATE INDEX IF NOT EXISTS content_items_concept_idx ON content_items (content_concept_id);
CREATE INDEX IF NOT EXISTS content_items_expires_idx ON content_items (expires_at);

CREATE TABLE IF NOT EXISTS content_item_exposures (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  content_item_id text NOT NULL REFERENCES content_items (id) ON DELETE CASCADE,
  content_concept_id text,
  game_key text,
  user_id uuid REFERENCES users (id) ON DELETE CASCADE,
  guest_session_id uuid REFERENCES guest_sessions (id) ON DELETE CASCADE,
  exposure_status text NOT NULL DEFAULT 'SEEN'
    CHECK (exposure_status IN ('SEEN', 'COMPLETED')),
  first_seen_at timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz,
  CONSTRAINT content_item_exposures_one_actor CHECK ((user_id IS NULL) <> (guest_session_id IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS content_item_exposures_user_uidx
  ON content_item_exposures (content_item_id, user_id) WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS content_item_exposures_guest_uidx
  ON content_item_exposures (content_item_id, guest_session_id) WHERE guest_session_id IS NOT NULL;

ALTER TABLE content_category_policies ENABLE ROW LEVEL SECURITY;
ALTER TABLE generation_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE content_topics ENABLE ROW LEVEL SECURITY;
ALTER TABLE content_topic_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE generation_rejections ENABLE ROW LEVEL SECURITY;
ALTER TABLE content_item_exposures ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE content_category_policies FROM anon, authenticated;
REVOKE ALL ON TABLE generation_runs FROM anon, authenticated;
REVOKE ALL ON TABLE content_topics FROM anon, authenticated;
REVOKE ALL ON TABLE content_topic_history FROM anon, authenticated;
REVOKE ALL ON TABLE generation_rejections FROM anon, authenticated;
REVOKE ALL ON TABLE content_item_exposures FROM anon, authenticated;
