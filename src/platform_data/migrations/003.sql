CREATE VIEW report_library AS
 SELECT document_id,version,title,publisher,report_type,reference_period,publication_date,source_url,rights_status,NULL AS symbol FROM reports
 UNION ALL
 SELECT 'issuer-' || f.symbol || '-' || json_extract(source.value,'$.sha256') AS document_id,
        json_extract(source.value,'$.version') AS version,
        f.symbol || ' · ' || json_extract(source.value,'$.version') AS title,
        b.name AS publisher,'issuer_document' AS report_type, NULL AS reference_period,
        substr(json_extract(source.value,'$.available_at'),1,10) AS publication_date,
        json_extract(source.value,'$.source_url') AS source_url,'approved_source_reference' AS rights_status,
        f.symbol AS symbol
 FROM financial_facts f JOIN banks b ON b.symbol=f.symbol, json_each(f.sources_json) AS source
 WHERE f.resource='financials' AND json_extract(source.value,'$.lineage')='independent_issuer'
 GROUP BY f.symbol,source.value;
