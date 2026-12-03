-- Private SQLite projection. No public migration, release or backup opens this file.
CREATE TABLE IF NOT EXISTS research_runs (
 seq INTEGER PRIMARY KEY, release_id TEXT NOT NULL, created_at TEXT NOT NULL,
 changed_resources TEXT NOT NULL, changed_rows INTEGER NOT NULL, authorization TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS research_sources (
 id INTEGER PRIMARY KEY, source_sha256 TEXT NOT NULL, source_url TEXT, sources_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS research_values (
 resource TEXT NOT NULL, symbol TEXT NOT NULL, code TEXT NOT NULL, period TEXT NOT NULL,
 scope TEXT NOT NULL, definition_version TEXT NOT NULL, value REAL, unit TEXT NOT NULL,
 missing_reason TEXT, source_id INTEGER NOT NULL REFERENCES research_sources,
 published_at TEXT, record_sha TEXT NOT NULL,
 CHECK ((value IS NULL) = (missing_reason IS NOT NULL)),
 PRIMARY KEY(resource,symbol,code,period,scope,definition_version)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS research_dates ON research_values(resource,period DESC,symbol,code);
CREATE INDEX IF NOT EXISTS research_metric ON research_values(resource,code,symbol,period);
CREATE TABLE IF NOT EXISTS research_screen_periods (symbol TEXT PRIMARY KEY, fiscal_period TEXT, price_date TEXT);
CREATE TABLE IF NOT EXISTS research_reports (
 document_id TEXT NOT NULL, version TEXT NOT NULL, title TEXT NOT NULL, publisher TEXT NOT NULL,
 report_type TEXT NOT NULL, reference_period TEXT, publication_date TEXT, source_url TEXT NOT NULL,
 rights_status TEXT NOT NULL, symbol TEXT NOT NULL, PRIMARY KEY(document_id,version)
);
CREATE TABLE IF NOT EXISTS research_benchmarks (
 code TEXT NOT NULL, period TEXT NOT NULL, scope TEXT NOT NULL, method TEXT NOT NULL,
 basis TEXT NOT NULL, definition_version TEXT NOT NULL, unit TEXT NOT NULL, value REAL NOT NULL,
 sample_size INTEGER NOT NULL CHECK(sample_size BETWEEN 1 AND 27), members_json TEXT NOT NULL,
 published_at TEXT, source_sha256 TEXT NOT NULL, rights_evidence TEXT NOT NULL, inputs_json TEXT NOT NULL,
 PRIMARY KEY(code,period,scope,method,basis,definition_version)
);
CREATE VIEW IF NOT EXISTS research_facts AS
 SELECT v.resource,v.symbol,v.code,v.period,v.scope,v.definition_version,v.value,v.unit,v.published_at,
 s.source_url,s.source_sha256,'authenticated_team_local_only' AS rights_evidence,v.record_sha,s.sources_json,
 v.published_at AS input_available_at,CASE WHEN v.resource='quotes' THEN 'historical_eod' END AS market_status
 FROM research_values v JOIN research_sources s ON v.source_id=s.id WHERE v.value IS NOT NULL;
CREATE VIEW IF NOT EXISTS research_quality AS
 SELECT v.resource,v.symbol,v.code,v.period,v.scope,v.definition_version,v.missing_reason,
 s.source_sha256,v.published_at,s.sources_json FROM research_values v JOIN research_sources s ON v.source_id=s.id
 WHERE v.value IS NULL;
CREATE VIEW IF NOT EXISTS research_screener AS
 SELECT f.* FROM research_screen_periods p JOIN research_facts f ON f.symbol=p.symbol
 WHERE (f.resource='ratios' AND f.period=p.fiscal_period) OR
 (f.resource IN ('valuations','prices','shares') AND f.period=p.price_date);
