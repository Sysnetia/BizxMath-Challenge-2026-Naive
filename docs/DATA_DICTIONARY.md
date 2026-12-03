# PostgreSQL data dictionary

Schema 1 · Release `e2a90c7e4f1019482c10dcce4e3673c1629a96647c405afdb7a9780201435d6f` · 2026-12-03T14:04:55.233518+00:00

[Machine-readable catalog](database/dictionary.json) · [Excel workbook](database/dictionary.xlsx)

## banks

Team bank universe and approved public identifiers.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| symbol | text | No | PK | Team bank ticker. |
| bank_id | text | No |  | Stable team roster identifier. |
| name | text | Yes |  | Display name. |
| source_url | text | Yes |  | Public evidence URL(s). |
| metadata | jsonb | No |  | Public roster attributes as JSON. |

## benchmarks

Sample statistics by period, scope, calculation method and definition version.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| code | text | No | PK | Series or metric identifier. |
| period | text | No | PK | Observation period at its native reporting frequency. |
| scope | text | No | PK | Reporting population or accounting scope. |
| method | text | No | PK | Aggregation method. |
| basis | text | No | PK | Basis of the calculation. |
| definition_version | text | No | PK | Version of the metric definition or calculation. |
| unit | text | No |  | Source measurement unit. |
| value | numeric | No |  | Validated value in the recorded unit. |
| sample_size | integer | No |  | Count of covered banks. |
| members_json | jsonb | No |  | Covered bank tickers. |
| published_at | timestamp with time zone | No |  | Publication date or instant at the precision supplied. |
| source_sha256 | text | No |  | Content fingerprint of source evidence. |
| rights_evidence | jsonb | No |  | Rights evidence references for approved use. |
| inputs_json | jsonb | No |  | Fingerprints of release or calculation inputs. |

## financial_facts

Rights-cleared issuer, market and valuation measurements with versioned inputs.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| resource | text | No | PK | Public resource name. |
| symbol | text | No | PK, banks.symbol | Team bank ticker. |
| code | text | No | PK | Series or metric identifier. |
| period | text | No | PK | Observation period at its native reporting frequency. |
| scope | text | No | PK | Reporting population or accounting scope. |
| value | numeric | No |  | Validated value in the recorded unit. |
| unit | text | No |  | Source measurement unit. |
| published_at | timestamp with time zone | No |  | Publication date or instant at the precision supplied. |
| source_url | text | No |  | Public evidence URL(s). |
| source_sha256 | text | No |  | Content fingerprint of source evidence. |
| definition_version | text | No | PK | Version of the metric definition or calculation. |
| rights_evidence | jsonb | No |  | Rights evidence references for approved use. |
| record_sha | text | No |  | Canonical normalized record checksum. |
| sources_json | jsonb | No |  | Versioned source evidence for this record. |
| input_available_at | timestamp with time zone | Yes |  | When the required inputs became available. |

## financial_quality

Missing-value reasons for approved financial records.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| resource | text | No | PK | Public resource name. |
| symbol | text | No | PK, banks.symbol | Team bank ticker. |
| code | text | No | PK | Series or metric identifier. |
| period | text | No | PK | Observation period at its native reporting frequency. |
| scope | text | No | PK | Reporting population or accounting scope. |
| definition_version | text | No | PK | Version of the metric definition or calculation. |
| missing_reason | text | No |  | Reason a financial value is unavailable. |
| source_sha256 | text | No |  | Content fingerprint of source evidence. |
| published_at | timestamp with time zone | No |  | Publication date or instant at the precision supplied. |
| sources_json | jsonb | No |  | Versioned source evidence for this record. |

## import_receipts

Release and hash of each complete validated table projection.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| resource | text | No | PK | Public resource name. |
| release_seq | bigint | No | releases.seq | Release sequence associated with this change. |
| row_count | bigint | No |  | Number of validated rows. |
| projection_sha256 | text | No |  | Hash over ordered normalized records. |

## indicators

Definition, unit, frequency and freshness of each economic series.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| code | text | No | PK | Series or metric identifier. |
| name | text | No |  | Display name. |
| category | text | No |  | Inventory grouping. |
| frequency | text | No |  | Native observation frequency. |
| unit | text | No |  | Source measurement unit. |
| freshness_status | text | Yes |  | Operational freshness classification. |
| latest_reference_period | text | Yes |  | Latest period available for this series. |
| source | text | No |  | Publisher or producing source. |

## industry

Banking-system observations in the released economic series.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| code | text | Yes |  | Series or metric identifier. |
| period | text | Yes |  | Observation period at its native reporting frequency. |
| value | numeric | Yes |  | Validated value in the recorded unit. |
| unit | text | Yes |  | Source measurement unit. |
| frequency | text | Yes |  | Native observation frequency. |
| scope | text | Yes |  | Reporting population or accounting scope. |
| source | text | Yes |  | Publisher or producing source. |
| source_url | text | Yes |  | Public evidence URL(s). |
| validation_status | text | Yes |  | Result of release validation. |
| layer | text | Yes |  | MVP or supporting release layer. |
| published_at | text | Yes |  | Publication date or instant at the precision supplied. |
| retrieved_at | timestamp with time zone | Yes |  | Fetch timestamp for the source input. |
| raw_sha256 | text | Yes |  | SHA-256 of original evidence. |
| locator | text | Yes |  | Page, table or structured field reference. |
| rights_url | text | Yes |  | Rights evidence URL. |
| record_sha | text | Yes |  | Canonical normalized record checksum. |

