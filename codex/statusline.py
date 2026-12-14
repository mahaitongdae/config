"""A Codex statusline provider using newline-delimited MCP over stdio."""

import json
import subprocess
import sys
import time
from pathlib import Path


URI = "ui://starship-footer/footer"
TOOL = {
    "name": "statusline",
    "title": "Starship footer",
    "description": "Show Git, context, token usage, limits and model in the Codex footer.",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {
        "openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}
    },
}


def text(*children, color=None, bold=False):
    props = {"preserveWhitespace": True}
    if color:
        props["color"] = color
    if bold:
        props["weight"] = "bold"
    return {"type": "text", "props": props, "children": list(children)}


def color(p):
    return "green" if p < 50 else "yellow" if p < 80 else "red"


def tokens(n):
    if n >= 1_000_000:
        return f"{n // 100_000 / 10:g}M"
    if n >= 10_000:
        return f"{(n + 500) // 1000}k"
    return f"{n // 100 / 10:g}k" if n >= 1000 else str(n)


def git(cwd, *args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
        cwd=cwd, stderr=subprocess.DEVNULL, timeout=0.8,
        encoding="utf-8", errors="replace",
    ).rstrip("\n")


_last = None


def directory(cwd):
    global _last
    if _last and _last[0] == cwd and time.monotonic() < _last[1]:
        return _last[2]
    path = Path(cwd)
    home = Path.home()
    short = Path("~") / path.relative_to(home) if path.is_relative_to(home) else path
    suffix = []
    try:
        top = Path(git(cwd, "rev-parse", "--show-toplevel"))
        short = Path(top.name) / path.resolve().relative_to(top)
        lines = git(cwd, "status", "--porcelain=v2", "--branch",
                    "--untracked-files=normal", "--ignore-submodules=dirty").splitlines()
        headers = dict(row[2:].split(" ", 1) for row in lines if row.startswith("# branch."))
        branch = headers.get("branch.head")
        if branch == "(detached)":
            branch = headers.get("branch.oid", "")[:7]
        changes = [row[2:4] for row in lines if row.startswith(("1 ", "2 ", "u "))]
        ahead, behind = headers.get("branch.ab", "+0 -0").split()
        flags = "".join(mark for mark, show in (
            ("+", any(x != "." for x, y in changes)),
            ("!", any(y != "." for x, y in changes)),
            ("?", any(row.startswith("? ") for row in lines)),
            ("⇡", int(ahead)), ("⇣", int(behind)),
        ) if show)
        if branch:
            suffix.extend([" on ", text("\ue0a0 " + branch, color="magenta", bold=True)])
        if flags:
            suffix.append(text(f" [{flags}]", color="red"))
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    label = str(Path(*short.parts[-3:]))
    result = text(text(label, color="cyan", bold=True), *suffix)
    _last = cwd, time.monotonic() + 3, result
    return result


def five_hour(account):
    limits = account.get("rate_limits") or []
    for item in sorted(limits, key=lambda v: v.get("limit_id") != "codex"):
        for key in ("primary_limit", "secondary_limit"):
            window = item.get(key) or {}
            if window.get("window_minutes") == 300:
                return window.get("used_percent")


def render(state):
    thread = state.get("thread") or {}
    fields = []
    if name := thread.get("name"):
        fields.append(text("❯ " + " ".join(name.split()), color="yellow", bold=True))
    if cwd := (thread.get("workspace") or {}).get("cwd"):
        fields.append(directory(cwd))

    usage = thread.get("usage") or {}
    used = (usage.get("context") or {}).get("used_percentage")
    if used is not None:
        p = round(used)
        n = min(8, max(0, (p * 8 + 50) // 100))
        bar = "▓" * n + "░" * (8 - n)
        fields.append(text("ctx ", text(f"{p}% {bar}", color=color(p))))
    total = usage.get("total") or {}
    tin, tout = total.get("total_input_tokens"), total.get("output_tokens")
    if tin is not None and tout is not None:
        fields.append(text(f"in {tokens(tin)} out {tokens(tout)}", color="status-metadata"))
    cached = total.get("cache_read_input_tokens")
    if tin and cached is not None:
        # Codex provides totals across this thread, not the last request alone.
        hit = round(cached * 100 / tin)
        fields.append(text("cache ", text(f"{hit}%", color=color(100 - hit))))
    cost = (usage.get("cost") or {}).get("total_cost_usd")
    if cost is not None:
        fields.append(text(f"${cost:.2f}", color="yellow"))
    five = five_hour(state.get("account") or {})
    if five is not None:
        fields.append(text("5h ", text(f"{five:.0f}%", color=color(round(five)))))
    model = thread.get("model") or {}
    if label := model.get("display_name"):
        parts = [text(label, color="blue", bold=True)]
        if effort := model.get("reasoning_level"):
            low = effort in ("none", "low", "medium", "minimal")
            parts.append(text(" " + effort, color="status-metadata" if low else "magenta",
                              bold=not low and effort != "high"))
        fields.append(text(*parts))
    if not fields:
        return None
    return {
        "type": "row", "props": {"gap": 1, "rowGap": 0, "wrap": "wrap"},
        "children": [fields[0]] + [text(text("· ", color="status-metadata"), f)
                                   for f in fields[1:]],
    }


def respond(method, params):
    if method == "initialize":
        return {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": "starship-footer", "version": "1.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        if params.get("name") != TOOL["name"]:
            raise ValueError("Unknown tool name")
        return {
            "content": [{"type": "text", "text": f"The statusline resource is {URI}."}]
        }
    if method == "resources/list":
        return {
            "resources": [
                {"name": "footer", "uri": URI, "mimeType": "application/json"}
            ]
        }
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        if params.get("uri") != URI:
            raise ValueError("Unknown resource URI")
        state = params.get("_meta", {}).get("com.openai/codex-statusline-state", {})
        return {
            "contents": [
                {
                    "uri": URI,
                    "mimeType": "application/json",
                    "text": json.dumps(render(state), ensure_ascii=False),
                }
            ]
        }
    raise KeyError(method)


def main():
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or not isinstance(
                request.get("method"), str
            ):
                reply["error"] = {"code": -32600, "message": "Invalid request"}
            elif "id" not in request:
                continue
            else:
                reply["id"] = request["id"]
                reply["result"] = respond(request["method"], request.get("params", {}))
        except json.JSONDecodeError:
            reply["error"] = {"code": -32700, "message": "Parse error"}
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        except (TypeError, ValueError, AttributeError):
            reply["error"] = {"code": -32602, "message": "Invalid parameters"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
