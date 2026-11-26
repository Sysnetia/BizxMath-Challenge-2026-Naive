# AGENTS.md

## Project context

BIZMATH is a Vietnamese economic and financial data platform developed by Team Economics for BizxMath Challenge 2026. The current MVP focuses on the banking sector, targeting 27 bank stocks and historical data from 2015 onward, subject to source coverage.

Read `README.md` for the project direction. Treat its architecture and technology choices as proposals unless they are already implemented.

## Working in this repository

- Inspect the relevant code, dependencies, existing conventions and `git status` before making changes.
- Stay within the assigned task. Respect module ownership and coordinate through existing data contracts and interfaces.
- Reuse working components. Prefer simple, maintainable solutions over new frameworks or abstractions without a demonstrated need.
- Preserve existing behavior and unrelated changes. Do not rewrite shared schemas, architecture or documentation unless the task requires it.
- Keep changes focused. Do not commit, push, merge, switch branches or deploy without explicit authorization.

## Data sources and permissions

- Prefer official APIs and structured downloads before web crawling or OCR. Verify endpoints and source definitions before integrating them.
- Check automated access, storage, processing, commercial use, derived-data and redistribution rights separately. Record the source, terms, evidence and review date.
- Do not assume public access or an open-source connector grants data usage rights. Disable automated collection when access permission is unverified; do not bypass access controls or rate limits.
- Keep research-only data and its derived outputs separate from commercial-ready data. Publish or export data only where permitted.
- Keep credentials, restricted datasets and large raw files out of Git.

## Data integrity and pipelines

- Preserve source provenance, definitions, units, reporting scope, observation periods, native frequency, publication dates and revisions. Retain document and page references where applicable.
- Never fabricate observations, silently fill missing values with zero or combine incompatible series. Document transformations and derived calculations.
- Distinguish official banking-system statistics from benchmarks of the covered banks. Record sample coverage and aggregation methods. Keep consolidated and standalone financial statements separate.
- For historical valuations, use only information available at the valuation date. Do not interpret correlation as causation.
- Make data pipelines reproducible and idempotent, with historical backfill, incremental updates and bounded retries where applicable. Keep failed or unvalidated records out of published datasets.
- Retain permitted raw data and original reports for verification and reprocessing. Track revisions and avoid duplicate downloads. Respect retention and removal obligations.

## Verification and handoff

- Run the relevant tests and, where permitted, verify data connectors against real sources. Use clearly labeled fixtures for tests; never present them as collected data.
- Follow verified setup and test commands from the repository. Do not claim a feature works, a source is licensed or a test passes without evidence.
- If blocked, record the limitation and continue with independent work within scope. Flag shared-interface changes that require team coordination.
- Summarize the changes, actual test results, unresolved issues and commands needed to reproduce the work. Keep documentation proportionate to the task.
