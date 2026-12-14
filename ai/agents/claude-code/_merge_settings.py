#!/usr/bin/env python3
"""
Merge the OpenObserve trace hook + telemetry env vars into a Claude Code
settings.json (or settings.local.json).

Traces come from openobserve_hooks.py, registered on `Stop` and
`SubagentStop`. Metrics and events come from Claude Code's native
OpenTelemetry exporter.

Reads config from stdin — one value per line, in this order:

    1. settings file path     e.g. /Users/me/.claude/settings.json
    2. hook command string    e.g. "python3 /Users/me/.claude/hooks/openobserve_hooks.py"
    3. OpenObserve base URL   e.g. https://api.openobserve.ai
    4. OpenObserve org        e.g. default
    5. Auth header value      e.g. "Basic <base64>" or "Bearer <token>"
    6. Stream name (optional) e.g. claude_code  (blank/omitted -> default)

Stdin is used (rather than env vars or argv) so the auth token never appears
in `ps` output or any subprocess environment block.

Behavior:
  - Adds/updates only the managed keys in `env`: the hook's
    TRACE_TO_OPENOBSERVE + OPENOBSERVE_* keys and the native
    CLAUDE_CODE_ENABLE_TELEMETRY + OTEL_* keys for metrics and events.
    Every other env key is preserved.
  - Removes the native trace keys (CLAUDE_CODE_ENHANCED_TELEMETRY_BETA,
    OTEL_TRACES_EXPORTER) that older installs wrote. The hook exports the
    traces; leaving both on would land every model call twice.
  - hooks.Stop and hooks.SubagentStop: an entry whose command ends with
    `openobserve_hooks.py` has its `command` updated in place (so a Python
    interpreter change between installs doesn't create duplicates). If an
    event has no such entry, one is appended. Hooks owned by other tools
    are left alone.
  - All other top-level keys (permissions, etc.) are left untouched.
  - Write is atomic: tempfile + os.replace.
"""
import json
import os
import pathlib
import sys
import tempfile


HOOK_FILENAME = "openobserve_hooks.py"
# Stop exports the main session's turns. SubagentStop exports a subagent's own
# transcript, which no Stop payload ever points at.
HOOK_EVENTS = ("Stop", "SubagentStop")
NATIVE_TRACE_ENV_KEYS = (
    "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA",
    "OTEL_TRACES_EXPORTER",
)


def register_hook(hooks: dict, event: str, hook_cmd: str) -> None:
    """Point `event`'s openobserve_hooks.py entry at hook_cmd, adding it if absent."""
    groups = hooks.get(event)
    if not isinstance(groups, list):
        groups = []

    found = False
    for grp in groups:
        if not isinstance(grp, dict):
            continue
        inner = grp.get("hooks")
        if not isinstance(inner, list):
            continue
        for h in inner:
            if not isinstance(h, dict) or h.get("type") != "command":
                continue
            cmd = h.get("command", "")
            if isinstance(cmd, str) and cmd.endswith(HOOK_FILENAME):
                # Update in place — this also normalizes the interpreter prefix.
                h["command"] = hook_cmd
                found = True

    if not found:
        groups.append({"hooks": [{"type": "command", "command": hook_cmd}]})
    hooks[event] = groups


def main() -> int:
    try:
        path = pathlib.Path(sys.stdin.readline().rstrip("\n"))
        hook_cmd = sys.stdin.readline().rstrip("\n")
        url = sys.stdin.readline().rstrip("\n")
        org = sys.stdin.readline().rstrip("\n")
        token = sys.stdin.readline().rstrip("\n")
        # Optional 6th line. Blank or omitted (EOF -> "") falls back to the
        # `default` stream.
        stream = sys.stdin.readline().rstrip("\n") or "default"
    except Exception as e:
        print(f"Failed to read config from stdin: {e}", file=sys.stderr)
        return 2

    if not path.name or not hook_cmd or not url or not org or not token:
        print("Missing required input on stdin (path, hook command, url, org, or token).", file=sys.stderr)
        return 2

    url = url.rstrip("/")
    # OpenObserve OTLP base endpoint. The OTel SDK appends /v1/metrics and
    # /v1/logs itself, so this must NOT end in a slash.
    endpoint = f"{url}/api/{org}"
    managed_env = {
        # Trace hook (openobserve_hooks.py), read by openobserve-telemetry-sdk.
        "TRACE_TO_OPENOBSERVE": "true",
        "OPENOBSERVE_URL": url,
        "OPENOBSERVE_ORG": org,
        "OPENOBSERVE_AUTH_TOKEN": token,
        "OPENOBSERVE_TRACES_STREAM_NAME": stream,
        # Native metrics + events.
        "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
        "OTEL_METRICS_EXPORTER": "otlp",
        "OTEL_LOGS_EXPORTER": "otlp",
        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
        "OTEL_EXPORTER_OTLP_ENDPOINT": endpoint,
        # stream-name routes the native OTLP logs into the same stream the
        # hook sends traces to (defaults to `default`; set a dedicated stream
        # to isolate Claude Code's telemetry). The card's detection still
        # matches via service_name = 'claude-code'. Metric streams are named
        # per-metric (claude_code_*) and are unaffected by this header.
        "OTEL_EXPORTER_OTLP_HEADERS": f"Authorization={token},stream-name={stream}",
    }

    settings = {}
    if path.exists() and path.stat().st_size > 0:
        try:
            settings = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"Existing settings file is not valid JSON: {path}", file=sys.stderr)
            return 1
        if not isinstance(settings, dict):
            print(f"Existing settings file root is not an object: {path}", file=sys.stderr)
            return 1

    # Merge env: drop the native trace keys, then add/update the managed keys.
    # Anything the user set that we don't manage is preserved.
    env = settings.get("env")
    if not isinstance(env, dict):
        env = {}
    for k in NATIVE_TRACE_ENV_KEYS:
        env.pop(k, None)
    env.update(managed_env)
    settings["env"] = env

    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    for event in HOOK_EVENTS:
        register_hook(hooks, event, hook_cmd)
    settings["hooks"] = hooks

    # Atomic write.
    d = path.parent
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="settings.", suffix=".tmp", dir=str(d))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2, sort_keys=False)
            f.write("\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise

    return 0


if __name__ == "__main__":
    sys.exit(main())
