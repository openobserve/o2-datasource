---
# Rich, stepped setup card for the OpenObserve Data Sources panel.
# The frontmatter below IS the card (provider + steps + live detection). Adding a
# `card:` + `detect:` block is what turns this integration into the rich card.
card:
  name: Claude Code
  tagline: Trace every Claude Code turn and subagent, with metrics and events — no code changes.
  runtime: CLI agent
  setup_time: ~2 min
  logo: logo.svg
  tone: "#d97757"

# Live detection — "listening for the first event". The card polls a cheap COUNT
# over this stream/filter (windowed to listen-time). Claude Code's native OTLP
# exporter lands events in the logs stream as soon as a prompt is sent; metrics
# land in the `claude_code_*` streams. The per-turn span tree comes from the
# Stop / SubagentStop hook and lands under traces once the turn ends. We listen
# on the events stream because it is the first signal to arrive.
detect:
  stream_type: logs
  stream: default                # fallback; overridden by the stream_input value below
  # confirmed on ingest: Claude Code sets service_name = 'claude-code' on every signal
  filter: "service_name = 'claude-code'"

# Renders a "Stream Name" text field. Its value feeds the install command's
# {stream} placeholder AND the detection stream above, so what the installer
# writes to and what the card listens on can never drift. The installer points
# both the native OTLP logs and the hook's traces at this stream.
stream_input:
  label: Stream Name
  default: default
  placeholder: default
  help: 'Stream for Claude Code logs & traces. Leave as "default" or set a dedicated stream for them.'

doc_url: https://openobserve.ai/docs/integration/ai/claude-code-tracing/
slack_url: https://short.openobserve.ai/community

steps:
  - title: Run The Installer
    description: "One command installs the trace hook, registers it on `Stop` and `SubagentStop`, and writes Claude Code's native OpenTelemetry config for metrics and events into `settings.json`. Safe to re-run."
    chip: { kind: terminal, label: Terminal }
    complete_on: copy
    code:
      lang: bash
      text: |
        curl -fsSL https://raw.githubusercontent.com/openobserve/o2-datasource/main/ai/agents/claude-code/install.sh | bash -s -- \
          --url={url} \
          --org={org} \
          --stream={stream} \
          --token="Basic {token}" \
          --scope=global

  - title: Use Claude Code
    description: "Start a fresh session and run a turn in any project. Events and metrics ship over OTLP as you go; the hook ships a trace when each turn or subagent finishes, with the token usage of every model call."
    chip: { kind: run, label: Run }
    complete_on: detect
    detection_anchor: true

  - title: Check OpenObserve
    description: "Open **Logs** and select the stream you set above (default `default`) — you'll see events streaming in. The span tree per turn and per subagent is under **Traces** in that same stream (`service.name = claude-code`); metrics land in `claude_code_*`."
    chip: { kind: logs, label: Logs }
    complete_on: detect
    pills:
      - cost & tokens
      - tool decisions
      - model usage


fix_title: "Re-run The Installer And Restart Claude Code"
fix_body: "Telemetry comes from the hooks and env block in settings.json, read at session start. If nothing arrives, confirm both are present, then start a fresh session:"
fix_lang: bash
fix_snippet: |
  # confirm the Stop + SubagentStop hooks and the telemetry env are present
  cat ~/.claude/settings.json | grep -E "openobserve_hooks|CLAUDE_CODE_ENABLE_TELEMETRY"

  # if missing, re-run the installer (safe to re-run), then start a new session
troubleshooting:
  - q: "Turns run but no data appears"
    a: "Start a fresh Claude Code session after installing — hooks and the env block are read at session start, not mid-session."
  - q: "The hooks or env aren't in settings.json"
    a: "Re-run the installer (idempotent). Use `--scope=project` to write to the project's `.claude/settings.local.json` instead."
  - q: "Logs and metrics land but no traces"
    a: "Traces come from the hook, which runs when a turn or subagent finishes. Check `~/.claude/state/openobserve_hook.log` for `Processed N turns` lines. If the log is empty, the Python that runs the hook can't import `openobserve-telemetry-sdk`: re-run the installer."
  - q: "Subagent cost is missing"
    a: "Subagent turns are exported by the `SubagentStop` hook. Installs made before it was added only have `Stop`: re-run the installer."
  - q: "Auth errors in the OpenObserve logs"
    a: "The token must be `Basic <base64>` or `Bearer <token>`. Re-copy it from Manage Tokens above."


---

# Claude Code

Stream Claude Code's usage telemetry to OpenObserve with no code changes. The
installer registers a hook on `Stop` and `SubagentStop` that exports one trace
per turn, with the token usage of every model call, including subagents. It
also turns on Claude Code's native OpenTelemetry exporter for metrics and
events by writing the config into `settings.json`. The OpenObserve Data Sources
panel renders the stepped setup card from the frontmatter above.
