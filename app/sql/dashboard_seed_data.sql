-- ===========================================================================
-- Dashboard sample data
-- ---------------------------------------------------------------------------
-- Reproduces the exact numbers from the dashboard screenshot so the
-- /api/v1/dashboard/summary endpoint can be tested end to end.
--
--   Window            : 2026-09-30 .. 2026-10-06 (7 days, Asia/Kolkata)
--   Total leads       : 12,458   (8,921 called = 71.6%, 3,537 not called = 28.4%)
--   Call attempts     : 8,921 = answered 6,384 + no answer 1,420 + busy/failed 1,117
--   Call outcomes     : interested 1,842 + not interested 4,542 (= answered 6,384)
--                       + no answer 1,420 + busy/failed 1,117
--   Daily attempts    : Sep30 1300 | Oct1 1480 | Oct2 1370 | Oct3 1510
--                       Oct4 1490 | Oct5 921  | Oct6 850
--
-- Every sample row is tagged (batch name 'DASHBOARD_SAMPLE_BATCH', customer
-- ids 'DSC-xxxxx', provider call ids 'SMDASH-xxxxxx'), so section 1 removes a
-- previous run before anything is inserted: the script is safe to re-run.
--
-- Run it with:
--   psql -U postgres -d customercalling -f app/sql/dashboard_seed_data.sql
-- or paste it into pgAdmin / DBeaver in one go.
--
-- Then call the API with an explicit window (the default window is the last
-- 7 days ending today, which would not include 2026-09-30):
--   POST /api/v1/dashboard/summary
--   { "start_date": "2026-09-30", "end_date": "2026-10-06" }
-- ===========================================================================

\set ON_ERROR_STOP on

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. Remove a previous run of this script (children first)
-- ---------------------------------------------------------------------------
DELETE FROM calls           WHERE provider_call_id LIKE 'SMDASH-%';
DELETE FROM leads           WHERE notes = 'dashboard sample data';
DELETE FROM customer_details WHERE customer_id LIKE 'DSC-%';
DELETE FROM calling_batches WHERE batch_name = 'DASHBOARD_SAMPLE_BATCH';

-- ---------------------------------------------------------------------------
-- 2. Lookup values the script depends on (only inserted when missing, so a
--    database that already ran migration 002 is left untouched)
-- ---------------------------------------------------------------------------
INSERT INTO lookup_values (lookup_type, code, lookup_name, display_order, is_active)
SELECT v.lookup_type, v.code, v.lookup_name, v.display_order, true
FROM (VALUES
    ('BATCH_STATUS', 'READY',    'Ready',     1),
    ('LEAD_STATUS',  'NEW',      'New',       1),
    ('LEAD_STATUS',  'CALLING',  'Calling',   2),
    ('CALL_TYPE',    'AI',       'AI Call',   1),
    ('CALL_STATUS',  'ANSWERED',    'Answered',    1),
    ('CALL_STATUS',  'NO_ANSWER',   'No Answer',   2),
    ('CALL_STATUS',  'BUSY',        'Busy',        3),
    ('CALL_STATUS',  'FAILED',      'Failed',      4),
    ('CALL_STATUS',  'COMPLETED',   'Completed',   5),
    ('CALL_STATUS',  'IN_PROGRESS', 'In Progress', 6),
    ('CALL_STATUS',  'RINGING',     'Ringing',     7),
    ('CALL_STATUS',  'CANCELED',    'Canceled',    8),
    ('CALL_OUTCOME', 'INTERESTED',     'Interested',     1),
    ('CALL_OUTCOME', 'NOT_INTERESTED', 'Not Interested', 2),
    ('CALL_OUTCOME', 'CALLBACK',       'Callback',       3),
    ('CALL_OUTCOME', 'WRONG_NUMBER',   'Wrong Number',   4),
    ('CALL_OUTCOME', 'UNCLEAR',        'Unclear',        5)
) AS v(lookup_type, code, lookup_name, display_order)
ON CONFLICT (lookup_type, code) DO NOTHING;

-- ---------------------------------------------------------------------------
-- 3. One calling batch that owns every sample row
-- ---------------------------------------------------------------------------
INSERT INTO property_projects (project_code, project_name, locality)
VALUES ('DASHBOARD_SAMPLE', 'Dashboard Sample Project (Hyderabad)', 'Hyderabad')
ON CONFLICT (project_code) DO NOTHING;

