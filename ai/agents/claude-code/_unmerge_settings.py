#!/usr/bin/env python3
"""
Strip the OpenObserve telemetry config from a Claude Code settings.json
(or settings.local.json).

Reads the settings file path from stdin (one line).

Removes the managed env keys this integration writes (the trace hook's
OPENOBSERVE_* keys and the native OTLP keys) and the `Stop` / `SubagentStop`
hook entries that point at openobserve_hooks.py. Entries are found by filename
suffix, so a Python interpreter change between install and uninstall does not
leave one behind. Hooks owned by other tools are left alone. If `env`, a hook
event or `hooks` becomes empty it is removed entirely, so no dead keys are
left behind. Other top-level keys (permissions, anything not ours) are
untouched.

Note: the OTEL_* keys are treated as managed by this integration (the
installer overwrites them), so uninstall removes them. If you point Claude
Code at another OTLP backend after uninstalling, re-set those vars.
"""
import json
import os
import pathlib
import sys
import tempfile


HOOK_FILENAME = "openobserve_hooks.py"
HOOK_EVENTS = ("Stop", "SubagentStop")
MANAGED_ENV_KEYS = (
    # trace hook
    "TRACE_TO_OPENOBSERVE",
    "OPENOBSERVE_URL",
    "OPENOBSERVE_ORG",
    "OPENOBSERVE_AUTH_TOKEN",
    "OPENOBSERVE_TRACES_STREAM_NAME",
    # native OTLP metrics + events
    "CLAUDE_CODE_ENABLE_TELEMETRY",
    "OTEL_METRICS_EXPORTER",
    "OTEL_LOGS_EXPORTER",
    "OTEL_EXPORTER_OTLP_PROTOCOL",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    # native traces, written by older installs
    "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA",
    "OTEL_TRACES_EXPORTER",
)


def strip_hook(hooks: dict, event: str) -> None:
    """Drop `event`'s entries that point at openobserve_hooks.py."""
    groups = hooks.get(event)
    if not isinstance(groups, list):
        return
    new_groups = []
    for grp in groups:
        if not isinstance(grp, dict):
            new_groups.append(grp)
            continue
        inner = grp.get("hooks")
        if not isinstance(inner, list):
            new_groups.append(grp)
            continue
        new_inner = [
            h for h in inner
            if not (
                isinstance(h, dict)
                and h.get("type") == "command"
                and isinstance(h.get("command"), str)
                and h["command"].endswith(HOOK_FILENAME)
            )
        ]
        if new_inner:
            grp["hooks"] = new_inner
            new_groups.append(grp)
    if new_groups:
        hooks[event] = new_groups
    else:
        hooks.pop(event, None)


def main() -> int:
    try:
        path = pathlib.Path(sys.stdin.readline().rstrip("\n"))
    except Exception as e:
        print(f"Failed to read settings path from stdin: {e}", file=sys.stderr)
        return 2

    if not path.name or not path.exists() or path.stat().st_size == 0:
        return 0

    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        print(f"Existing settings not valid JSON: {path}", file=sys.stderr)
        return 1
    if not isinstance(settings, dict):
        return 0

    # Strip our env vars.
    env = settings.get("env")
    if isinstance(env, dict):
        for k in MANAGED_ENV_KEYS:
            env.pop(k, None)
        if env:
            settings["env"] = env
        else:
            settings.pop("env", None)

    hooks = settings.get("hooks")
    if isinstance(hooks, dict):
        for event in HOOK_EVENTS:
            strip_hook(hooks, event)
        if hooks:
            settings["hooks"] = hooks
        else:
            settings.pop("hooks", None)

    # Atomic write.
    d = path.parent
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
