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

## Stage 4: the agent

`python -m risk_mcp.agent "<question>" --model qwen3:8b`. Four small files:
- `client.py` starts the server as a subprocess, connects over stdio and lists tools, resources and prompts. A model can only call
  functions, so the client adds one function of its own, `read_resource`. It is not a server tool and is not counted in tool choice.
- `providers.py` turns MCP schemas into the format of each model API. MCP uses plain JSON Schema, so this is renaming keys.
- `loop.py` is the loop itself: 8 steps at most, then one turn without tools for the final answer.
- Each run is saved to `runs/` as JSONL: every call with its arguments, the cut result, tokens and time.

Ollama's default context window silently cuts long prompts. Eight tool schemas with the results need more, so `num_ctx` is 16,384.
Current Claude models do not accept `temperature`; their provider sets `effort` instead. No API credentials were available,
so that provider is tested for schema conversion only and has never called the real API.

## Stage 5: evaluation

**Protocol.** Five development questions (`eval/dev_questions.yaml`) were used to debug the prompt and the descriptions. Then the 30
questions, the tolerances and the prompt were committed, and only after that came the first scored run. Gold answers are computed by `score.py`
from tool calls. Numbers must match within 1%, counts exactly. Every question ends with a request for one `ANSWER:` line, so that the
scorer does not have to guess which number in a paragraph is the answer.

**What was tried before the freeze.** Version 1 of the prompt and descriptions, on the development questions: qwen3:8b 5/5, qwen2.5:7b 3/5,
llama3.1:8b 3/5. Two changes followed: `fx_var` now explains how to ask for one calendar year, and the prompt says that an error in a call does not mean the question
cannot be answered. Version 2: 5/5, 3/5, 4/5. Tuning stopped there.

**What was changed after the freeze: one bug in the scorer.** llama3.1:8b typed a tool call as text instead of making it, and the scorer found the
right month inside its arguments. A typed call no longer counts as an answer. One verdict of 96 changed: llama3.1:8b went from 20 to 19.

**Reading the results.**
- All models reached every needed tool with full descriptions (recall 100%), and nobody made up a number without calling a tool.
- 13 of the 19 failures are bad arguments. The only failure of qwen3:8b is of this kind: it tried the value `mortgage`, got an error that
  listed `MORTGAGE`, `RENT` and `OWN`, and then picked `OWN`.
- The models never opened a resource with full descriptions, not even after an error that named `schema://loans`. What the model must know belongs in the tool
  description or in the error, not in a document it may read.
- "Misread the result" for llama3.1:8b includes a Kupiec p-value below 0.05 read as a pass.

**Ablation.** The planned comparison was the best local model: 29 against 27 of 30, +7 points with an interval of [-7, +20], so no proven effect. That model
is near the ceiling, so I also ran the other two: +23 [+10, +40] for qwen2.5:7b and +17 [0, +33] for llama3.1:8b. The share of calls with an error rose for all
three, from 9–23% to about 44%. Strong models repair their calls, weak ones do not.

**The worst kind of error is silent.** `fx_limit` takes the budget in percent. Without the description two models pass 0.01 for 1% and get
a limit of $115,296 instead of $11.5 million. Nothing fails. A better schema would remove the trap, for example by taking the budget in dollars.

**What the benchmark does not show.** The author of the tools wrote the questions. There is one run per question. The models are small and local. Thirty questions cannot separate
models that are 10 points apart. Two injection texts are a demonstration, not a security test.

## Stage 6: packaging

- **Docker.** `make docker-run` publishes the port on 127.0.0.1 only, because the server has no login. Inside the container it has to listen on 0.0.0.0, and then
  the SDK switches off its check of the `Host` header. That check stops a web page from reaching a local server through a DNS trick, so `server.py` sets it explicitly; a test sends
  a foreign `Host` and expects a refusal. The image contains the data and models, so do not push it to a public registry without checking their licences.
- **Demo.** `scripts/record_demo.py` (macOS fonts) runs the real CLI in a pseudo-terminal and draws its output with the original timing.
- **Clients.** Checked in Claude Code (stdio), with the Inspector (stdio, HTTP and the container) and with the project's own agent. Not checked in Claude Desktop.

## Interview questions