INSERT INTO calling_batches
    (batch_name, source_file, max_attempts, retry_after_minutes, status_id, property_project_id,
     total_records, valid_records, error_records, started_at)
VALUES
    ('DASHBOARD_SAMPLE_BATCH', 'dashboard_sample_data.sql', 5, 30,
     (SELECT lookup_id FROM lookup_values
       WHERE lookup_type = 'BATCH_STATUS' AND code = 'READY'),
     (SELECT property_project_id FROM property_projects WHERE project_code = 'DASHBOARD_SAMPLE'),
     12458, 12458, 0, now());

-- ---------------------------------------------------------------------------
-- 4. 12,458 customers  ->  5. 12,458 leads (all status NEW for now)
-- ---------------------------------------------------------------------------
INSERT INTO customer_details
    (batch_id, customer_id, first_name, last_name, primary_phone, email, occupation)
SELECT
    (SELECT batch_id FROM calling_batches WHERE batch_name = 'DASHBOARD_SAMPLE_BATCH'),
    'DSC-' || lpad(g::text, 5, '0'),
    'Sample' || g,
    'Customer' || g,
    '+9198765' || lpad(g::text, 5, '0'),
    'dsample' || g || '@example.com',
    'Service'
FROM generate_series(1, 12458) AS g;

INSERT INTO leads
    (customer_id, calling_batch_id, status_id, requested_amount, notes)
SELECT
    'DSC-' || lpad(g::text, 5, '0'),
    (SELECT batch_id FROM calling_batches WHERE batch_name = 'DASHBOARD_SAMPLE_BATCH'),
    (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'LEAD_STATUS' AND code = 'NEW'),
    25000 + (g % 40) * 25000,
    'dashboard sample data'
FROM generate_series(1, 12458) AS g;

-- ---------------------------------------------------------------------------
-- 6. 8,921 calls inside the window -- one call per lead for leads 1..8921,
--    which is what makes "call attempted" (8,921) equal "total call attempts"
--    exactly as in the screenshot.
--
--    spec(day, bucket, n) holds the whole dataset in 35 rows; each row is
--    expanded with generate_series, so those numbers are the single place to
--    tune if you want a different shape.
-- ---------------------------------------------------------------------------
WITH ids AS (
    SELECT
        (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'CALL_TYPE'    AND code = 'AI')              AS call_type_ai,
        (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'CALL_STATUS'  AND code = 'ANSWERED')       AS st_answered,
        (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'CALL_STATUS'  AND code = 'NO_ANSWER')      AS st_no_answer,
        (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'CALL_STATUS'  AND code = 'BUSY')           AS st_busy,
        (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'CALL_STATUS'  AND code = 'FAILED')         AS st_failed,
        (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'CALL_OUTCOME' AND code = 'INTERESTED')     AS oc_interested,
        (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'CALL_OUTCOME' AND code = 'NOT_INTERESTED') AS oc_not_interested
),
batch AS (
    SELECT batch_id FROM calling_batches WHERE batch_name = 'DASHBOARD_SAMPLE_BATCH'
),
spec(day, bucket, n) AS (
    VALUES
        ('2026-09-30'::date, 'interested',     267),
        ('2026-09-30'::date, 'not_interested', 659),
        ('2026-09-30'::date, 'no_answer',      209),
        ('2026-09-30'::date, 'busy',            91),
        ('2026-09-30'::date, 'failed',          74),

        ('2026-10-01'::date, 'interested',     306),
        ('2026-10-01'::date, 'not_interested', 754),
        ('2026-10-01'::date, 'no_answer',      235),
        ('2026-10-01'::date, 'busy',           102),
        ('2026-10-01'::date, 'failed',          83),

        ('2026-10-02'::date, 'interested',     283),
        ('2026-10-02'::date, 'not_interested', 698),
        ('2026-10-02'::date, 'no_answer',      218),
        ('2026-10-02'::date, 'busy',            94),
        ('2026-10-02'::date, 'failed',          77),

        ('2026-10-03'::date, 'interested',     312),
        ('2026-10-03'::date, 'not_interested', 769),
        ('2026-10-03'::date, 'no_answer',      240),
        ('2026-10-03'::date, 'busy',           104),
        ('2026-10-03'::date, 'failed',          85),

        ('2026-10-04'::date, 'interested',     308),
        ('2026-10-04'::date, 'not_interested', 759),
        ('2026-10-04'::date, 'no_answer',      237),
        ('2026-10-04'::date, 'busy',           102),
        ('2026-10-04'::date, 'failed',          84),

        ('2026-10-05'::date, 'interested',     190),
        ('2026-10-05'::date, 'not_interested', 470),
        ('2026-10-05'::date, 'no_answer',      146),
        ('2026-10-05'::date, 'busy',            63),
        ('2026-10-05'::date, 'failed',          52),

        ('2026-10-06'::date, 'interested',     176),
        ('2026-10-06'::date, 'not_interested', 433),
        ('2026-10-06'::date, 'no_answer',      135),
        ('2026-10-06'::date, 'busy',            58),
        ('2026-10-06'::date, 'failed',          48)
),
expanded AS (
    SELECT s.day, s.bucket, g AS seq
    FROM spec AS s, LATERAL generate_series(1, s.n) AS g
),
numbered AS (
    SELECT row_number() OVER (ORDER BY day, bucket, seq) AS rn, day, bucket
    FROM expanded
)
INSERT INTO calls
    (customer_id, lead_id, calling_batch_id, call_type_id, attempt_number,
     provider_call_id, started_at, ended_at, duration_seconds,
     call_status_id, call_outcome_id)
