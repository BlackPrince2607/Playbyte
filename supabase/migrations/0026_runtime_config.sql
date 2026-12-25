-- Remotely configurable runtime settings with revision history.
-- Additive only. Safe defaults remain in application code if this migration is not applied.
-- Do not apply to production without explicit approval.

CREATE TABLE IF NOT EXISTS runtime_config (
  id smallint PRIMARY KEY CHECK (id = 1),
  revision integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
  payload jsonb NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by text
);

CREATE TABLE IF NOT EXISTS runtime_config_revisions (
  revision integer PRIMARY KEY CHECK (revision >= 1),
  payload jsonb NOT NULL,
  actor_id text,
  reason text,
  created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE runtime_config ENABLE ROW LEVEL SECURITY;
ALTER TABLE runtime_config_revisions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE runtime_config FROM anon, authenticated;
REVOKE ALL ON TABLE runtime_config_revisions FROM anon, authenticated;
