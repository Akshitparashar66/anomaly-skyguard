-- SkyGuard row-level security
--
-- WHY THIS IS NOT OPTIONAL ON SUPABASE
-- Supabase publishes every table in the `public` schema through PostgREST,
-- reachable with the project's anon key. That key is public by design -- it
-- ships inside browser bundles. So without RLS, anyone holding it can read the
-- full alert history and, worse, UPDATE or DELETE rows in it. Enabling RLS with
-- no policy is default-deny, which closes that hole outright.
--
-- HOW THE PIPELINE KEEPS WORKING
-- FastAPI connects as `postgres`, which OWNS these tables. Postgres exempts a
-- table's owner from its own RLS policies unless FORCE ROW LEVEL SECURITY is
-- set, and we deliberately do not set it. So the ingestion pipeline reads and
-- writes exactly as before -- the policies below constrain the PostgREST roles
-- (`anon`, `authenticated`), not the backend.
--
-- Idempotent: safe to re-run.

-- ---------------------------------------------------------------------------
-- 1. Default deny on every table
-- ---------------------------------------------------------------------------
ALTER TABLE public.stations       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.readings       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.anomaly_scores ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.alerts         ENABLE ROW LEVEL SECURITY;

-- ---------------------------------------------------------------------------
-- 2. Strip the blanket grants Supabase hands the public roles
-- ---------------------------------------------------------------------------
REVOKE ALL ON public.stations,       public.readings,
              public.anomaly_scores, public.alerts
  FROM anon, authenticated;

-- anon (nobody logged in) gets nothing at all -- not even SELECT.
-- An unauthenticated caller should not be able to enumerate station health.

-- ---------------------------------------------------------------------------
-- 3. An authenticated operator may READ the monitoring data
-- ---------------------------------------------------------------------------
GRANT SELECT ON public.stations, public.readings,
                public.anomaly_scores, public.alerts
  TO authenticated;

DROP POLICY IF EXISTS operators_read_stations ON public.stations;
CREATE POLICY operators_read_stations ON public.stations
  FOR SELECT TO authenticated USING (true);

DROP POLICY IF EXISTS operators_read_readings ON public.readings;
CREATE POLICY operators_read_readings ON public.readings
  FOR SELECT TO authenticated USING (true);

DROP POLICY IF EXISTS operators_read_scores ON public.anomaly_scores;
CREATE POLICY operators_read_scores ON public.anomaly_scores
  FOR SELECT TO authenticated USING (true);

DROP POLICY IF EXISTS operators_read_alerts ON public.alerts;
CREATE POLICY operators_read_alerts ON public.alerts
  FOR SELECT TO authenticated USING (true);

-- ---------------------------------------------------------------------------
-- 4. An operator may triage an alert -- and nothing more
-- ---------------------------------------------------------------------------
-- DESIGN_NOTES.md: "Override ... never deletes the record -- status becomes
-- Overridden". Enforce that at the database rather than trusting the UI.
--
-- Column-level GRANT is the right tool here: an RLS policy can gate WHICH ROWS
-- are writable but not WHICH COLUMNS, so a row-only rule would still let an
-- operator rewrite anomaly_score or likely_cause and launder the evidence.
GRANT UPDATE (acknowledged, status, training_signal) ON public.alerts
  TO authenticated;

DROP POLICY IF EXISTS operators_triage_alerts ON public.alerts;
CREATE POLICY operators_triage_alerts ON public.alerts
  FOR UPDATE TO authenticated
  USING (status <> 'overridden')            -- a closed alert stays closed
  WITH CHECK (status IN ('open', 'acknowledged', 'overridden'));

-- ---------------------------------------------------------------------------
-- 5. No DELETE policy anywhere, and no INSERT policy for operators
-- ---------------------------------------------------------------------------
-- Absence is the enforcement: with RLS enabled, an operation with no matching
-- policy is refused. Readings and scores are machine-generated observations and
-- an operator has no business writing or erasing them. The audit trail is the
-- product -- an alert that can be deleted is an alert that can be covered up.

-- ---------------------------------------------------------------------------
-- 6. Verification
-- ---------------------------------------------------------------------------
-- Expect: rowsecurity = true on all four tables.
--   SELECT tablename, rowsecurity FROM pg_tables
--    WHERE schemaname = 'public' ORDER BY tablename;
--
-- Expect: zero rows, not an error, when impersonating a logged-in operator
-- against a table they may read but whose policy filters everything:
--   SET LOCAL ROLE authenticated; SELECT count(*) FROM alerts; RESET ROLE;
--
-- Expect: permission denied for anon:
--   SET LOCAL ROLE anon; SELECT count(*) FROM alerts; RESET ROLE;
