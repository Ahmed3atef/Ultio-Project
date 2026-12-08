@AGENTS.md
@.agents/rules/memory.local.md

## Claude Code Notes

- `AGENTS.md` is the single source of rules for every agent. Change rules there, not here. `.agents/` holds the skills, tools, hooks, subagent roles and memory that Claude Code shares with Codex and Antigravity (see `.agents/README.md`).
- The bench in `frappe-bench/` is created inside the devcontainer, and its Frappe version (v15 or v16) can change. Do not assume a version; check it only when the task needs it.
- Hooks in `.claude/settings.json` run the shared checks in `.agents/hooks/`: edits to core apps (`frappe`, `erpnext`, `hrms`) are denied, and every `git commit` asks the user first. After a Python edit in a custom app, a hook runs that app's pre-commit ruff hooks.
- Personal settings go in `.claude/settings.local.json` (gitignored). Personal instructions and memory go in `.agents/rules/memory.local.md` (see Memory in AGENTS.md), which is imported above.
- Skills come from `.agents/sync.sh`. Subagents in `.claude/agents/` are generated from `.agents/roles/`.
- Auto memory stays on. Use it only for notes about Claude Code itself; put preferences and work facts in `.agents/rules/memory.local.md` so the other agents see them too.
