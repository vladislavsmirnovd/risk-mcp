# Changelog

All notable changes to this project. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
versions follow [SemVer](https://semver.org/). Rules for what must be recorded: `CONSTITUTION.md`, articles 21 and 25.

## [Unreleased]

### Added
- Repository skeleton: `CONSTITUTION.md`, `CHANGELOG.md`, pinned `requirements.txt` (Python 3.11, `mcp==2.3.0`).
- The three source projects as git submodules under `vendor/`.
- MCP server over stdio and Streamable HTTP (`make serve-stdio`, `make serve-http`), with a `--ping` development tool.
- Eight read-only tools: `query_loans`, `vintage_curve` (table and PNG), `score_applicant`, `cutoff_npv`, `fx_var`,
  `fx_limit`, `classify_complaint`, `complaint_spikes`.
- Isolating loader for the source projects (`vendor.py`) and `make artifacts` to check or copy their built data.
- Two-layer SQL guard: parser check plus a locked DuckDB connection, 500-row limit, 10-second timeout.
- Five resources and two prompts.
- Tests: 17 malicious SQL queries, every tool against published numbers, round trips in memory, over stdio and over HTTP.
- `make inspect-check`: lists the server with the official MCP Inspector over both transports.

### Deviations from the spec
- See `NOTES.md`, section *Deviations from the spec*: submodules instead of editable installs, parquet instead of a DuckDB
  file, five resources instead of four, `ping` behind a flag, one trailing semicolon accepted, optional `score_model`.
