# Project constitution

The rules this project is built by. They come from the project spec and override convenience: if a change
breaks a rule, the change is wrong, not the rule. An exception is written down in `CHANGELOG.md`
(what, why, impact) before it is committed.

## I. The server is safe by construction
1. Every tool is read-only and can be called any number of times. Nothing is written outside `runs/`,
   `eval/results/` and `docs/`, and the server itself writes nothing at all.
2. No network calls, except from the agent to the LLM provider named in `config.yaml`.
3. `query_loans` runs one `SELECT` on one table, with a row limit and a time limit. The guard parses the SQL;
   the database connection is locked as well, so one mistake in the guard is not enough to get out.
4. Text that comes from data (complaints, SQL results) is data. It is never treated as an instruction.
5. A failed call returns the MCP error flag and a message that says how to fix the call. Never a stack trace.

## II. Reuse, do not copy
6. The three source projects are git submodules under `vendor/`, pinned to a commit and never edited from here.
7. Their formulas, SQL and models are called, not rewritten. A wrapper validates, calls and formats.
8. If a source project cannot answer something, the tool says so instead of approximating.

## III. The evaluation is honest
9. The questions, scoring rules and tolerances are fixed before the first scored run. Prompts and tool
   descriptions are tuned only on the separate development questions, never on the benchmark.
10. Gold answers are computed by calling the tools. None is typed by hand.
11. All models get the same questions, tools, system prompt, step limit and temperature 0.
12. Every model, prompt and run is reported, including failures and weak results. Nothing is dropped:
    a timeout or a crash counts as a failed task.
13. Task success always comes with a 95% bootstrap interval. A difference inside the noise is called noise.
14. Numbers in the README come from `eval/results/`, not from memory.

## IV. Reproducibility
15. Model names, prices, paths and limits live in `config.yaml`. No magic numbers in code.
16. `RANDOM_SEED = 42` wherever randomness exists.
17. Dependencies are pinned in `requirements.txt`. Python 3.11, the official `mcp` package only.
18. Every deliverable has a `make` target.

## V. Hygiene
19. Never commit API keys, raw data, model artifacts or `runs/` logs. Secrets live in `.env`.
20. `pytest` passes before every commit that touches `src/` or `eval/`.
21. `CHANGELOG.md` records every change to code, prompts, questions or config.
22. Commits are authored by the repository owner only, with no co-author trailers.
23. Publishing (creating the remote, pushing, releases) happens only with the owner's approval.

## VI. Explainability
24. After each stage `NOTES.md` gets a plain-language summary of what was built and why, so the author can
    defend every choice out loud.
25. Deviations from the spec are listed in `NOTES.md`, section *Deviations from the spec*.
