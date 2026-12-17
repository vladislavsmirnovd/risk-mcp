# Connecting a client

Run `make setup` and `make artifacts` first. Every client below starts the same server.

## Claude Desktop

1. Open *Settings → Developer → Edit Config*. On macOS the file is
   `~/Library/Application Support/Claude/claude_desktop_config.json`.
2. Add the `risk-mcp` entry from [`claude_desktop_config.json`](claude_desktop_config.json) to `mcpServers`, next to the
   entries you already have. Replace the path: Claude Desktop does not start in this folder, so it must be absolute.
3. Restart Claude Desktop.

## Claude Code

From this folder, over stdio:

```bash
claude mcp add risk-mcp -- "$PWD/.venv/bin/python" -m risk_mcp.server
```

Or over HTTP, with `make serve-http` or `make docker-run` running in another terminal:

```bash
claude mcp add --transport http risk-mcp http://localhost:8000/mcp
```

Check with `claude mcp list`, or with `/mcp` inside a session. The two prompts appear as slash commands, for example
`/mcp__risk-mcp__risk_committee_memo`.

## MCP Inspector

`make inspect` opens the web interface on the stdio server. `make inspect-check` lists tools, resources and prompts from the
command line over both transports.