SELECT
    x.customer_id,
    x.lead_id,
    x.batch_id,
    x.call_type_ai,
    1,
    'SMDASH-' || lpad(x.rn::text, 6, '0'),
    x.started_at,
    x.started_at + make_interval(secs => x.duration_seconds),
    x.duration_seconds,
    x.status_id,
    x.outcome_id
FROM (
    SELECT
        l.customer_id,
        l.lead_id,
        b.batch_id,
        i.call_type_ai,
        n.rn,
        n.bucket,
        -- 09:00..13:55 local time on the row's day, so day bucketing in
        -- Asia/Kolkata is unambiguous.
        timezone('Asia/Kolkata',
                 n.day + interval '9 hours' + (n.rn % 60) * interval '5 minutes') AS started_at,
        CASE WHEN n.bucket IN ('interested', 'not_interested')
             THEN 45 + (n.rn % 240)
             ELSE 0 END AS duration_seconds,
        CASE n.bucket
            WHEN 'interested'     THEN i.st_answered
            WHEN 'not_interested' THEN i.st_answered
            WHEN 'no_answer'      THEN i.st_no_answer
            WHEN 'busy'           THEN i.st_busy
            ELSE i.st_failed
        END AS status_id,
        CASE n.bucket
            WHEN 'interested'     THEN i.oc_interested
            WHEN 'not_interested' THEN i.oc_not_interested
        END AS outcome_id
    FROM numbered AS n
    CROSS JOIN ids AS i
    CROSS JOIN batch AS b
    JOIN leads AS l ON l.customer_id = 'DSC-' || lpad(n.rn::text, 5, '0')
) AS x;

-- Four retries that sit OUTSIDE the window. They must never show up in the
-- dashboard: they only prove the date filter works. Coverage is unaffected
-- because those two leads are already counted as called.
INSERT INTO calls
    (customer_id, lead_id, calling_batch_id, call_type_id, attempt_number,
     provider_call_id, started_at, ended_at, duration_seconds,
     call_status_id, call_outcome_id)
SELECT
    l.customer_id,
    l.lead_id,
    (SELECT batch_id FROM calling_batches WHERE batch_name = 'DASHBOARD_SAMPLE_BATCH'),
    (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'CALL_TYPE'   AND code = 'AI'),
    2,
    'SMDASH-OUT-' || x.lead_seq || '-' || x.ord,
    timezone('Asia/Kolkata', x.day + interval '10 hours'),
    timezone('Asia/Kolkata', x.day + interval '10 hours') + interval '45 seconds',
    45,
    (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'CALL_STATUS'  AND code = 'ANSWERED'),
    (SELECT lookup_id FROM lookup_values WHERE lookup_type = 'CALL_OUTCOME' AND code = 'INTERESTED')
FROM (VALUES
        (1, 1, '2026-09-29'::date),
        (1, 2, '2026-09-29'::date),
        (2, 1, '2026-10-07'::date),
        (2, 2, '2026-10-07'::date)
     ) AS x(lead_seq, ord, day)
