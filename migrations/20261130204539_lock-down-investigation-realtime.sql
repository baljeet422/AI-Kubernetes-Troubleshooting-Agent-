-- =====================================================================
-- Lock down live investigation progress (realtime) to the investigation owner.
--
-- Before this migration any client holding the public anon key could subscribe
-- to `investigation:<id>` (and read progress, including the root cause) and
-- publish fake progress events into it.
--
-- After it:
--   * Only signed-in users can subscribe, and only to investigations they own
--     (or to a brand-new id that nobody has written to yet, which is the moment
--     the dashboard subscribes, right before starting the run).
--   * Clients cannot publish at all. Only the database trigger
--     (realtime.publish, SECURITY DEFINER) sends progress events.
--   * Nobody can write progress or history rows for an investigation that
--     another user already owns.
--
-- Note: enabling RLS on realtime.channels / realtime.messages denies every
-- channel pattern without a policy. Add a policy here when adding new channels.
-- =====================================================================

-- ---------- Ownership helper -------------------------------------------------
-- SECURITY DEFINER so it sees every row (the tables' own RLS would otherwise
-- hide other users' rows and make "nobody owns it yet" look true).
CREATE OR REPLACE FUNCTION public.investigation_owner(p_id uuid)
RETURNS uuid
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
  SELECT COALESCE(
    (SELECT p.user_id FROM public.investigation_progress p
      WHERE p.investigation_id = p_id ORDER BY p.id LIMIT 1),
    (SELECT i.user_id FROM public.investigations i WHERE i.id = p_id)
  );
$$;

-- True when the caller may follow channel `investigation:<id>`.
CREATE OR REPLACE FUNCTION public.can_follow_investigation(p_channel text)
RETURNS boolean
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
  v_id_text text := split_part(coalesce(p_channel, ''), ':', 2);
  v_owner uuid;
BEGIN
  IF (SELECT auth.uid()) IS NULL THEN
    RETURN false;
  END IF;
  IF v_id_text !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
    RETURN false;
  END IF;
  v_owner := public.investigation_owner(v_id_text::uuid);
  RETURN v_owner IS NULL OR v_owner = (SELECT auth.uid());
END;
$$;

REVOKE ALL ON FUNCTION public.investigation_owner(uuid) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.can_follow_investigation(text) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.investigation_owner(uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.can_follow_investigation(text) TO authenticated;

-- ---------- Realtime: subscribe only to your own investigations ---------------
ALTER TABLE realtime.channels ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS investigation_owner_can_subscribe ON realtime.channels;
CREATE POLICY investigation_owner_can_subscribe ON realtime.channels
  FOR SELECT TO authenticated
  USING (
    pattern = 'investigation:%'
    AND public.can_follow_investigation(realtime.channel_name())
  );

-- ---------- Realtime: clients may not publish ----------------------------------
-- No INSERT policy for anon/authenticated means client publishes are rejected.
-- The progress trigger still publishes through realtime.publish (SECURITY DEFINER).
ALTER TABLE realtime.messages ENABLE ROW LEVEL SECURITY;

-- ---------- Ownership guard on writes -------------------------------------------
CREATE OR REPLACE FUNCTION public.guard_investigation_owner()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
  v_id uuid;
  v_owner uuid;
BEGIN
  IF TG_TABLE_NAME = 'investigation_progress' THEN
    v_id := NEW.investigation_id;
  ELSE
    v_id := NEW.id;
  END IF;
  v_owner := public.investigation_owner(v_id);
  IF v_owner IS NOT NULL AND v_owner IS DISTINCT FROM NEW.user_id THEN
    RAISE EXCEPTION 'investigation % belongs to another user', v_id
      USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS investigation_progress_guard_owner ON public.investigation_progress;
CREATE TRIGGER investigation_progress_guard_owner
  BEFORE INSERT ON public.investigation_progress
  FOR EACH ROW EXECUTE FUNCTION public.guard_investigation_owner();

DROP TRIGGER IF EXISTS investigations_guard_owner ON public.investigations;
CREATE TRIGGER investigations_guard_owner
  BEFORE INSERT ON public.investigations
  FOR EACH ROW EXECUTE FUNCTION public.guard_investigation_owner();
