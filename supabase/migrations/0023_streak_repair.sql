-- Remember the streak that was lost when a missed day reset it,
-- so the user can restore that streak with coins on the same day.

ALTER TABLE user_streaks
  ADD COLUMN IF NOT EXISTS lost_count integer NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS lost_on date;

ALTER TABLE user_streaks
  DROP CONSTRAINT IF EXISTS user_streaks_lost_count_chk;

ALTER TABLE user_streaks
  ADD CONSTRAINT user_streaks_lost_count_chk CHECK (lost_count >= 0);
