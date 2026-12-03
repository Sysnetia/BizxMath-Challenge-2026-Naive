-- Install once, as a database administrator, after creating the two dedicated roles.
-- Enroll only bizmath_fx_executor on the reviewed Azure Storage account.
BEGIN;
DO $roles$
BEGIN
    IF (SELECT count(*) FROM pg_roles r WHERE
        ((r.rolname = 'bizmath_fx_executor' AND NOT r.rolcanlogin)
          OR (r.rolname = 'bizmath_fx_cron' AND r.rolcanlogin))
        AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
        AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE m.member = r.oid)) <> 2 THEN
        RAISE EXCEPTION 'Provision separate unprivileged executor and cron roles';
    END IF;
END;
$roles$;
CREATE SCHEMA bizmath_fx_worker;
REVOKE ALL ON SCHEMA bizmath_fx_worker FROM PUBLIC;
CREATE TABLE bizmath_fx_worker.approval (
    slot boolean PRIMARY KEY CHECK (slot), package_sha256 text NOT NULL CHECK (package_sha256 ~ '^[0-9a-f]{64}$'),
    package_bytes integer NOT NULL CHECK (package_bytes BETWEEN 1 AND 131072),
    expected_release text NOT NULL CHECK (expected_release ~ '^[0-9a-f]{64}$'),
    candidate_release text NOT NULL CHECK (candidate_release ~ '^[0-9a-f]{64}$')
);
-- Serialize approval replacement/revocation with every existing macro writer.
CREATE FUNCTION bizmath_fx_worker.lock_approval() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
    IF NOT pg_try_advisory_xact_lock(1642683517::bigint) THEN
        RAISE EXCEPTION 'Release import is busy' USING ERRCODE = '55P03';
    END IF;
    RETURN NULL;
END;
$fn$;
CREATE TRIGGER serialize_approval BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE
    ON bizmath_fx_worker.approval FOR EACH STATEMENT EXECUTE FUNCTION bizmath_fx_worker.lock_approval();