## observations

Validated macroeconomic and banking-system values at native frequency.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| code | text | No | PK, indicators.code | Series or metric identifier. |
| period | text | No | PK | Native annual, quarterly, monthly or daily publisher period label. |
| value | numeric | No |  | Validated value in the recorded unit. |
| unit | text | No |  | Source measurement unit. |
| frequency | text | No |  | Native observation frequency. |
| scope | text | No |  | Reporting population or accounting scope. |
| source | text | No |  | Publisher or producing source. |
| source_url | text | No |  | Public evidence URL(s). |
| validation_status | text | No |  | Result of release validation. |
| layer | text | No |  | MVP or supporting release layer. |
| published_at | text | Yes |  | Publisher date at the original precision, including month-only dates. |
| retrieved_at | timestamp with time zone | Yes |  | Fetch timestamp for the source input. |
| raw_sha256 | text | No |  | SHA-256 identifiers of original evidence, separated by spaces for derived series. |
| locator | text | Yes |  | Page, table or structured field reference. |
| rights_url | text | Yes |  | Rights evidence URL. |
| record_sha | text | No |  | Canonical normalized record checksum. |

## releases

Ordered publication events with versioned input fingerprints.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| seq | bigint | No | PK | Monotonic release sequence. |
| release_id | text | No |  | SHA-256 identity of the public input set. |
| created_at | timestamp with time zone | No |  | Publication event timestamp. |
| inputs_json | jsonb | No |  | Fingerprints of release or calculation inputs. |
| changed_resources | jsonb | No |  | Resources changed in the upstream event. |
| changed_rows | integer | No |  | Number of changed records reported by the upstream release. |

## report_library

Catalog editions and approved independent issuer references.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| document_id | text | Yes |  | Stable document identifier. |
| version | text | Yes |  | Edition or migration version. |
| title | text | Yes |  | Document title. |
| publisher | text | Yes |  | Document publisher. |
| report_type | text | Yes |  | Catalog report category. |
| reference_period | text | Yes |  | Period covered by the document. |
| publication_date | text | Yes |  | Publisher date at supplied precision. |
| source_url | text | Yes |  | Public evidence URL(s). |
| rights_status | text | Yes |  | Edition-level rights classification. |
| symbol | text | Yes |  | Team bank ticker. |

## reports

Publisher catalog with edition, source reference and rights status.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| document_id | text | No | PK | Stable document identifier. |
| version | text | No | PK | Edition or migration version. |
| title | text | No |  | Document title. |
| publisher | text | No |  | Document publisher. |
| report_type | text | No |  | Catalog report category. |
| reference_period | text | Yes |  | Period covered by the document. |
| publication_date | text | Yes |  | Publisher date at supplied precision. |
| source_url | text | No |  | Public evidence URL(s). |
| rights_status | text | No |  | Edition-level rights classification. |

## revision_count

Aggregate revision count exposed to the operations API.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| total | bigint | Yes |  | Total revision records. |

## revisions

Previous public record and the release that replaced or withdrew it.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| revision_id | bigint | No | PK | Generated revision identifier. |
| release_seq | bigint | No | releases.seq | Release sequence associated with this change. |
| resource | text | No |  | Public resource name. |
| record_key | jsonb | No |  | Natural key of the revised row. |
| previous_record | jsonb | No |  | Previous public row as JSON. |

## schema_migrations

Ordered schema versions with code checksums and application time.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| version | integer | No | PK | Edition or migration version. |
| sha256 | text | No |  | SHA-256 of the migration source with normalized line endings. |
| applied_at | timestamp with time zone | No |  | Time the DDL was applied. |

## screener

Latest observation for each bank, resource, code, scope and methodology.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| resource | text | Yes |  | Public resource name. |
| symbol | text | Yes |  | Team bank ticker. |
| code | text | Yes |  | Series or metric identifier. |
| period | text | Yes |  | Observation period at its native reporting frequency. |
| scope | text | Yes |  | Reporting population or accounting scope. |
| value | numeric | Yes |  | Validated value in the recorded unit. |
| unit | text | Yes |  | Source measurement unit. |
| published_at | timestamp with time zone | Yes |  | Publication date or instant at the precision supplied. |
| source_url | text | Yes |  | Public evidence URL(s). |
| source_sha256 | text | Yes |  | Content fingerprint of source evidence. |
| definition_version | text | Yes |  | Version of the metric definition or calculation. |
| rights_evidence | jsonb | Yes |  | Rights evidence references for approved use. |
| record_sha | text | Yes |  | Canonical normalized record checksum. |
| sources_json | jsonb | Yes |  | Versioned source evidence for this record. |
| input_available_at | timestamp with time zone | Yes |  | When the required inputs became available. |

## source_health

Publication cadence, operating mode and last known check by source.

| Field | PostgreSQL type | Nullable | Key | Meaning |
| --- | --- | --- | --- | --- |
| source_id | text | No | PK | Operational source registry key. |
| provider | text | No |  | Registered provider. |
| mode | text | No |  | Source collection mode. |
| role | text | No |  | Role in the collection pipeline. |
| publication_schedule | text | Yes |  | Expected publication cadence. |
| last_successful_check | timestamp with time zone | Yes |  | Last successful source check. |
| health | text | Yes |  | Observed operational state. |
