# Offbeat

@AGENTS.md

See [AGENTS.md](AGENTS.md) for setup, commands, architecture, conventions, pairing steps, MCP tools, and privacy rules.

## Claude Code Notes

- **Slash commands**: Project commands live in `.claude/commands/` (`setup`, `sync`, `weekly-summary`).
- **Register MCP server**:
  ```bash
  uv sync --extra mcp
  claude mcp add offbeat -- uv run --directory "$(pwd)" offbeat mcp
  ```
- **Non-interactive CLI calls**: Prefer `--json`, `--no-open`, `--offline`, and `--no-pair-wait` / `--timeout` when invoking `offbeat` via the Bash tool so commands return cleanly without blocking.
