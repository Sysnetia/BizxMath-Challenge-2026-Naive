# AGENTS.md

## Project context

BIZMATH is a Vietnamese economic and financial data platform developed by Team Economics for BizxMath Challenge 2026. The current MVP covers the banking sector and targets 27 bank stocks. For new historical collection, start on 1 January 2015 or the first later available period. Preserve validated earlier observations and their original evidence. Collect through the latest published period at the native frequency.

Read `README.md` for the project direction. Treat its architecture and technology choices as proposals unless they are already implemented.

The 17 P0 economic targets are defined in `src/data_collection/indicator_inventory.py` (`TARGETS`). Total mobilized funding growth is archived. The seven MVP benchmarks are CASA, NPL, ROA, ROE, CIR, credit growth and deposit growth for the 27-bank data contract. Preserve NIM and CAR as deferred definitions. Private calculations may run on traceable, validated inputs. Publication requires a separately approved immutable release with rights for each input and derived field.

## Working in this repository

- Inspect the relevant code, dependencies, existing conventions and `git status` before making changes.
- Stay within the assigned task. Respect module ownership and coordinate through existing data contracts and interfaces.
- Reuse working components. Prefer simple, maintainable solutions over new frameworks or abstractions without a demonstrated need.
- Preserve existing behavior and unrelated changes. Do not rewrite shared schemas, architecture or documentation unless the task requires it.
- Keep changes focused. Do not commit, push, merge, switch branches or deploy without explicit authorization.

## Data sources and permissions

- Prefer official APIs and structured downloads before web crawling or OCR. Verify endpoints and source definitions before integrating them.
- Choose one qualified primary source per definition. Retain alternatives for a documented difference in scope, history, cadence, validation or fallback. Schedule source checks around publication and record observation, release, fetch and change times separately.
- Check automated access, storage, processing, commercial use, derived-data and redistribution rights separately. Record the source, terms, evidence and review date.
- Do not assume public access or an open-source connector grants data usage rights. Keep unverified sources out of publication and scheduled ingestion. The project owner authorizes the official NHNN public download UI for historical research, for JSON 1/404/403/382/354/353/363 and monthly PDF 23, while no applicable prohibition or access restriction has been identified. Use the private cloud authorization registry for internal processing, storage, backup and authenticated team access. Record the publisher assessment separately, respect site limits and stop on denial, login or CAPTCHA.
- Keep research-only data and its derived outputs separate from commercial-ready data. Publish or export data only where permitted.
- Keep credentials, restricted datasets and large raw files out of Git.
- For GitHub and cloud releases, check the rights of each payload, including text excerpts, legacy ledgers and test inputs. The repository's software licence covers code. Third-party datasets retain their source licences and attribution requirements.

- Use the official JSON export as the sole acquisition and validation channel for each NHNN indicator with a JSON definition. Hold unresolved fields for review and process independent fields. The monthly customer-rate series (dataset 23) is the only active NHNN PDF selection. Retain existing originals and local replay for retired sources.
- Production economic observations may come from approved APIs, Official Structured Data Exports (JSON/CSV), or official periodic PDF report series. Official policy-event PDFs may be accepted as documented exceptions.
- An export must be offered systematically by the official publisher, show evidence of continued publication, and permit the automated access method used. Python must download the original, record the requested period and checksum, reproduce the observations, and validate them before publication. Assess cloud storage and redistribution separately.
- Select indicators with evidence of continuing publication and useful coverage at their native frequency. The historical start can vary. Keep irregular or stale series in the supporting dataset and label any admitted delayed series with its lag.
- All production observations must be generated through reproducible Python ingestion or extraction. Manual transcription of production values is prohibited.
- Non-periodic articles, scattered publications and manually maintained economic-value ledgers are not valid production sources.
- Blocked or rejected indicators must remain visible in the inventory and must not be silently replaced with manual values.

## Data integrity and pipelines

- Use incremental collection with bounded overlap and content-addressed originals. Before cleanup, inspect dependencies, references, versions and checksums. Preserve unique evidence, replay inputs and legacy archives. Record actual file and space changes.

- Record which date ranges the publisher answered, which files reached an export limit, and which observation periods passed validation. Use the public date filter for smaller exports when supported, with sequential requests and resumable receipts. A no-data notice records a source response.

- Preserve source provenance, definitions, units, reporting scope, observation periods, native frequency, publication dates and revisions. Retain document and page references where applicable.
- Never fabricate observations, silently fill missing values with zero or combine incompatible series. Document transformations and derived calculations.
- Distinguish official banking-system statistics from benchmarks of the covered banks. Record sample coverage and aggregation methods. Keep consolidated and standalone financial statements separate.
- For historical valuations, use only information available at the valuation date. Do not interpret correlation as causation.
- Make data pipelines reproducible and idempotent, with historical backfill, incremental updates and bounded retries where applicable. Keep failed or unvalidated records out of published datasets.
- Use `python -m src.pipeline` for scheduled work. Declare each source's cadence, budget, rights and downstream dependencies in the existing registry. Test retries, revisions and unchanged inputs against the last verified release. Restrict approved internal handoffs to the authenticated research instance. Bind access to the reviewed manifest and enforce withdrawal at read time. Public display, judges and cloud processing require separate rights.
- Retain permitted raw data and original reports for verification and reprocessing. Track revisions and avoid duplicate downloads. Respect retention and removal obligations.

## Verification and handoff

- Run the relevant tests and, where permitted, verify data connectors against real sources. Use clearly labeled fixtures for tests; never present them as collected data.
- Follow verified setup and test commands from the repository. Do not claim a feature works, a source is licensed or a test passes without evidence.
- If blocked, record the limitation and continue with independent work within scope. Flag shared-interface changes that require team coordination.
- Summarize the changes, actual test results, unresolved issues and commands needed to reproduce the work. Keep documentation proportionate to the task.

## Platform release

- Serve released observations through SQLite and FastAPI. Keep Drive file IDs, original reports, OCR text, OAuth credentials and private analytics outside public routes and Git. Record a rights decision for each use and version.
- Restrict Drive collection to the two approved RAW and OCR roots. Keep the retired third-party OCR archive isolated from calculations. Prefer receipted issuer originals, and distinguish an OCR match from a verified financial statement.
- Run the application smoke tests and replay after changing the database/API contract. Report market feed freshness separately from delivery of release events over SSE.

- Run public database releases through the validated manifest, least-privilege PostgreSQL roles and a single active writer schedule. Prove a cloud dispatch, scheduled run and recovery before transferring responsibility from Windows.

Read docs/COMPLETION_LEDGER.json when resuming release work. Reuse verification for unchanged inputs, dependencies, rights and environments. Test the affected scope and record its evidence and merge status before advancing to the next independent release.
