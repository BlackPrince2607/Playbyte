-- Feed freshness: remember which cards a viewer already saw, and allow trailer video on a poll.
-- Apply before deploying the API that ranks unseen cards first.

ALTER TABLE moments
  ADD COLUMN IF NOT EXISTS prompt_video_url text;

CREATE TABLE IF NOT EXISTS moment_views (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  moment_id uuid NOT NULL REFERENCES moments (id) ON DELETE CASCADE,
  user_id uuid REFERENCES users (id) ON DELETE CASCADE,
  guest_session_id uuid REFERENCES guest_sessions (id) ON DELETE CASCADE,
  seen_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT moment_views_one_actor CHECK ((user_id IS NULL) <> (guest_session_id IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS moment_views_user_uidx
  ON moment_views (moment_id, user_id) WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS moment_views_guest_uidx
  ON moment_views (moment_id, guest_session_id) WHERE guest_session_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS moment_views_user_seen_idx
  ON moment_views (user_id, seen_at DESC) WHERE user_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS moment_views_guest_seen_idx
  ON moment_views (guest_session_id, seen_at DESC) WHERE guest_session_id IS NOT NULL;

ALTER TABLE moment_views ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE moment_views FROM anon, authenticated;
