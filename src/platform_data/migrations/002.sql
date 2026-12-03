ALTER TABLE financial_facts ADD COLUMN sources_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE financial_facts ADD COLUMN input_available_at TEXT;
ALTER TABLE benchmarks RENAME TO prior_benchmarks;
CREATE TABLE benchmarks (
 code TEXT NOT NULL, period TEXT NOT NULL, scope TEXT NOT NULL, method TEXT NOT NULL,
 basis TEXT NOT NULL, definition_version TEXT NOT NULL, unit TEXT NOT NULL, value REAL NOT NULL,
 sample_size INTEGER NOT NULL CHECK(sample_size BETWEEN 1 AND 27), members_json TEXT NOT NULL,
 published_at TEXT NOT NULL, source_sha256 TEXT NOT NULL, rights_evidence TEXT NOT NULL,
 inputs_json TEXT NOT NULL,
 PRIMARY KEY(code, period, scope, method, basis, definition_version)
);
INSERT INTO benchmarks
 SELECT code,period,scope,method,'legacy','legacy',unit,value,sample_size,members_json,
        published_at,source_sha256,rights_evidence,'{}' FROM prior_benchmarks;
DROP TABLE prior_benchmarks;
CREATE TABLE financial_quality (
 resource TEXT NOT NULL, symbol TEXT NOT NULL REFERENCES banks, code TEXT NOT NULL,
 period TEXT NOT NULL, scope TEXT NOT NULL, definition_version TEXT NOT NULL, missing_reason TEXT NOT NULL,
 source_sha256 TEXT NOT NULL, published_at TEXT NOT NULL, sources_json TEXT NOT NULL,
 PRIMARY KEY(resource,symbol,code,period,scope,definition_version)
);
