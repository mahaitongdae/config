#!/bin/bash
set -eu
provider="$(cd "$(dirname "$0")" && pwd)/statusline.py"
exec codex --enable tui_extensions_statusline \
  -c "mcp_servers.starship-footer={command='python3',args=['-I','-u','$provider']}" \
  -c "tui.status_line_provider={server='starship-footer',tool='statusline'}" "$@"
