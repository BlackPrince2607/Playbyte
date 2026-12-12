-- Likes, shares and comments on mini-game feed cards.
-- Mirrors 0008_moment_social.sql, keyed by mini_games.key instead of a moment id.
-- Apply after 0016. Additive; no backfill needed.

CREATE TABLE IF NOT EXISTS game_likes (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  game_key text NOT NULL REFERENCES mini_games (key) ON DELETE CASCADE,
  user_id uuid REFERENCES users (id) ON DELETE CASCADE,
  guest_session_id uuid REFERENCES guest_sessions (id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT game_likes_one_actor CHECK ((user_id IS NULL) <> (guest_session_id IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS game_likes_user_uidx
  ON game_likes (game_key, user_id) WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS game_likes_guest_uidx
  ON game_likes (game_key, guest_session_id) WHERE guest_session_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS game_shares (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  game_key text NOT NULL REFERENCES mini_games (key) ON DELETE CASCADE,
  user_id uuid REFERENCES users (id) ON DELETE CASCADE,
  guest_session_id uuid REFERENCES guest_sessions (id) ON DELETE CASCADE,
  channel text,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT game_shares_one_actor CHECK ((user_id IS NULL) <> (guest_session_id IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS game_shares_user_uidx
  ON game_shares (game_key, user_id) WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS game_shares_guest_uidx
  ON game_shares (game_key, guest_session_id) WHERE guest_session_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS game_comments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  game_key text NOT NULL REFERENCES mini_games (key) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  body text NOT NULL CONSTRAINT game_comments_body_len CHECK (char_length(body) BETWEEN 1 AND 280),
  status text NOT NULL DEFAULT 'visible' CONSTRAINT game_comments_status_check
    CHECK (status IN ('visible', 'hidden', 'deleted')),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS game_comments_game_idx
  ON game_comments (game_key, created_at DESC, id DESC) WHERE status = 'visible';

ALTER TABLE game_likes ENABLE ROW LEVEL SECURITY;
ALTER TABLE game_shares ENABLE ROW LEVEL SECURITY;
ALTER TABLE game_comments ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON game_likes, game_shares, game_comments FROM anon, authenticated;
