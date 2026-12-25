-- Attach leftover history from already-converted guest sessions onto the signed-in user.
-- Does not delete guest_sessions, guest_interests, or unconverted guest rows.
-- Do not apply to production without explicit approval.
-- Unconverted guest records stay in place for a later deletion decision.

-- Responses: move when the user does not already have an answer for that moment.
UPDATE responses AS r
SET user_id = gs.converted_user_id,
    guest_session_id = NULL
FROM guest_sessions AS gs
WHERE r.guest_session_id = gs.id
  AND gs.converted_user_id IS NOT NULL
  AND NOT EXISTS (
    SELECT 1
    FROM responses AS existing
    WHERE existing.user_id = gs.converted_user_id
      AND existing.moment_id = r.moment_id
  );

UPDATE game_plays AS p
SET user_id = gs.converted_user_id,
    guest_session_id = NULL
FROM guest_sessions AS gs
WHERE p.guest_session_id = gs.id
  AND gs.converted_user_id IS NOT NULL
  AND (
    p.idempotency_key IS NULL
    OR NOT EXISTS (
      SELECT 1
      FROM game_plays AS existing
      WHERE existing.user_id = gs.converted_user_id
        AND existing.game_key = p.game_key
        AND existing.idempotency_key = p.idempotency_key
    )
  )
  AND (
    p.match_id IS NULL
    OR NOT EXISTS (
      SELECT 1
      FROM game_plays AS existing
      WHERE existing.user_id = gs.converted_user_id
        AND existing.match_id = p.match_id
    )
  )
  AND (
    p.challenge_id IS NULL
    OR NOT EXISTS (
      SELECT 1
      FROM game_plays AS existing
      WHERE existing.user_id = gs.converted_user_id
        AND existing.challenge_id = p.challenge_id
    )
  );

UPDATE game_events AS e
SET user_id = gs.converted_user_id,
    guest_session_id = NULL
FROM guest_sessions AS gs
WHERE e.guest_session_id = gs.id
  AND gs.converted_user_id IS NOT NULL;

UPDATE moment_views AS v
SET user_id = gs.converted_user_id,
    guest_session_id = NULL
FROM guest_sessions AS gs
WHERE v.guest_session_id = gs.id
  AND gs.converted_user_id IS NOT NULL
  AND NOT EXISTS (
    SELECT 1
    FROM moment_views AS existing
    WHERE existing.user_id = gs.converted_user_id
      AND existing.moment_id = v.moment_id
  );

UPDATE content_item_exposures AS x
SET user_id = gs.converted_user_id,
    guest_session_id = NULL
FROM guest_sessions AS gs
WHERE x.guest_session_id = gs.id
  AND gs.converted_user_id IS NOT NULL
  AND NOT EXISTS (
    SELECT 1
    FROM content_item_exposures AS existing
    WHERE existing.user_id = gs.converted_user_id
      AND existing.content_item_id = x.content_item_id
  );

UPDATE moment_likes AS l
SET user_id = gs.converted_user_id,
    guest_session_id = NULL
FROM guest_sessions AS gs
WHERE l.guest_session_id = gs.id
  AND gs.converted_user_id IS NOT NULL
  AND NOT EXISTS (
    SELECT 1
    FROM moment_likes AS existing
    WHERE existing.user_id = gs.converted_user_id
      AND existing.moment_id = l.moment_id
  );

UPDATE moment_shares AS s
SET user_id = gs.converted_user_id,
    guest_session_id = NULL
FROM guest_sessions AS gs
WHERE s.guest_session_id = gs.id
  AND gs.converted_user_id IS NOT NULL
  AND NOT EXISTS (
    SELECT 1
    FROM moment_shares AS existing
    WHERE existing.user_id = gs.converted_user_id
      AND existing.moment_id = s.moment_id
  );

UPDATE share_cards AS c
SET user_id = gs.converted_user_id,
    guest_session_id = NULL
FROM guest_sessions AS gs
WHERE c.guest_session_id = gs.id
  AND gs.converted_user_id IS NOT NULL;

UPDATE choice_votes AS v
SET user_id = gs.converted_user_id,
    guest_session_id = NULL
FROM guest_sessions AS gs
WHERE v.guest_session_id = gs.id
  AND gs.converted_user_id IS NOT NULL;
