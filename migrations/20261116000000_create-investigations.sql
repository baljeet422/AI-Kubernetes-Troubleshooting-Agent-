-- =====================================================================
-- AI Kubernetes Agent - InsForge schema
--   * investigations           : investigation history (one row per run)
--   * investigation_progress   : step updates, broadcast over realtime
--   * realtime channel         : investigation:<investigation_id>
--
-- Apply with the InsForge CLI (from the repo root, after `npx -y @insforge/cli link`):
--   npx -y @insforge/cli db migrations up --all
-- or paste this file into the SQL editor of the InsForge dashboard.
-- =====================================================================

-- ---------- Investigation history ----------
GRANT USAGE ON SCHEMA public TO authenticated;

CREATE TABLE IF NOT EXISTS public.investigations (
  id               uuid PRIMARY KEY,
  user_id          uuid NOT NULL DEFAULT auth.uid() REFERENCES auth.users(id) ON DELETE CASCADE,
  created_at       timestamptz NOT NULL DEFAULT now(),
  cluster_context  text NOT NULL,
  namespace        text NOT NULL DEFAULT 'all',
  status           text NOT NULL CHECK (status IN ('healthy', 'issue_found', 'failed')),
  root_cause       text,
  category         text,
  confidence       integer CHECK (confidence BETWEEN 0 AND 100),
  duration_ms      integer,
  diagnosis        jsonb
);

CREATE INDEX IF NOT EXISTS investigations_user_created_idx
  ON public.investigations (user_id, created_at DESC);

ALTER TABLE public.investigations ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS investigations_select_own ON public.investigations;
CREATE POLICY investigations_select_own ON public.investigations
  FOR SELECT TO authenticated
  USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS investigations_insert_own ON public.investigations;
CREATE POLICY investigations_insert_own ON public.investigations
  FOR INSERT TO authenticated
  WITH CHECK (user_id = (SELECT auth.uid()));

-- History is append-only for users: only read + insert.
REVOKE ALL ON public.investigations FROM anon;
REVOKE UPDATE, DELETE ON public.investigations FROM authenticated;
GRANT SELECT, INSERT ON public.investigations TO authenticated;

-- ---------- Realtime progress ----------
CREATE TABLE IF NOT EXISTS public.investigation_progress (
  id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  investigation_id  uuid NOT NULL,
  user_id           uuid NOT NULL DEFAULT auth.uid() REFERENCES auth.users(id) ON DELETE CASCADE,
  step              text NOT NULL,
  label             text,
  status            text NOT NULL,
  message           text,
  created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS investigation_progress_inv_idx
  ON public.investigation_progress (investigation_id, id);
CREATE INDEX IF NOT EXISTS investigation_progress_user_idx
  ON public.investigation_progress (user_id);

ALTER TABLE public.investigation_progress ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS progress_select_own ON public.investigation_progress;
CREATE POLICY progress_select_own ON public.investigation_progress
  FOR SELECT TO authenticated
  USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS progress_insert_own ON public.investigation_progress;
CREATE POLICY progress_insert_own ON public.investigation_progress
  FOR INSERT TO authenticated
  WITH CHECK (user_id = (SELECT auth.uid()));

REVOKE ALL ON public.investigation_progress FROM anon;
REVOKE UPDATE, DELETE ON public.investigation_progress FROM authenticated;
GRANT SELECT, INSERT ON public.investigation_progress TO authenticated;

-- Broadcast every progress row to channel investigation:<id>, event "progress"
CREATE OR REPLACE FUNCTION public.publish_investigation_progress()
RETURNS TRIGGER AS $$
BEGIN
  PERFORM realtime.publish(
    'investigation:' || NEW.investigation_id::text,
    'progress',
    jsonb_build_object(
      'investigation_id', NEW.investigation_id,
      'step', NEW.step,
      'label', NEW.label,
      'status', NEW.status,
      'message', NEW.message,
      'created_at', NEW.created_at
    )
  );
  RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp;

DROP TRIGGER IF EXISTS investigation_progress_publish ON public.investigation_progress;
CREATE TRIGGER investigation_progress_publish
  AFTER INSERT ON public.investigation_progress
  FOR EACH ROW EXECUTE FUNCTION public.publish_investigation_progress();

-- Realtime channel pattern
INSERT INTO realtime.channels (pattern, description, enabled)
VALUES ('investigation:%', 'Live Kubernetes investigation progress', true)
ON CONFLICT (pattern) DO UPDATE
SET description = EXCLUDED.description,
    enabled = EXCLUDED.enabled;