-- Per-session limits apply before the first statement starts, including extension reads.
ALTER ROLE bizmath_fx_cron SET statement_timeout = '45s';
ALTER ROLE bizmath_fx_cron SET lock_timeout = '3s';
ALTER ROLE bizmath_fx_cron SET idle_in_transaction_session_timeout = '15s';
ALTER ROLE bizmath_fx_cron SET work_mem = '4MB';
ALTER ROLE bizmath_fx_cron SET max_parallel_workers_per_gather = 0;
CREATE TABLE bizmath_fx_worker.receipts (
    package_sha256 text PRIMARY KEY, release_id text NOT NULL, changed_rows integer NOT NULL,
    verified_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- Canonical UTF-8 JSON for the flat records used in the Python import fingerprints.
CREATE FUNCTION bizmath_fx_worker.canonical_row(obj jsonb, float_token text DEFAULT NULL) RETURNS text
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $fn$
    SELECT '{' || string_agg(to_json(k)::text || ':' ||
        CASE WHEN k = 'value' AND float_token IS NOT NULL THEN float_token ELSE v::text END,
        ',' ORDER BY k COLLATE "C") || '}' FROM jsonb_each(obj) AS kv(k,v);
$fn$;

CREATE FUNCTION bizmath_fx_worker.utc_stamp(t timestamptz) RETURNS text
LANGUAGE sql STABLE STRICT SET search_path = pg_catalog, pg_temp AS $fn$
    SELECT to_char(t AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS') ||
        CASE WHEN (extract(microseconds FROM t)::bigint % 1000000) = 0 THEN ''
             ELSE to_char(t AT TIME ZONE 'UTC', '.US') END || '+00:00';
$fn$;

CREATE FUNCTION bizmath_fx_worker.observation_line(o bizmath.observations, with_hash boolean) RETURNS text
LANGUAGE sql STABLE STRICT SET search_path = pg_catalog, pg_temp SET extra_float_digits = 3 AS $fn$
    SELECT bizmath_fx_worker.canonical_row(
        (to_jsonb(o) - 'record_sha') || jsonb_build_object('retrieved_at',bizmath_fx_worker.utc_stamp(o.retrieved_at)) ||
        CASE WHEN with_hash THEN jsonb_build_object('record_sha',o.record_sha) ELSE '{}'::jsonb END,
        -- Python uses fixed notation for exponent +15. PostgreSQL uses scientific notation.
        CASE WHEN raw ~ 'e[+]15$' THEN trunc(raw::numeric)::text || '.0'
             WHEN raw ~ '^-?[0-9]+$' THEN raw || '.0' ELSE raw END)
    FROM (SELECT (o.value::double precision)::text AS raw) AS number;
$fn$;

CREATE FUNCTION bizmath_fx_worker.projections() RETURNS jsonb
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $fn$
    SELECT jsonb_object_agg(resource, metrics) FROM (
        SELECT resource, jsonb_build_object('count',count(*),'projection',
            encode(sha256(convert_to(string_agg(line || chr(10), '' ORDER BY key COLLATE "C", period COLLATE "C"),'UTF8')),'hex')) AS metrics
        FROM (
            SELECT 'observations' AS resource,o.code AS key,o.period,bizmath_fx_worker.observation_line(o,true) AS line
              FROM bizmath.observations AS o
            UNION ALL
            SELECT 'indicators',i.code,'',bizmath_fx_worker.canonical_row(to_jsonb(i)) FROM bizmath.indicators AS i
            UNION ALL
            SELECT 'source_health',h.source_id,'',bizmath_fx_worker.canonical_row(to_jsonb(h) ||
                jsonb_build_object('last_successful_check',bizmath_fx_worker.utc_stamp(h.last_successful_check)))
              FROM bizmath.source_health AS h
        ) rows GROUP BY resource
    ) grouped;
$fn$;

-- Only the reviewed envelope and the eight input hashes can reach this helper.
CREATE FUNCTION bizmath_fx_worker.read_object(container text, key text, pin text, bytes integer) RETURNS text
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $fn$
DECLARE body text;
BEGIN
    SELECT x.payload INTO STRICT body FROM azure_storage.blob_get('bizmathstorage2026'::text,
        container, key, decoder => 'text', compression => 'none') AS x(payload text);
    IF octet_length(convert_to(body,'UTF8')) IS DISTINCT FROM bytes OR
        encode(sha256(convert_to(body,'UTF8')),'hex') IS DISTINCT FROM pin THEN
        RAISE EXCEPTION 'Blob byte count or checksum mismatch';
    END IF;
    RETURN body;
EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION 'Could not verify an approved Blob object';
END;
$fn$;

CREATE FUNCTION bizmath_fx_worker.promote() RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET timezone = 'UTC' AS $fn$
DECLARE
    a bizmath_fx_worker.approval%ROWTYPE;
    tip bizmath.releases%ROWTYPE;
    fx constant text := 'usd_vnd_norges_cross_mid_d';
    files constant text[] := ARRAY['processed/mvp_observations.csv','processed/supporting_observations.csv',
        'metadata/document_catalog.csv','metadata/indicator_inventory.csv','metadata/series_freshness.csv',
        'metadata/source_review.json','metadata/banks.json','metadata/bank_master.csv'];
    fx_inputs constant text[] := ARRAY['processed/mvp_observations.csv','metadata/indicator_inventory.csv',
                                       'metadata/series_freshness.csv'];
    resources constant text[] := ARRAY['observations','indicators','source_health'];
    envelope jsonb;
    inputs jsonb;
    sizes jsonb;
    changes jsonb;
    metrics jsonb;
    name text;
    pin text;
    bytes integer;
    body text;
    total_bytes bigint;
    policy jsonb;
    delta jsonb;
    before_row jsonb;
    next_row jsonb;
    obs bizmath.observations%ROWTYPE;
    old_obs bizmath.observations%ROWTYPE;
    ind bizmath.indicators%ROWTYPE;
    old_ind bizmath.indicators%ROWTYPE;
    health bizmath.source_health%ROWTYPE;
    old_health bizmath.source_health%ROWTYPE;
    pair text[];
    usd numeric;
    vnd numeric;
    cross_value numeric;
    source_window text[];
    seq_next bigint;
    changed_rows integer;
    affected text[];
    revision_key jsonb;
BEGIN
    IF NOT pg_try_advisory_xact_lock(1642683517::bigint) THEN
        RAISE EXCEPTION 'Release import is busy' USING ERRCODE = '55P03';
    END IF;
    SELECT * INTO a FROM bizmath_fx_worker.approval WHERE slot;
    IF NOT FOUND THEN RETURN 'NOT_APPROVED'; END IF;
    IF (SELECT count(*) = 1 AND bool_and(version = 1 AND sha256 = '17b1278256436fbacf5883fdac6f9e46e200b07764fdd3d964b521a133338c54')
          FROM bizmath.schema_migrations) IS NOT TRUE THEN
        RAISE EXCEPTION 'Worker is incompatible with this public database migration';
    END IF;
    SELECT * INTO STRICT tip FROM bizmath.releases ORDER BY seq DESC LIMIT 1;
    IF tip.release_id = a.candidate_release AND EXISTS (SELECT FROM bizmath_fx_worker.receipts r
        WHERE r.package_sha256 = a.package_sha256 AND r.release_id = a.candidate_release) THEN RETURN 'NO_CHANGE'; END IF;
    IF tip.release_id IS DISTINCT FROM a.expected_release THEN RAISE EXCEPTION 'Unexpected release predecessor'; END IF;
    IF EXISTS (SELECT FROM bizmath_fx_worker.receipts r WHERE r.package_sha256 = a.package_sha256) THEN
        RAISE EXCEPTION 'Previously consumed approval cannot promote again';
    END IF;
    envelope := bizmath_fx_worker.read_object('metadata','macro-industry/pg-release-v1/' || a.package_sha256 || '.json',
        a.package_sha256,a.package_bytes)::jsonb;
    inputs := envelope->'inputs'; sizes := envelope->'sizes'; changes := envelope->'changes';
    IF (envelope->'version' = '1'::jsonb AND envelope->>'candidate' = a.candidate_release
        AND envelope->>'predecessor' = tip.release_id AND inputs->>'finance_publication' = 'disabled'
        AND inputs ?& files AND inputs - files = '{"finance_publication":"disabled"}'::jsonb
        AND sizes ?& files AND sizes - files = '{}'::jsonb
        AND inputs - fx_inputs = tip.inputs_json - fx_inputs
        AND changes ?& resources AND changes - resources = '{}'::jsonb
        AND encode(sha256(convert_to(bizmath_fx_worker.canonical_row(inputs),'UTF8')),'hex') = a.candidate_release
        ) IS NOT TRUE THEN RAISE EXCEPTION 'Invalid candidate identity or input contract'; END IF;
    total_bytes := a.package_bytes;
    FOREACH name IN ARRAY files LOOP
        IF ((inputs->>name) ~ '^[0-9a-f]{64}$' AND jsonb_typeof(sizes->name) = 'number'
            AND (sizes->>name) ~ '^[1-9][0-9]{0,6}$') IS NOT TRUE THEN RAISE EXCEPTION 'Invalid object pin'; END IF;
        total_bytes := total_bytes + (sizes->>name)::integer;
    END LOOP;
    IF total_bytes > 8388608 THEN RAISE EXCEPTION 'Release exceeds transfer budget'; END IF;
    FOREACH name IN ARRAY resources LOOP
        IF jsonb_typeof(changes->name) IS DISTINCT FROM 'array'
            OR jsonb_array_length(changes->name) > (CASE WHEN name='observations' THEN 14 ELSE 1 END) THEN
            RAISE EXCEPTION 'Unsupported projection delta';
        END IF;
    END LOOP;
    changed_rows := jsonb_array_length(changes->'observations') + jsonb_array_length(changes->'indicators')
        + jsonb_array_length(changes->'source_health');
    IF (a.candidate_release = tip.release_id AND changed_rows <> 0)
        OR (a.candidate_release <> tip.release_id AND (jsonb_array_length(changes->'observations') = 0 OR
            inputs->>'processed/mvp_observations.csv' = tip.inputs_json->>'processed/mvp_observations.csv')) THEN
        RAISE EXCEPTION 'Candidate must be an unchanged release or contain an FX fixing delta';
    END IF;

    metrics := bizmath_fx_worker.projections();
    IF metrics IS DISTINCT FROM envelope->'before' OR EXISTS (SELECT FROM jsonb_each(metrics) m
        LEFT JOIN bizmath.import_receipts r ON r.resource = m.key WHERE m.value IS DISTINCT FROM
        jsonb_build_object('count',r.row_count,'projection',r.projection_sha256)) THEN
        RAISE EXCEPTION 'Deployed rows or predecessor import receipts differ';
    END IF;
    FOREACH name IN ARRAY files LOOP
        pin := inputs->>name; bytes := (sizes->>name)::integer;
        body := bizmath_fx_worker.read_object(split_part(name,'/',1),'macro-industry/objects/' || pin,pin,bytes);
        IF name='metadata/source_review.json' THEN policy := body::jsonb->'norges_daily_fx'; END IF;
    END LOOP;
    IF (policy->>'code' = fx AND policy->>'source' = 'Norges Bank'
        AND policy->>'terms_url' = 'https://data.norge.no/nlod/en/2.0'
        AND policy->>'rights_status' = 'commercial_with_attribution' AND length(policy->>'attribution') > 0
        AND policy->'permissions' @> '{"api_collection":true,"store_api_responses":true,"cloud_storage":true,"process":true,"derive":true,"commercial_display":true,"redistribute_published_values":true}'::jsonb
       ) IS NOT TRUE THEN RAISE EXCEPTION 'Norges Bank publication rights are not verified'; END IF;
    IF changed_rows = 0 THEN
        IF metrics IS DISTINCT FROM envelope->'after' THEN RAISE EXCEPTION 'Unchanged candidate projection differs'; END IF;
        INSERT INTO bizmath_fx_worker.receipts VALUES (a.package_sha256,tip.release_id,0,clock_timestamp());
        RETURN 'NO_CHANGE';
    END IF;
    IF EXISTS (
        SELECT FROM jsonb_array_elements(changes->'observations') d
        WHERE (d->'row'->>'period')::date <
              (SELECT max(period)::date - 14 FROM bizmath.observations WHERE code=fx)
    ) THEN RAISE EXCEPTION 'FX revision exceeds the recent overlap'; END IF;
    seq_next := tip.seq + 1;
    affected := ARRAY['industry','observations','periods'];
    IF jsonb_array_length(changes->'indicators') > 0 THEN affected := affected || ARRAY['freshness','indicators']; END IF;
    IF jsonb_array_length(changes->'source_health') > 0 THEN affected := affected || ARRAY['source-health','source_health']; END IF;
    INSERT INTO bizmath.releases(seq,release_id,created_at,inputs_json,changed_resources,changed_rows)
    VALUES (seq_next,a.candidate_release,clock_timestamp(),inputs,
            (SELECT jsonb_agg(s ORDER BY s COLLATE "C") FROM unnest(affected) AS e(s)),changed_rows);
    FOREACH name IN ARRAY resources LOOP
        IF name = 'observations' AND EXISTS (SELECT FROM jsonb_array_elements(changes->name) x
            GROUP BY x->'row'->>'period' HAVING count(*) > 1) THEN RAISE EXCEPTION 'Duplicate fixing date'; END IF;
        FOR delta IN SELECT value FROM jsonb_array_elements(changes->name) LOOP
            next_row := delta->'row'; before_row := delta->'before';
            IF NOT (delta ?& ARRAY['before','row']) OR next_row IS NOT DISTINCT FROM before_row THEN
                RAISE EXCEPTION 'Invalid row delta';
            END IF;
            IF name='observations' THEN
                obs := jsonb_populate_record(NULL::bizmath.observations,next_row);
                IF (obs.code=fx AND obs.unit='VND/USD' AND obs.frequency='D' AND obs.scope='macro'
                    AND obs.layer='mvp' AND obs.source='Norges Bank' AND obs.validation_status='validated'
                    AND obs.period::date::text=obs.period AND obs.raw_sha256 ~ '^[0-9a-f]{64}$'
                    AND obs.retrieved_at IS NOT NULL AND obs.published_at IS NULL
                    AND (obs.rights_url IS NULL OR obs.rights_url=policy->>'terms_url')
                    AND encode(sha256(convert_to(bizmath_fx_worker.observation_line(obs,false),'UTF8')),'hex')=obs.record_sha
                    AND bizmath_fx_worker.observation_line(obs,true)::jsonb=next_row) IS NOT TRUE THEN
                    RAISE EXCEPTION 'Invalid normalized FX observation';
                END IF;
                pair := regexp_match(obs.locator,'^TIME_PERIOD=([0-9-]{10});COLLECTION=C;B[.]USD[.]NOK[.]SP:OBS_VALUE=([0-9]{1,8}[.][0-9]{1,10}),UNIT_MULT=0;B[.]VND[.]NOK[.]SP:OBS_VALUE=([0-9]{1,8}[.][0-9]{1,10}),UNIT_MULT=2$');
                source_window := regexp_match(obs.source_url,'^https://data[.]norges-bank[.]no/api/data/EXR/B[.]USD[+]VND[.]NOK[.]SP[?]format=csv&locale=en&startPeriod=([0-9-]{10})&endPeriod=([0-9-]{10})$');
                IF pair IS NULL OR pair[1] <> obs.period OR source_window IS NULL
                    OR obs.period::date NOT BETWEEN source_window[1]::date AND source_window[2]::date
                    OR source_window[2]::date-source_window[1]::date > 14
                    OR obs.period::date > obs.retrieved_at::date OR obs.retrieved_at > clock_timestamp() THEN
                    RAISE EXCEPTION 'Invalid fixing locator or source window';
                END IF;
                usd := pair[2]::numeric; vnd := pair[3]::numeric;
                IF usd <= 0 OR vnd <= 0 THEN RAISE EXCEPTION 'Non-positive fixing'; END IF;
                cross_value := div(100*usd,vnd);
                IF mod(100*usd,vnd)*2 > vnd OR (mod(100*usd,vnd)*2 = vnd AND mod(cross_value,2)=1)
                    THEN cross_value := cross_value+1; END IF;
                IF cross_value IS DISTINCT FROM obs.value THEN RAISE EXCEPTION 'Cross-rate differs from fixing'; END IF;
                SELECT * INTO old_obs FROM bizmath.observations WHERE code=fx AND period=obs.period;
                IF NOT FOUND THEN
                    IF before_row IS DISTINCT FROM 'null'::jsonb THEN RAISE EXCEPTION 'Expected prior observation'; END IF;
                    INSERT INTO bizmath.observations SELECT obs.*;
                ELSE
                    IF bizmath_fx_worker.observation_line(old_obs,true)::jsonb IS DISTINCT FROM before_row THEN
                        RAISE EXCEPTION 'Prior observation differs'; END IF;
                    UPDATE bizmath.observations SET value=obs.value,source_url=obs.source_url,retrieved_at=obs.retrieved_at,
                        raw_sha256=obs.raw_sha256,locator=obs.locator,record_sha=obs.record_sha,rights_url=obs.rights_url
                        WHERE code=fx AND period=obs.period;
                END IF;
                revision_key := jsonb_build_array(fx,obs.period);
            ELSIF name='indicators' THEN
                SELECT * INTO STRICT old_ind FROM bizmath.indicators WHERE code=fx;
                ind := jsonb_populate_record(NULL::bizmath.indicators,next_row);
                IF to_jsonb(old_ind) IS DISTINCT FROM before_row OR to_jsonb(ind) IS DISTINCT FROM next_row
                    OR next_row - ARRAY['latest_reference_period','freshness_status'] IS DISTINCT FROM
                       before_row - ARRAY['latest_reference_period','freshness_status']
                    OR ind.latest_reference_period IS DISTINCT FROM (SELECT max(period) FROM bizmath.observations WHERE code=fx)
                    THEN RAISE EXCEPTION 'Unsupported indicator update'; END IF;
                UPDATE bizmath.indicators SET latest_reference_period=ind.latest_reference_period,
                    freshness_status=ind.freshness_status WHERE code=fx;
                revision_key := jsonb_build_array(fx);
            ELSE
                SELECT * INTO STRICT old_health FROM bizmath.source_health WHERE source_id='norges_fx';
                health := jsonb_populate_record(NULL::bizmath.source_health,next_row);
                IF (to_jsonb(old_health) || jsonb_build_object('last_successful_check',
                    bizmath_fx_worker.utc_stamp(old_health.last_successful_check))) IS DISTINCT FROM before_row
                    OR (to_jsonb(health) || jsonb_build_object('last_successful_check',
                    bizmath_fx_worker.utc_stamp(health.last_successful_check))) IS DISTINCT FROM next_row
                    OR next_row - ARRAY['last_successful_check','health'] IS DISTINCT FROM
                       before_row - ARRAY['last_successful_check','health'] THEN RAISE EXCEPTION 'Unsupported source health update'; END IF;
                UPDATE bizmath.source_health SET last_successful_check=health.last_successful_check,
                    health=health.health WHERE source_id='norges_fx';
                revision_key := jsonb_build_array('norges_fx'::text);
            END IF;
            IF before_row <> 'null'::jsonb THEN
                INSERT INTO bizmath.revisions(release_seq,resource,record_key,previous_record)
                VALUES (seq_next,name,revision_key,before_row);
            END IF;
        END LOOP;
    END LOOP;
    metrics := bizmath_fx_worker.projections();
    IF metrics IS DISTINCT FROM envelope->'after' THEN RAISE EXCEPTION 'Post-write projection differs from candidate'; END IF;
    UPDATE bizmath.import_receipts r SET release_seq=seq_next,row_count=(m.value->>'count')::bigint,
        projection_sha256=m.value->>'projection' FROM jsonb_each(metrics) m
        WHERE r.resource=m.key AND jsonb_array_length(changes->m.key)>0;
    INSERT INTO bizmath_fx_worker.receipts VALUES (a.package_sha256,a.candidate_release,changed_rows,clock_timestamp());
    RETURN 'UPDATED';
END;
$fn$;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA bizmath_fx_worker FROM PUBLIC;
GRANT USAGE ON SCHEMA bizmath_fx_worker TO bizmath_fx_executor,bizmath_fx_cron;
GRANT SELECT ON bizmath_fx_worker.approval TO bizmath_fx_executor;
GRANT SELECT,INSERT ON bizmath_fx_worker.receipts TO bizmath_fx_executor;
GRANT USAGE ON SCHEMA bizmath,azure_storage TO bizmath_fx_executor;
GRANT SELECT ON bizmath.schema_migrations,bizmath.releases,bizmath.observations,bizmath.indicators,bizmath.source_health,bizmath.import_receipts TO bizmath_fx_executor;
GRANT INSERT ON bizmath.releases,bizmath.revisions,bizmath.observations TO bizmath_fx_executor;
GRANT USAGE ON SEQUENCE bizmath.revisions_revision_id_seq TO bizmath_fx_executor;
GRANT UPDATE(value,source_url,retrieved_at,raw_sha256,locator,record_sha,rights_url) ON bizmath.observations TO bizmath_fx_executor;
GRANT UPDATE(latest_reference_period,freshness_status) ON bizmath.indicators TO bizmath_fx_executor;
GRANT UPDATE(last_successful_check,health) ON bizmath.source_health TO bizmath_fx_executor;
GRANT UPDATE(release_seq,row_count,projection_sha256) ON bizmath.import_receipts TO bizmath_fx_executor;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA bizmath_fx_worker TO bizmath_fx_executor;
GRANT CREATE ON SCHEMA bizmath_fx_worker TO bizmath_fx_executor;
ALTER FUNCTION bizmath_fx_worker.promote() OWNER TO bizmath_fx_executor;
REVOKE CREATE ON SCHEMA bizmath_fx_worker FROM bizmath_fx_executor;
GRANT EXECUTE ON FUNCTION bizmath_fx_worker.promote() TO bizmath_fx_cron;
COMMIT;
