--
-- PostgreSQL database dump
--

\restrict P3JUlef6r4NVe4D4vfez8kDCGuC7SiyLdky2NExU8AdXrmyRJtnVG3tbg1bqqtU

-- Dumped from database version 16.15
-- Dumped by pg_dump version 16.16

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: bizmath; Type: SCHEMA; Schema: -
--

CREATE SCHEMA bizmath;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: banks; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.banks (
    symbol text NOT NULL,
    bank_id text NOT NULL,
    name text,
    source_url text,
    metadata jsonb NOT NULL
);


--
-- Name: benchmarks; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.benchmarks (
    code text NOT NULL,
    period text NOT NULL,
    scope text NOT NULL,
    method text NOT NULL,
    basis text NOT NULL,
    definition_version text NOT NULL,
    unit text NOT NULL,
    value numeric NOT NULL,
    sample_size integer NOT NULL,
    members_json jsonb NOT NULL,
    published_at timestamp with time zone NOT NULL,
    source_sha256 text NOT NULL,
    rights_evidence jsonb NOT NULL,
    inputs_json jsonb NOT NULL,
    CONSTRAINT benchmarks_sample_size_check CHECK (((sample_size >= 1) AND (sample_size <= 27)))
);


--
-- Name: financial_facts; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.financial_facts (
    resource text NOT NULL,
    symbol text NOT NULL,
    code text NOT NULL,
    period text NOT NULL,
    scope text NOT NULL,
    value numeric NOT NULL,
    unit text NOT NULL,
    published_at timestamp with time zone NOT NULL,
    source_url text NOT NULL,
    source_sha256 text NOT NULL,
    definition_version text NOT NULL,
    rights_evidence jsonb NOT NULL,
    record_sha text NOT NULL,
    sources_json jsonb NOT NULL,
    input_available_at timestamp with time zone
);


--
-- Name: financial_quality; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.financial_quality (
    resource text NOT NULL,
    symbol text NOT NULL,
    code text NOT NULL,
    period text NOT NULL,
    scope text NOT NULL,
    definition_version text NOT NULL,
    missing_reason text NOT NULL,
    source_sha256 text NOT NULL,
    published_at timestamp with time zone NOT NULL,
    sources_json jsonb NOT NULL
);