**1. What is MCP, and how do tools, resources and prompts differ?**
MCP is a standard way to connect AI applications to data and functions. Without it, every application needs its own integration with every system: M applications and N systems
give M×N adapters. With it, each side implements the protocol once. I wrote one server, and Claude Code, the Inspector and my own agent use it unchanged. Calling an API
directly is fine for one application; MCP pays off when there are several, or when the client must discover what is available.
The three parts differ in who decides to use them. *Tools* are functions the model decides to call. *Resources* are documents the application or user chooses to load. *Prompts* are
ready-made requests the user picks, like slash commands.

**2. stdio or Streamable HTTP?**
With stdio the client starts the server as a subprocess and talks through stdin and stdout. There is no port and no login, and it is right for one user on one machine. With Streamable HTTP the server runs
on its own, and many clients reach it at a URL. That is right for a team, and it needs authentication, TLS and rate limits. The tools are the same; only the last line of `server.py` differs.

**3. How does the tool-calling loop work?**
(1) The client asks the server for its tools and gets names, descriptions and JSON schemas. (2) They are sent to the model with the question. The provider writes them into the prompt as text, so they take
tokens in the context window on every turn: about 7,200 tokens per question with full descriptions and 3,600 with one line for qwen2.5:7b. (3) The model does not run anything. It returns a structured request: tool
name and arguments. (4) My code executes it through MCP and appends the result to the conversation. (5) The model sees the result and either calls another tool or answers. It stops at an answer or after 8 steps.

**4. Why do tool descriptions matter?**
The description is all the model knows about a tool. With one-line descriptions qwen2.5:7b fell from 23 to 16 of 30, and llama3.1:8b from 19 to 14. The strongest model lost 2, which is within the noise. The tool was
still chosen correctly (recall 96–100%); units, formats and allowed values got lost. So a description should say when to use the tool, when to use another one, and the unit and format of each argument.

**5. How is it safe?**
Safety does not rely on the model. Every tool is read-only. SQL goes through a parser that allows one `SELECT` on one table, then through a connection that cannot touch files or the network, with row and time limits.
17 malicious queries are in the tests. Inputs are checked, errors never show a stack trace. The evaluation shows why this matters: the best model followed one of two injected orders, and the worst possible outcome was a wrong answer.
For production I would add login and roles, rate limits, an audit log of who asked what, separate database credentials with read-only rights, TLS, and a review of what data may go to an outside model.

**6. Which model was best, and where do small models fail?**
qwen3:8b, 29 of 30. Small models choose the right tool but fill in arguments badly: a missing start date, a category in their own words, a percent as a fraction. The second gap is recovery: the weaker models
give up after an error or describe the fix instead of making it. Next I would: accept near matches for category names and suggest the closest one, replace percentages with unambiguous amounts, return the period used at the top of
the result, add questions that need three or more steps, repeat the runs, and compare with a cloud model.

**7. How would this become an internal tool, for example at Higgsfield?**
The same pattern works for any company with data people ask about every day, such as usage, generation costs, payments, refunds and support tickets. (1) Collect the 30 questions people really ask. (2) Write a few narrow read-only tools over the
existing warehouse and code, not one tool that does everything. (3) Turn the questions into a benchmark with computed answers, and run it on every change of a tool, a prompt or a model. (4) Serve it over HTTP behind the company login, with an audit log, and connect
it to the chat people already use. (5) Choose the model by cost per solved task. Actions that change something, such as refunds, come later and with a human approval step.

## Deviations from the spec

| Spec | What was done | Why |
|---|---|---|
| Vendor repos installed in editable mode | Submodules loaded by `vendor.py` | All three packages are called `src` and have no `pyproject.toml` |
| `query_loans` reads the project's DuckDB file | Reads `loans.parquet` into an in-memory DuckDB table | The project stores parquet; there is no DuckDB file |
| Four resources | Five | The spec lists five: three READMEs, the schema and the glossary |
| `ping` tool | Only with `--ping` | With it there would be nine tools instead of eight |
| Semicolons are blocked | One trailing semicolon is accepted | Models often add it and it is harmless; two statements are still rejected |
| `cutoff_npv` has three inputs | A fourth, optional `score_model` | The study has two scores; LightGBM, its main model, is the default |
| Ablation on the best local model | Also on the other two | The best model is near the ceiling, so one comparison says little |
| One API model in the evaluation | Three local models; the third is qwen3:8b | No API credentials; the provider is ready but unused |
| Temperature 0 for every model | Only for local models | Current Claude models reject the parameter |
| Demo question uses three tools | One more part added to the question (the peso limit) | The original question needs only two tools |