JOIN leads AS l ON l.customer_id = 'DSC-' || lpad(x.lead_seq::text, 5, '0');

-- ---------------------------------------------------------------------------
-- 7. Leads that were called move from NEW to CALLING (mirrors the workflow)
-- ---------------------------------------------------------------------------
UPDATE leads AS l
SET status_id = (SELECT lookup_id FROM lookup_values
                  WHERE lookup_type = 'LEAD_STATUS' AND code = 'CALLING')
WHERE l.notes = 'dashboard sample data'
  AND EXISTS (SELECT 1 FROM calls AS c WHERE c.lead_id = l.lead_id);

COMMIT;

-- ===========================================================================
-- 8. Verification queries -- each one mirrors what the API computes, so the
--    numbers below should match the JSON returned by the endpoint.
-- ===========================================================================

-- 8.1 All-time lead coverage  ->  all_time_lead_coverage
--     expected: 12458 | 8921 | 71.6 | 3537 | 28.4
SELECT
    count(DISTINCT l.lead_id)                                   AS total_leads,
    count(DISTINCT c.lead_id)                                   AS call_attempted,
    round(100.0 * count(DISTINCT c.lead_id)
          / nullif(count(DISTINCT l.lead_id), 0), 1)            AS call_attempted_pct,
    count(DISTINCT l.lead_id) - count(DISTINCT c.lead_id)       AS not_yet_called,
    round(100.0 * (count(DISTINCT l.lead_id) - count(DISTINCT c.lead_id))
          / nullif(count(DISTINCT l.lead_id), 0), 1)            AS not_yet_called_pct
FROM leads AS l
LEFT JOIN calls AS c ON c.lead_id = l.lead_id
WHERE l.deleted_at IS NULL;

-- 8.2 Call attempts per day  ->  the bar chart in call_attempts.daily
--     expected: 1300, 1480, 1370, 1510, 1490, 921, 850
--     NOTE: the API no longer returns a daily series here; this SQL is kept
--     only to document the data that backs the tiles and any future chart.

SELECT
    date(timezone('Asia/Kolkata', coalesce(c.started_at, c.created_at))) AS day,
    count(*) AS attempts
FROM calls AS c
WHERE coalesce(c.started_at, c.created_at)
          >= timezone('Asia/Kolkata', '2026-09-30'::timestamp)
  AND coalesce(c.started_at, c.created_at)
          <  timezone('Asia/Kolkata', '2026-10-07'::timestamp)
GROUP BY 1
ORDER BY 1;

-- 8.3 Call-attempt tiles  ->  call_attempts.{answered,no_answer,busy_failed}
--     expected: 6384 | 1420 | 1117 | 8921
SELECT
    count(*) FILTER (WHERE s.code IN ('ANSWERED', 'COMPLETED'))            AS answered,
    count(*) FILTER (WHERE s.code = 'NO_ANSWER')                           AS no_answer,
    count(*) FILTER (WHERE s.code IN ('BUSY', 'FAILED', 'CANCELED'))       AS busy_failed,
    count(*) FILTER (WHERE s.code NOT IN ('ANSWERED', 'COMPLETED', 'NO_ANSWER',
                                          'BUSY', 'FAILED', 'CANCELED'))   AS other,
    count(*)                                                              AS total_call_attempts_count
FROM calls AS c
JOIN lookup_values AS s ON s.lookup_id = c.call_status_id
WHERE coalesce(c.started_at, c.created_at)
          >= timezone('Asia/Kolkata', '2026-09-30'::timestamp)
  AND coalesce(c.started_at, c.created_at)
          <  timezone('Asia/Kolkata', '2026-10-07'::timestamp);

-- 8.4 Call-outcome tiles  ->  call_outcomes.{interested,not_interested,...}
--     expected: 1842 | 4542 | 1420 | 1117 | other 0 | total 8921
--     (interested + not_interested = 6384 = answered, as the card states)
SELECT
    count(*) FILTER (WHERE bucket = 'interested')     AS interested,
    count(*) FILTER (WHERE bucket = 'not_interested') AS not_interested,
    count(*) FILTER (WHERE bucket = 'no_answer')      AS no_answer,
    count(*) FILTER (WHERE bucket = 'busy_failed')    AS busy_failed,
    count(*) FILTER (WHERE bucket = 'other')          AS other,
    count(*)                                          AS total
