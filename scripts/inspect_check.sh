#!/usr/bin/env bash
# Lists tools, resources and prompts with the official MCP Inspector (CLI mode) over stdio and Streamable HTTP.
set -euo pipefail
cd "$(dirname "$0")/.."
INSPECTOR=${INSPECTOR:-npx -y @modelcontextprotocol/inspector}
PY=.venv/bin/python
PORT=${PORT:-$($PY -c "import socket; s=socket.socket(); s.bind(('127.0.0.1', 0)); print(s.getsockname()[1])")}

count() { $PY -c "import json,sys; d=json.load(sys.stdin)['$1']; print(len(d), '$1:', ', '.join(str(x.get('uri') or x['name']) for x in d))"; }

$PY -m risk_mcp.server --transport http --port "$PORT" & server=$!
trap 'kill $server' EXIT
until curl -s -o /dev/null "http://127.0.0.1:$PORT/mcp"; do sleep 0.3; done

for target in "$PY -m risk_mcp.server" "http://127.0.0.1:$PORT/mcp --transport http"; do
  echo "== Inspector: $target"
  for what in tools resources prompts; do
    $INSPECTOR --cli $target --method "$what/list" | count "$what"
  done
  $INSPECTOR --cli $target --method tools/call --tool-name fx_limit --tool-arg capital_usd=50000000 | head -c 300; echo
done
