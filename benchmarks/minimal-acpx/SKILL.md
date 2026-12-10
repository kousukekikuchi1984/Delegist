---
name: minimal-acpx
description: Run one coding task through a preinstalled ACP adapter.
---

Use `acpx --cwd PATH --agent ADAPTER --deny-all --non-interactive-permissions fail --no-fs --no-terminal --prompt-retries 0 --format quiet exec --file FILE`.
Choose the installed codex-acp, claude-agent-acp or "opencode acp" command. Use a prepared, isolated workspace. Check the exit status and independently verify the task.