FROM (
    SELECT
        CASE
            WHEN s.code IN ('BUSY', 'FAILED', 'CANCELED') THEN 'busy_failed'
            WHEN s.code = 'NO_ANSWER'                     THEN 'no_answer'
            WHEN s.code IN ('ANSWERED', 'COMPLETED')
                 AND o.code = 'INTERESTED'                THEN 'interested'
            WHEN s.code IN ('ANSWERED', 'COMPLETED')
                 AND o.code = 'NOT_INTERESTED'            THEN 'not_interested'
            ELSE 'other'
        END AS bucket
    FROM calls AS c
    JOIN lookup_values AS s ON s.lookup_id = c.call_status_id
    LEFT JOIN lookup_values AS o ON o.lookup_id = c.call_outcome_id
    WHERE coalesce(c.started_at, c.created_at)
              >= timezone('Asia/Kolkata', '2026-09-30'::timestamp)
      AND coalesce(c.started_at, c.created_at)
              <  timezone('Asia/Kolkata', '2026-10-07'::timestamp)
) AS outcomes;

-- 8.5 Call outcomes per day  ->  the four lines in call_outcomes.daily
--     NOTE: the API no longer returns a daily series here; this SQL is kept
--     only to document the data that backs the tiles and any future chart.
--     expected per day (interested, not_interested, no_answer, busy_failed):
--       Sep30 267/659/209/165   Oct1 306/754/235/185   Oct2 283/698/218/171
--       Oct3 312/769/240/189    Oct4 308/759/237/186   Oct5 190/470/146/115
--       Oct6 176/433/135/106
SELECT
    day,
    count(*) FILTER (WHERE bucket = 'interested')     AS interested,
    count(*) FILTER (WHERE bucket = 'not_interested') AS not_interested,
    count(*) FILTER (WHERE bucket = 'no_answer')      AS no_answer,
    count(*) FILTER (WHERE bucket = 'busy_failed')    AS busy_failed,
    count(*) FILTER (WHERE bucket = 'other')          AS other,
    count(*)                                          AS total
FROM (
    SELECT
        date(timezone('Asia/Kolkata', coalesce(c.started_at, c.created_at))) AS day,
        CASE
            WHEN s.code IN ('BUSY', 'FAILED', 'CANCELED') THEN 'busy_failed'
            WHEN s.code = 'NO_ANSWER'                     THEN 'no_answer'
            WHEN s.code IN ('ANSWERED', 'COMPLETED')
                 AND o.code = 'INTERESTED'                THEN 'interested'
            WHEN s.code IN ('ANSWERED', 'COMPLETED')
                 AND o.code = 'NOT_INTERESTED'            THEN 'not_interested'
            ELSE 'other'
        END AS bucket
    FROM calls AS c
    JOIN lookup_values AS s ON s.lookup_id = c.call_status_id
    LEFT JOIN lookup_values AS o ON o.lookup_id = c.call_outcome_id
    WHERE coalesce(c.started_at, c.created_at)
              >= timezone('Asia/Kolkata', '2026-09-30'::timestamp)
      AND coalesce(c.started_at, c.created_at)
              <  timezone('Asia/Kolkata', '2026-10-07'::timestamp)
) AS outcomes
GROUP BY day
ORDER BY day;

-- 8.6 Row counts (sanity)
--     expected: customers 12458 | leads 12458 | calls 8925 (8921 in window + 4 outside)
SELECT
    (SELECT count(*) FROM customer_details WHERE customer_id LIKE 'DSC-%')   AS customers,
    (SELECT count(*) FROM leads           WHERE notes = 'dashboard sample data') AS leads,
    (SELECT count(*) FROM calls           WHERE provider_call_id LIKE 'SMDASH%') AS calls,
    (SELECT count(*) FROM calls           WHERE provider_call_id LIKE 'SMDASH-OUT-%') AS calls_outside_window;

-- ===========================================================================
-- Rollback -- removes every row this script created:
--   DELETE FROM calls            WHERE provider_call_id LIKE 'SMDASH-%';
--   DELETE FROM leads            WHERE notes = 'dashboard sample data';
--   DELETE FROM customer_details WHERE customer_id LIKE 'DSC-%';
--   DELETE FROM calling_batches  WHERE batch_name = 'DASHBOARD_SAMPLE_BATCH';
-- ===========================================================================

