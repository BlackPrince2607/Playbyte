-- Editorial CMS: detailed audit trail, periodic audits, and manual generation requests.
-- Additive only. Existing tables and rows are unchanged.
-- Do not apply automatically; apply after 0021_content_quality.sql during a planned release.

CREATE TABLE IF NOT EXISTS editorial_audit_log (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  actor_id uuid,
  actor_label text NOT NULL,
  actor_role text,
  action text NOT NULL,
  resource text NOT NULL,
  resource_id text,
  previous_value jsonb,
  new_value jsonb,
  reason text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS editorial_audit_log_resource_idx
  ON editorial_audit_log (resource, resource_id, created_at DESC);
CREATE INDEX IF NOT EXISTS editorial_audit_log_time_idx
  ON editorial_audit_log (created_at DESC);

CREATE TABLE IF NOT EXISTS editorial_audits (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  cadence text NOT NULL CHECK (cadence IN ('daily', 'weekly', 'monthly')),
  period_start timestamptz NOT NULL,
  period_end timestamptz NOT NULL,
  findings jsonb NOT NULL DEFAULT '[]'::jsonb,
  metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
  examples jsonb NOT NULL DEFAULT '[]'::jsonb,
  admin_notes text,
  action_items jsonb NOT NULL DEFAULT '[]'::jsonb,
  owner text,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_progress', 'completed')),
  created_by uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz,
  CONSTRAINT editorial_audits_period_chk CHECK (period_end > period_start),
  CONSTRAINT editorial_audits_period_uidx UNIQUE (cadence, period_start, period_end)
);
CREATE INDEX IF NOT EXISTS editorial_audits_cadence_idx
  ON editorial_audits (cadence, period_start DESC);

CREATE TABLE IF NOT EXISTS generation_requests (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  kind text NOT NULL CHECK (kind IN ('plan', 'refresh', 'regeneration')),
  status text NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued', 'processing', 'completed', 'failed', 'cancelled')),
  category text,
  language text,
  review_id uuid REFERENCES generation_rejections (id) ON DELETE SET NULL,
  requested_by uuid,
  requested_by_label text,
  reason text,
  details jsonb NOT NULL DEFAULT '{}'::jsonb,
  result jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS generation_requests_status_idx
  ON generation_requests (status, created_at DESC);
-- At most one manual plan or refresh can be waiting or running.
CREATE UNIQUE INDEX IF NOT EXISTS generation_requests_active_manual_uidx
  ON generation_requests ((1))
  WHERE kind IN ('plan', 'refresh') AND status IN ('queued', 'processing');
CREATE UNIQUE INDEX IF NOT EXISTS generation_requests_active_review_uidx
  ON generation_requests (review_id)
  WHERE kind = 'regeneration' AND review_id IS NOT NULL AND status IN ('queued', 'processing');

ALTER TABLE editorial_audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE editorial_audits ENABLE ROW LEVEL SECURITY;
ALTER TABLE generation_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE editorial_audit_log FROM anon, authenticated;
REVOKE ALL ON TABLE editorial_audits FROM anon, authenticated;
REVOKE ALL ON TABLE generation_requests FROM anon, authenticated;