--
-- Name: import_receipts; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.import_receipts (
    resource text NOT NULL,
    release_seq bigint NOT NULL,
    row_count bigint NOT NULL,
    projection_sha256 text NOT NULL,
    CONSTRAINT import_receipts_projection_sha256_check CHECK ((projection_sha256 ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT import_receipts_row_count_check CHECK ((row_count >= 0))
);


--
-- Name: indicators; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.indicators (
    code text NOT NULL,
    name text NOT NULL,
    category text NOT NULL,
    frequency text NOT NULL,
    unit text NOT NULL,
    freshness_status text,
    latest_reference_period text,
    source text NOT NULL
);


--
-- Name: observations; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.observations (
    code text NOT NULL,
    period text NOT NULL,
    value numeric NOT NULL,
    unit text NOT NULL,
    frequency text NOT NULL,
    scope text NOT NULL,
    source text NOT NULL,
    source_url text NOT NULL,
    validation_status text NOT NULL,
    layer text NOT NULL,
    published_at text,
    retrieved_at timestamp with time zone,
    raw_sha256 text NOT NULL,
    locator text,
    rights_url text,
    record_sha text NOT NULL,
    CONSTRAINT observations_layer_check CHECK ((layer = ANY (ARRAY['mvp'::text, 'supporting'::text]))),
    CONSTRAINT observations_record_sha_check CHECK ((record_sha ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT observations_scope_check CHECK ((scope = ANY (ARRAY['macro'::text, 'banking_system'::text]))),
    CONSTRAINT observations_validation_status_check CHECK ((validation_status = 'validated'::text))
);


--
-- Name: COLUMN observations.period; Type: COMMENT; Schema: bizmath
--

COMMENT ON COLUMN bizmath.observations.period IS 'Native annual, quarterly, monthly or daily publisher period label.';


--
-- Name: COLUMN observations.published_at; Type: COMMENT; Schema: bizmath
--

COMMENT ON COLUMN bizmath.observations.published_at IS 'Publisher date at the original precision, including month-only dates.';


--
-- Name: COLUMN observations.raw_sha256; Type: COMMENT; Schema: bizmath
--

COMMENT ON COLUMN bizmath.observations.raw_sha256 IS 'SHA-256 identifiers of original evidence, separated by spaces for derived series.';


--
-- Name: industry; Type: VIEW; Schema: bizmath
--

CREATE VIEW bizmath.industry AS
 SELECT code,
    period,
    value,
    unit,
    frequency,
    scope,
    source,
    source_url,
    validation_status,
    layer,
    published_at,
    retrieved_at,
    raw_sha256,
    locator,
    rights_url,
    record_sha
   FROM bizmath.observations
  WHERE (scope = 'banking_system'::text);


--
-- Name: releases; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.releases (
    seq bigint NOT NULL,
    release_id text NOT NULL,
    created_at timestamp with time zone NOT NULL,
    inputs_json jsonb NOT NULL,
    changed_resources jsonb NOT NULL,
    changed_rows integer NOT NULL,
    CONSTRAINT releases_changed_rows_check CHECK ((changed_rows >= 0)),
    CONSTRAINT releases_release_id_check CHECK ((release_id ~ '^[0-9a-f]{64}$'::text))
);


--
-- Name: reports; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.reports (
    document_id text NOT NULL,
    version text NOT NULL,
    title text NOT NULL,
    publisher text NOT NULL,
    report_type text NOT NULL,
    reference_period text,
    publication_date text,
    source_url text NOT NULL,
    rights_status text NOT NULL
);


--
-- Name: report_library; Type: VIEW; Schema: bizmath
--

CREATE VIEW bizmath.report_library AS
 SELECT reports.document_id,
    reports.version,
    reports.title,
    reports.publisher,
    reports.report_type,
    reports.reference_period,
    reports.publication_date,
    reports.source_url,
    reports.rights_status,
    NULL::text AS symbol
   FROM bizmath.reports
UNION ALL
 SELECT DISTINCT ((('issuer-'::text || f.symbol) || '-'::text) || (s.value ->> 'sha256'::text)) AS document_id,
    (s.value ->> 'version'::text) AS version,
    ((f.symbol || ' · '::text) || (s.value ->> 'version'::text)) AS title,
    b.name AS publisher,
    'issuer_document'::text AS report_type,
    NULL::text AS reference_period,
    "left"((s.value ->> 'available_at'::text), 10) AS publication_date,
    (s.value ->> 'source_url'::text) AS source_url,
    'approved_source_reference'::text AS rights_status,
    f.symbol
   FROM ((bizmath.financial_facts f
     JOIN bizmath.banks b USING (symbol))
     CROSS JOIN LATERAL jsonb_array_elements(f.sources_json) s(value))
  WHERE ((f.resource = 'financials'::text) AND ((s.value ->> 'lineage'::text) = 'independent_issuer'::text));


--
-- Name: revisions; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.revisions (
    revision_id bigint NOT NULL,
    release_seq bigint NOT NULL,
    resource text NOT NULL,
    record_key jsonb NOT NULL,
    previous_record jsonb NOT NULL
);


--
-- Name: revision_count; Type: VIEW; Schema: bizmath
--

CREATE VIEW bizmath.revision_count AS
 SELECT count(*) AS total
   FROM bizmath.revisions;


--
-- Name: revisions_revision_id_seq; Type: SEQUENCE; Schema: bizmath
--

ALTER TABLE bizmath.revisions ALTER COLUMN revision_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME bizmath.revisions_revision_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: schema_migrations; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.schema_migrations (
    version integer NOT NULL,
    sha256 text NOT NULL,
    applied_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: screener; Type: VIEW; Schema: bizmath
--

CREATE VIEW bizmath.screener AS
 SELECT DISTINCT ON (resource, symbol, code, scope, definition_version) resource,
    symbol,
    code,
    period,
    scope,
    value,
    unit,
    published_at,
    source_url,
    source_sha256,
    definition_version,
    rights_evidence,
    record_sha,
    sources_json,
    input_available_at
   FROM bizmath.financial_facts
  ORDER BY resource, symbol, code, scope, definition_version, period DESC;


--
-- Name: source_health; Type: TABLE; Schema: bizmath
--

CREATE TABLE bizmath.source_health (
    source_id text NOT NULL,
    provider text NOT NULL,
    mode text NOT NULL,
    role text NOT NULL,
    publication_schedule text,
    last_successful_check timestamp with time zone,
    health text
);


--
-- Name: banks banks_bank_id_key; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.banks
    ADD CONSTRAINT banks_bank_id_key UNIQUE (bank_id);


--
-- Name: banks banks_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.banks
    ADD CONSTRAINT banks_pkey PRIMARY KEY (symbol);


--
-- Name: benchmarks benchmarks_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.benchmarks
    ADD CONSTRAINT benchmarks_pkey PRIMARY KEY (code, period, scope, method, basis, definition_version);


--
-- Name: financial_facts financial_facts_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.financial_facts
    ADD CONSTRAINT financial_facts_pkey PRIMARY KEY (resource, symbol, code, period, scope, definition_version);


--
-- Name: financial_quality financial_quality_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.financial_quality
    ADD CONSTRAINT financial_quality_pkey PRIMARY KEY (resource, symbol, code, period, scope, definition_version);


--
-- Name: import_receipts import_receipts_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.import_receipts
    ADD CONSTRAINT import_receipts_pkey PRIMARY KEY (resource);


--
-- Name: indicators indicators_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.indicators
    ADD CONSTRAINT indicators_pkey PRIMARY KEY (code);


--
-- Name: observations observations_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.observations
    ADD CONSTRAINT observations_pkey PRIMARY KEY (code, period);


--
-- Name: releases releases_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.releases
    ADD CONSTRAINT releases_pkey PRIMARY KEY (seq);


--
-- Name: reports reports_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.reports
    ADD CONSTRAINT reports_pkey PRIMARY KEY (document_id, version);


--
-- Name: revisions revisions_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.revisions
    ADD CONSTRAINT revisions_pkey PRIMARY KEY (revision_id);


--
-- Name: schema_migrations schema_migrations_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.schema_migrations
    ADD CONSTRAINT schema_migrations_pkey PRIMARY KEY (version);


--
-- Name: source_health source_health_pkey; Type: CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.source_health
    ADD CONSTRAINT source_health_pkey PRIMARY KEY (source_id);


--
-- Name: financial_period; Type: INDEX; Schema: bizmath
--

CREATE INDEX financial_period ON bizmath.financial_facts USING btree (resource, symbol, period DESC);


--
-- Name: observation_period; Type: INDEX; Schema: bizmath
--

CREATE INDEX observation_period ON bizmath.observations USING btree (period DESC, code);


--
-- Name: observation_scope; Type: INDEX; Schema: bizmath
--

CREATE INDEX observation_scope ON bizmath.observations USING btree (scope, period DESC);


--
-- Name: release_identity; Type: INDEX; Schema: bizmath
--

CREATE INDEX release_identity ON bizmath.releases USING btree (release_id);


--
-- Name: financial_facts financial_facts_symbol_fkey; Type: FK CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.financial_facts
    ADD CONSTRAINT financial_facts_symbol_fkey FOREIGN KEY (symbol) REFERENCES bizmath.banks(symbol) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: financial_quality financial_quality_symbol_fkey; Type: FK CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.financial_quality
    ADD CONSTRAINT financial_quality_symbol_fkey FOREIGN KEY (symbol) REFERENCES bizmath.banks(symbol) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: import_receipts import_receipts_release_seq_fkey; Type: FK CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.import_receipts
    ADD CONSTRAINT import_receipts_release_seq_fkey FOREIGN KEY (release_seq) REFERENCES bizmath.releases(seq);


--
-- Name: observations observations_code_fkey; Type: FK CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.observations
    ADD CONSTRAINT observations_code_fkey FOREIGN KEY (code) REFERENCES bizmath.indicators(code) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: revisions revisions_release_seq_fkey; Type: FK CONSTRAINT; Schema: bizmath
--

ALTER TABLE ONLY bizmath.revisions
    ADD CONSTRAINT revisions_release_seq_fkey FOREIGN KEY (release_seq) REFERENCES bizmath.releases(seq) DEFERRABLE INITIALLY DEFERRED;


--
-- PostgreSQL database dump complete
--

\unrestrict P3JUlef6r4NVe4D4vfez8kDCGuC7SiyLdky2NExU8AdXrmyRJtnVG3tbg1bqqtU
