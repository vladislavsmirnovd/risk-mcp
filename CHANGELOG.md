# Changelog

All notable changes to this project. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
versions follow [SemVer](https://semver.org/). Rules for what must be recorded: `CONSTITUTION.md`, articles 21 and 25.

## [Unreleased]

## [0.1.0] - 2026-12-18

First public release.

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
- Agent (`make ask`): MCP client over stdio, tool-calling loop of up to 8 steps, Ollama and Anthropic providers, JSONL logs.
- Benchmark: 30 questions and 2 prompt injections, gold answers computed from tool calls, bootstrap intervals, failure labels, ablation of
  tool descriptions. Results for qwen3:8b (29/30), qwen2.5:7b (23/30) and llama3.1:8b (19/30).
- Dockerfile, client configuration for Claude Desktop and Claude Code, Inspector screenshot, demo GIF recorded from a live run.
- README, and NOTES with a summary of every stage and seven interview answers.

### Changed
- `fx_var` description explains how to ask for one calendar year; the system prompt says that an error is not a reason to give up. Both were made on development
  questions before the benchmark was frozen.

### Fixed
- Scorer: a tool call typed as text no longer counts as an answer. One verdict changed after the freeze, llama3.1:8b from 20 to 19 of 30.

### Security
- The `Host` header is checked also when the server listens on 0.0.0.0, where the SDK turns the check off by default.

### Deviations from the spec
- See `NOTES.md`, section *Deviations from the spec*: submodules instead of editable installs, parquet instead of a DuckDB
  file, five resources instead of four, `ping` behind a flag, one trailing semicolon accepted, optional `score_model`.

[Unreleased]: https://github.com/vladislavsmirnovd/risk-mcp/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/vladislavsmirnovd/risk-mcp/releases/tag/v0.1.0
