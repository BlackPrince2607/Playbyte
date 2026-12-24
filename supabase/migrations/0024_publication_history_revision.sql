-- Singleton publication-history revision for duplicate-detection caches.
-- Additive. Safe for the currently deployed API, which does not read this table.
-- Apply before deploying the API that reads publication_history_state.
-- Do not apply automatically to production.
-- This repository stores schema in supabase/migrations rather than Alembic.
-- Apply this file as a single transactional migration.

CREATE TABLE IF NOT EXISTS publication_history_state (
  singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
  revision bigint NOT NULL DEFAULT 1,
  inserts bigint NOT NULL DEFAULT 0,
  mutations bigint NOT NULL DEFAULT 0,
  updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE publication_history_state ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    REVOKE ALL ON TABLE publication_history_state FROM anon;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
    REVOKE ALL ON TABLE publication_history_state FROM authenticated;
  END IF;
END $$;

-- One-time count of the existing archive. Later inserts and mutations are
-- maintained by the trigger below.
INSERT INTO publication_history_state (singleton, revision, inserts, mutations)
SELECT true, 1, COUNT(*)::bigint, 0
FROM moments
ON CONFLICT (singleton) DO NOTHING;

CREATE OR REPLACE FUNCTION bump_publication_history_state()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
  current_xid xid := pg_catalog.pg_current_xact_id()::xid;
  updated integer;
BEGIN
  IF TG_OP = 'INSERT' THEN
    UPDATE publication_history_state
       SET revision = revision + 1,
           inserts = inserts + 1,
           updated_at = now()
     WHERE singleton;
    GET DIAGNOSTICS updated = ROW_COUNT;
    IF updated <> 1 THEN
      RAISE EXCEPTION 'publication_history_state singleton is missing';
    END IF;
    RETURN NEW;
  END IF;

  IF TG_OP = 'DELETE' THEN
    UPDATE publication_history_state
       SET revision = revision + 1,
           mutations = mutations + 1,
           updated_at = now()
     WHERE singleton;
    GET DIAGNOSTICS updated = ROW_COUNT;
    IF updated <> 1 THEN
      RAISE EXCEPTION 'publication_history_state singleton is missing';
    END IF;
    RETURN OLD;
  END IF;

  -- UPDATE of a duplicate-detection field.
  IF OLD.prompt IS NOT DISTINCT FROM NEW.prompt
     AND OLD.prompt_hi IS NOT DISTINCT FROM NEW.prompt_hi
     AND OLD.content_lang IS NOT DISTINCT FROM NEW.content_lang
     AND OLD.content_concept_id IS NOT DISTINCT FROM NEW.content_concept_id
     AND OLD.topic_id IS NOT DISTINCT FROM NEW.topic_id
     AND OLD.status IS NOT DISTINCT FROM NEW.status THEN
    RETURN NEW;
  END IF;

  -- Inserts commonly UPDATE the new row in the same transaction to attach
  -- concept/topic metadata. Count that as an insert-side revision, not a
  -- mutation of previously cached history.
  IF OLD.xmin = current_xid THEN
    UPDATE publication_history_state
       SET revision = revision + 1,
           updated_at = now()
     WHERE singleton;
  ELSE
    UPDATE publication_history_state
       SET revision = revision + 1,
           mutations = mutations + 1,
           updated_at = now()
     WHERE singleton;
  END IF;
  GET DIAGNOSTICS updated = ROW_COUNT;
  IF updated <> 1 THEN
    RAISE EXCEPTION 'publication_history_state singleton is missing';
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS moments_publication_history_revision ON moments;
CREATE TRIGGER moments_publication_history_revision
AFTER INSERT OR DELETE OR UPDATE OF prompt, prompt_hi, content_lang, content_concept_id, topic_id, status
ON moments
FOR EACH ROW
EXECUTE FUNCTION bump_publication_history_state();

-- Rollback:
-- Deploy the previous API first. The revision-aware API fails closed without this table.
-- Then run:
-- DROP TRIGGER IF EXISTS moments_publication_history_revision ON moments;
-- DROP FUNCTION IF EXISTS bump_publication_history_state();
-- DROP TABLE IF EXISTS publication_history_state;
