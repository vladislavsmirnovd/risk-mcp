# Notes

Plain-language notes: what was built at each stage, why, and how to explain it.

## SDK choice

`mcp==2.3.0`, the official Python SDK, pinned in `requirements.txt`. Checked on 17 December 2026.

- PyPI has two living lines: 1.x (last release 1.30.0, September 2026) and 2.x (last release 2.3.0, October 2026).
  The docs at py.sdk.modelcontextprotocol.io call v2 "the current stable release line".
- v2 targets the 2026-07-28 revision of the MCP spec, and its client and server still talk to older peers: they agree
  on a protocol version when they connect. So v2 does not lock out hosts that have not upgraded.
- The API differs from v1 examples on the internet: `FastMCP` became `MCPServer`, transport options moved from the
  constructor to `run()`, fields are `snake_case` (`is_error`, `structured_content`), and one `Client` class connects
  in memory, over stdio and over HTTP.
- An exception that is not a `ToolError` reaches the model only as "Error executing tool X". The details stay in the
  server log, which is the "never leak a stack trace" rule of the spec, enforced by the SDK itself.

## Stage 1: server skeleton

`src/risk_mcp/server.py` builds the server in `create_server()`. `make serve-stdio` and `make serve-http` start the same
object over two transports. `ping` returns the version; it is registered only with the `--ping` flag, because the spec
asks for exactly eight tools in the finished server.

## Stage 2: tools

**The three projects cannot be installed together.** Each is a repository with a Python package called `src` and no
`pyproject.toml`. Installed side by side, the last one would overwrite the others. `vendor.py` imports each project in
isolation: put its root on the path, import, take its modules out of `sys.modules`, keep them in a private table. The
source repositories stay untouched and are pinned as submodules.

**Wrappers are thin.** Vintage SQL, scorecard points, NPV formulas, VaR tests, the limit rule and the classifier are all
called from the source projects. The tests compare tool output with the tables those projects publish.

**The SQL guard has two layers.**
1. `guards.py` parses the query with DuckDB's own parser. It allows one `SELECT` (or `WITH ... SELECT`) and looks at the
   syntax tree: the only table is `loans`, the only table functions are `range`, `generate_series` and `unnest`. Text
   tricks with comments or quotes do not work, because the check reads the tree and not the text.
2. The connection is locked: external access is off and the configuration is frozen. If the first layer had a hole,
   DuckDB would still refuse to read a file or load an extension.

Then a limit of 500 rows is added around the query, and a timer interrupts it after 10 seconds.

**Errors teach.** Every range check says what is wrong and what a valid value looks like ("level must be between 0.9 and
0.999, got 99. Write 0.99 for 99%."). The call returns `is_error = true`, so the model knows it failed and can retry.

**Where a tool refuses.** FHS models exist only at 99%, because the FX project stored their quantiles at that level. The
Basel traffic light is returned only for 99% and 250 days or more. The scorecard does not score FICO below 660,
because it never saw such loans.

## Stage 3: resources and prompts

Five resources (three READMEs, `schema://loans`, `glossary://risk`) and two prompts. The schema is generated from DuckDB
`DESCRIBE` plus one hand-written description per column; a test fails if a column has no description.

## Deviations from the spec

| Spec | What was done | Why |
|---|---|---|
| Vendor repos installed in editable mode | Submodules loaded by `vendor.py` | All three packages are called `src` and have no `pyproject.toml` |
| `query_loans` reads the project's DuckDB file | Reads `loans.parquet` into an in-memory DuckDB table | The project stores parquet; there is no DuckDB file |
| Four resources | Five | The spec lists five: three READMEs, the schema and the glossary |
| `ping` tool | Only with `--ping` | With it there would be nine tools instead of eight |
| Semicolons are blocked | One trailing semicolon is accepted | Models often add it and it is harmless; two statements are still rejected |
| `cutoff_npv` has three inputs | A fourth, optional `score_model` | The study has two scores; LightGBM, its main model, is the default |
