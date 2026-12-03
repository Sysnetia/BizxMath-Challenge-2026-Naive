CREATE OR REPLACE VIEW bizmath_team_finance.research_facts AS
    SELECT v.resource,v.symbol,v.code,v.period,v.scope,v.definition_version,v.value,v.unit,v.published_at,
           s.source_url,s.source_sha256,'owner-private-azure-20261204'::text AS rights_evidence,
           v.record_sha,s.sources_json,v.published_at AS input_available_at,
           CASE WHEN v.resource='quotes' THEN 'historical_eod' END AS market_status
    FROM bizmath_team_finance.research_values v JOIN bizmath_team_finance.research_sources s ON s.id=v.source_id
    WHERE v.value IS NOT NULL;
CREATE OR REPLACE VIEW bizmath_team_finance.research_quality AS
    SELECT v.resource,v.symbol,v.code,v.period,v.scope,v.definition_version,v.missing_reason,s.source_sha256,
           v.published_at,s.sources_json FROM bizmath_team_finance.research_values v
    JOIN bizmath_team_finance.research_sources s ON s.id=v.source_id WHERE v.value IS NULL;
CREATE OR REPLACE VIEW bizmath_team_finance.research_screener AS
    SELECT f.* FROM bizmath_team_finance.research_screen_periods p
    JOIN bizmath_team_finance.research_facts f ON f.symbol=p.symbol
    WHERE (f.resource='ratios' AND f.period=p.fiscal_period)
       OR (f.resource IN ('valuations','prices','shares') AND f.period=p.price_date);
CREATE OR REPLACE VIEW bizmath_team_finance.research_report_library AS
    SELECT * FROM bizmath.report_library WHERE symbol IS NULL
    UNION ALL SELECT * FROM bizmath_team_finance.research_reports;
GRANT SELECT ON bizmath_team_finance.research_runs,bizmath_team_finance.research_facts,
    bizmath_team_finance.research_quality,bizmath_team_finance.research_screener,
    bizmath_team_finance.research_report_library TO bizmath_team_metadata_reader;
