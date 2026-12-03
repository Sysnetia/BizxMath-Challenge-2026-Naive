CREATE TABLE releases (
    seq bigint PRIMARY KEY, release_id text NOT NULL CHECK (release_id ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL, inputs_json jsonb NOT NULL, changed_resources jsonb NOT NULL,
    changed_rows integer NOT NULL CHECK (changed_rows >= 0)
);
CREATE INDEX release_identity ON releases(release_id);

CREATE TABLE banks (
    symbol text PRIMARY KEY, bank_id text UNIQUE NOT NULL, name text,
    source_url text, metadata jsonb NOT NULL
);
CREATE TABLE indicators (
    code text PRIMARY KEY, name text NOT NULL, category text NOT NULL, frequency text NOT NULL,
    unit text NOT NULL, freshness_status text, latest_reference_period text, source text NOT NULL
);
CREATE TABLE observations (
    code text NOT NULL REFERENCES indicators DEFERRABLE INITIALLY DEFERRED,
    period text NOT NULL, value numeric NOT NULL, unit text NOT NULL, frequency text NOT NULL,
    scope text NOT NULL CHECK (scope IN ('macro','banking_system')), source text NOT NULL,
    source_url text NOT NULL, validation_status text NOT NULL CHECK (validation_status='validated'),
    layer text NOT NULL CHECK (layer IN ('mvp','supporting')), published_at text,
    retrieved_at timestamptz, raw_sha256 text NOT NULL, locator text, rights_url text,
    record_sha text NOT NULL CHECK (record_sha ~ '^[0-9a-f]{64}$'), PRIMARY KEY(code,period)
);
CREATE INDEX observation_period ON observations(period DESC,code);
CREATE INDEX observation_scope ON observations(scope,period DESC);
COMMENT ON COLUMN observations.period IS 'Native annual, quarterly, monthly or daily publisher period label.';
COMMENT ON COLUMN observations.published_at IS 'Publisher date at the original precision, including month-only dates.';
COMMENT ON COLUMN observations.raw_sha256 IS 'SHA-256 identifiers of original evidence, separated by spaces for derived series.';
CREATE TABLE reports (
    document_id text NOT NULL, version text NOT NULL,title text NOT NULL,publisher text NOT NULL,
    report_type text NOT NULL,reference_period text,publication_date text,source_url text NOT NULL,
    rights_status text NOT NULL, PRIMARY KEY(document_id,version)
);
CREATE TABLE financial_facts (
    resource text NOT NULL, symbol text NOT NULL REFERENCES banks DEFERRABLE INITIALLY DEFERRED,
    code text NOT NULL, period text NOT NULL, scope text NOT NULL, value numeric NOT NULL,
    unit text NOT NULL, published_at timestamptz NOT NULL, source_url text NOT NULL,
    source_sha256 text NOT NULL, definition_version text NOT NULL, rights_evidence jsonb NOT NULL,
    record_sha text NOT NULL, sources_json jsonb NOT NULL, input_available_at timestamptz,
    PRIMARY KEY(resource,symbol,code,period,scope,definition_version)
);
CREATE INDEX financial_period ON financial_facts(resource,symbol,period DESC);
CREATE TABLE financial_quality (
    resource text NOT NULL, symbol text NOT NULL REFERENCES banks DEFERRABLE INITIALLY DEFERRED,
    code text NOT NULL, period text NOT NULL, scope text NOT NULL, definition_version text NOT NULL,
    missing_reason text NOT NULL, source_sha256 text NOT NULL, published_at timestamptz NOT NULL,
    sources_json jsonb NOT NULL, PRIMARY KEY(resource,symbol,code,period,scope,definition_version)
);
CREATE TABLE benchmarks (
    code text NOT NULL,period text NOT NULL,scope text NOT NULL,method text NOT NULL,basis text NOT NULL,
    definition_version text NOT NULL,unit text NOT NULL,value numeric NOT NULL,
    sample_size integer NOT NULL CHECK(sample_size BETWEEN 1 AND 27), members_json jsonb NOT NULL,
    published_at timestamptz NOT NULL,source_sha256 text NOT NULL,rights_evidence jsonb NOT NULL,
    inputs_json jsonb NOT NULL, PRIMARY KEY(code,period,scope,method,basis,definition_version)
);
CREATE TABLE source_health (
    source_id text PRIMARY KEY, provider text NOT NULL, mode text NOT NULL, role text NOT NULL,
    publication_schedule text, last_successful_check timestamptz, health text
);
CREATE TABLE revisions (
    revision_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    release_seq bigint NOT NULL REFERENCES releases DEFERRABLE INITIALLY DEFERRED,
    resource text NOT NULL,record_key jsonb NOT NULL, previous_record jsonb NOT NULL
);
CREATE TABLE import_receipts (
    resource text PRIMARY KEY, release_seq bigint NOT NULL REFERENCES releases,
    row_count bigint NOT NULL CHECK (row_count >= 0),
    projection_sha256 text NOT NULL CHECK (projection_sha256 ~ '^[0-9a-f]{64}$')
);
CREATE VIEW industry AS SELECT * FROM observations WHERE scope='banking_system';
CREATE VIEW screener AS SELECT DISTINCT ON (resource,symbol,code,scope,definition_version) *
    FROM financial_facts ORDER BY resource,symbol,code,scope,definition_version,period DESC;
CREATE VIEW report_library AS
    SELECT document_id,version,title,publisher,report_type,reference_period,publication_date,
           source_url,rights_status,NULL::text AS symbol FROM reports
    UNION ALL
    SELECT DISTINCT 'issuer-' || f.symbol || '-' || (s->>'sha256'), s->>'version',
           f.symbol || ' · ' || (s->>'version'), b.name, 'issuer_document',
           NULL::text, left(s->>'available_at',10),s->>'source_url','approved_source_reference', f.symbol
    FROM financial_facts f JOIN banks b USING(symbol)
    CROSS JOIN LATERAL jsonb_array_elements(f.sources_json) s
    WHERE f.resource='financials' AND s->>'lineage'='independent_issuer';
CREATE VIEW revision_count AS SELECT count(*) AS total FROM revisions;

GRANT USAGE ON SCHEMA bizmath TO bizmath_api,bizmath_ingest;
GRANT SELECT ON banks,indicators,observations,reports,financial_facts,financial_quality,benchmarks,
    source_health,releases,industry,screener,report_library,revision_count,schema_migrations TO bizmath_api;
GRANT SELECT,INSERT,UPDATE,DELETE ON banks,indicators,observations,reports,financial_facts,
    financial_quality,benchmarks,source_health,import_receipts TO bizmath_ingest;
GRANT SELECT,INSERT ON releases,revisions TO bizmath_ingest;
GRANT USAGE ON SEQUENCE revisions_revision_id_seq TO bizmath_ingest;
GRANT SELECT ON schema_migrations TO bizmath_ingest;
