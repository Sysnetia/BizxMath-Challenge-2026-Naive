CREATE FUNCTION bizmath_blob_trial.probe() RETURNS text
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, pg_temp
AS $probe$
DECLARE
    release_pin constant text := '@RELEASE@';
    snapshot_pin constant text := '@SNAPSHOT@';
    mvp_pin constant text := '@MVP@';
    supporting_pin constant text := '@SUPPORTING@';
    manifest_bytes constant integer := @MANIFEST_BYTES@;
    mvp_bytes constant integer := @MVP_BYTES@;
    supporting_bytes constant integer := @SUPPORTING_BYTES@;
    mvp_rows constant integer := @MVP_ROWS@;
    supporting_rows constant integer := @SUPPORTING_ROWS@;
    csv_header constant text := 'code,period,value,unit,frequency,scope,source,series_id,published_at,updated_at,validation_status,source_url,page,raw_sha256,source_status,retrieved_at,field_reference,extraction_method,parser_version,document_id,document_version,source_locator,sha256,publication_date,rights_url,evidence,sustainability_status';
    tip record;
    counts record;
    view_pin record;
    relative_path text;
    body text;
    original bytea;
    manifest jsonb;
    entry jsonb;
BEGIN
    IF (release_pin ~ '^[0-9a-f]{64}$' AND snapshot_pin ~ '^[0-9a-f]{64}$'
        AND mvp_pin ~ '^[0-9a-f]{64}$' AND supporting_pin ~ '^[0-9a-f]{64}$'
        AND manifest_bytes > 0 AND mvp_bytes > 0 AND supporting_bytes > 0
        AND mvp_rows > 0 AND supporting_rows > 0) IS NOT TRUE THEN
        RAISE EXCEPTION 'Invalid Blob trial pins';
    END IF;

    -- Match the transaction lock used by the PostgreSQL release importer (postgres.LOCK).
    IF NOT pg_try_advisory_xact_lock(1642683517::bigint) THEN
        RAISE EXCEPTION 'Release verification lock is busy' USING ERRCODE = '55P03';
    END IF;
    SELECT r.release_id, r.inputs_json INTO tip
    FROM bizmath.releases AS r ORDER BY r.seq DESC LIMIT 1;
    IF NOT FOUND OR tip.release_id IS DISTINCT FROM release_pin
        OR (tip.inputs_json ->> 'processed/mvp_observations.csv') IS DISTINCT FROM mvp_pin
        OR (tip.inputs_json ->> 'processed/supporting_observations.csv') IS DISTINCT FROM supporting_pin THEN
        RAISE EXCEPTION 'Current release or approved observation inputs differ from the trial pins';
    END IF;

    SELECT count(*) AS total,
           count(*) FILTER (WHERE o.layer = 'mvp') AS mvp,
           count(*) FILTER (WHERE o.layer = 'supporting') AS supporting,
           count(*) FILTER (WHERE (
               o.validation_status = 'validated' AND btrim(o.source) <> ''
               AND btrim(o.locator) <> '' AND o.retrieved_at IS NOT NULL
               AND o.raw_sha256 ~ '^[0-9a-f]{64}( [0-9a-f]{64})*$'
               AND o.source_url ~ '^https://[A-Za-z0-9.-]+(:[0-9]+)?([/?#][^[:space:]]*)?( https://[A-Za-z0-9.-]+(:[0-9]+)?([/?#][^[:space:]]*)?)*$'
           ) IS NOT TRUE) AS invalid
    INTO counts
    FROM bizmath.observations AS o;
    IF counts.total <> mvp_rows + supporting_rows OR counts.mvp <> mvp_rows
        OR counts.supporting <> supporting_rows OR counts.invalid <> 0 THEN
        RAISE EXCEPTION 'Deployed observation counts or provenance differ from the trial requirements';
    END IF;
    IF EXISTS (SELECT 1 FROM bizmath_blob_trial.receipts AS r
               WHERE r.release_id = release_pin AND r.snapshot_sha256 = snapshot_pin) THEN
        RETURN 'NO_CHANGE';
    END IF;

    BEGIN
        SELECT x.payload INTO STRICT body
        FROM azure_storage.blob_get('bizmathstorage2026'::text, 'metadata'::text,
             'macro-industry/snapshots/' || snapshot_pin || '.json',
             decoder => 'text', compression => 'none') AS x(payload text);
    EXCEPTION WHEN OTHERS THEN
        RAISE EXCEPTION 'Could not read the pinned Blob manifest as one text value';
    END;
    original := convert_to(body, 'UTF8');
    IF octet_length(original) IS DISTINCT FROM manifest_bytes
        OR encode(sha256(original), 'hex') IS DISTINCT FROM snapshot_pin THEN
        RAISE EXCEPTION 'Blob manifest length or SHA-256 differs from the release pin';
    END IF;
    BEGIN
        manifest := body::jsonb;
    EXCEPTION WHEN invalid_text_representation THEN
        RAISE EXCEPTION 'Pinned Blob manifest has invalid JSON';
    END;
    IF (manifest -> 'version') IS DISTINCT FROM '3'::jsonb
        OR (manifest ->> 'owner') IS DISTINCT FROM 'bizmath-macro-industry'
        OR jsonb_typeof(manifest -> 'files') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Unsupported Blob manifest format';
    END IF;

    FOR view_pin IN SELECT * FROM (VALUES
        ('mvp', mvp_pin, mvp_bytes, mvp_rows),
        ('supporting', supporting_pin, supporting_bytes, supporting_rows)
    ) AS v(layer, digest, size_bytes, row_count)
    LOOP
        relative_path := 'data/processed/' || view_pin.layer || '_observations.csv';
        BEGIN
            SELECT f.value INTO STRICT entry FROM jsonb_array_elements(manifest -> 'files') AS f(value)
            WHERE f.value ->> 'path' = relative_path;
        EXCEPTION WHEN no_data_found OR too_many_rows THEN
            RAISE EXCEPTION 'Blob manifest must contain exactly one entry for each approved view';
        END;
        -- Version 3 stores path/container/sha256/size. The object key is derived from the pinned hash.
        IF entry IS DISTINCT FROM jsonb_build_object('path', relative_path, 'container', 'processed',
                                                     'sha256', view_pin.digest, 'size', view_pin.size_bytes) THEN
            RAISE EXCEPTION 'Blob manifest view entry differs from the approved path, container, hash or size';
        END IF;
        BEGIN
            SELECT x.payload INTO STRICT body
            FROM azure_storage.blob_get('bizmathstorage2026'::text, 'processed'::text,
                 'macro-industry/objects/' || view_pin.digest, decoder => 'text', compression => 'none') AS x(payload text);
        EXCEPTION WHEN OTHERS THEN
            RAISE EXCEPTION 'Could not read the pinned observation object as one text value';
        END;
        original := convert_to(body, 'UTF8');
        IF octet_length(original) IS DISTINCT FROM view_pin.size_bytes
            OR encode(sha256(original), 'hex') IS DISTINCT FROM view_pin.digest THEN
            RAISE EXCEPTION 'Observation object length or SHA-256 differs from the release pin';
        END IF;
        -- The pinned Python release uses one physical LF-terminated line per CSV record.
        IF split_part(body, chr(10), 1) IS DISTINCT FROM csv_header OR strpos(body, chr(13)) <> 0
            OR right(body, 1) <> chr(10) OR regexp_count(body, chr(10)) <> view_pin.row_count + 1
            OR EXISTS (SELECT 1 FROM string_to_table(body, chr(10)) AS csv(line)
                       WHERE regexp_count(csv.line, '"') % 2 <> 0) THEN
            RAISE EXCEPTION 'Unsupported observation CSV header, line boundaries or row count';
        END IF;
    END LOOP;

    INSERT INTO bizmath_blob_trial.receipts(release_id, snapshot_sha256) VALUES (release_pin, snapshot_pin);
    RETURN 'VERIFIED';
END;
$probe$;
