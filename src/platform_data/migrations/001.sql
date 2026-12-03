CREATE TABLE releases (
 seq INTEGER PRIMARY KEY, release_id TEXT NOT NULL, created_at TEXT NOT NULL,
 inputs_json TEXT NOT NULL, changed_resources TEXT NOT NULL, changed_rows INTEGER NOT NULL
);
CREATE TABLE banks (symbol TEXT PRIMARY KEY, bank_id TEXT NOT NULL UNIQUE, name TEXT, source_url TEXT, metadata TEXT NOT NULL);
CREATE TABLE indicators (code TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, frequency TEXT NOT NULL, unit TEXT NOT NULL, freshness_status TEXT, latest_reference_period TEXT, source TEXT NOT NULL);
CREATE TABLE observations (
 code TEXT NOT NULL REFERENCES indicators, period TEXT NOT NULL, value REAL NOT NULL,
 unit TEXT NOT NULL, frequency TEXT NOT NULL, scope TEXT NOT NULL, source TEXT NOT NULL,
 source_url TEXT, validation_status TEXT NOT NULL CHECK(validation_status='validated'),
 layer TEXT NOT NULL CHECK(layer IN ('mvp','supporting')), published_at TEXT, retrieved_at TEXT,
 raw_sha256 TEXT, locator TEXT, rights_url TEXT, record_sha TEXT NOT NULL, PRIMARY KEY(code,period)
);
CREATE INDEX observation_period ON observations(period DESC, code);
CREATE INDEX observation_scope ON observations(scope,period DESC);
CREATE TABLE reports (document_id TEXT NOT NULL, version TEXT NOT NULL, title TEXT NOT NULL, publisher TEXT NOT NULL,
 report_type TEXT NOT NULL, reference_period TEXT, publication_date TEXT, source_url TEXT NOT NULL, rights_status TEXT NOT NULL, PRIMARY KEY(document_id,version));
CREATE TABLE revisions (revision_id INTEGER PRIMARY KEY, release_seq INTEGER NOT NULL REFERENCES releases, resource TEXT NOT NULL, record_key TEXT NOT NULL, previous_record TEXT NOT NULL);
CREATE TABLE financial_facts (
 resource TEXT NOT NULL, symbol TEXT NOT NULL REFERENCES banks, code TEXT NOT NULL, period TEXT NOT NULL, scope TEXT NOT NULL,
 value REAL NOT NULL, unit TEXT NOT NULL, published_at TEXT NOT NULL, source_url TEXT NOT NULL, source_sha256 TEXT NOT NULL,
 definition_version TEXT NOT NULL, rights_evidence TEXT NOT NULL, record_sha TEXT NOT NULL, PRIMARY KEY(resource,symbol,code,period,scope,definition_version)
);
CREATE INDEX financial_period ON financial_facts(resource,symbol,period DESC);
CREATE TABLE benchmarks (code TEXT NOT NULL, period TEXT NOT NULL, scope TEXT NOT NULL, method TEXT NOT NULL,
 unit TEXT NOT NULL,value REAL NOT NULL,sample_size INTEGER NOT NULL CHECK(sample_size BETWEEN 1 AND 27),members_json TEXT NOT NULL,
 published_at TEXT NOT NULL,source_sha256 TEXT NOT NULL, rights_evidence TEXT NOT NULL, PRIMARY KEY(code,period,scope,method));
CREATE TABLE source_health (source_id TEXT PRIMARY KEY,provider TEXT NOT NULL,mode TEXT NOT NULL,role TEXT NOT NULL,publication_schedule TEXT,last_successful_check TEXT,health TEXT);
CREATE VIEW industry AS SELECT * FROM observations WHERE scope='banking_system';
CREATE VIEW screener AS SELECT f.* FROM financial_facts AS f WHERE NOT EXISTS (
 SELECT 1 FROM financial_facts n WHERE n.symbol=f.symbol AND n.resource=f.resource AND n.code=f.code AND n.scope=f.scope
 AND n.definition_version=f.definition_version AND n.period>f.period
);
