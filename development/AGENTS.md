# AGENTS.md

Rules for every coding agent in this workspace (Claude Code, Codex, Antigravity). When two rules conflict, Hard Rules win, then the Workflow, then the other sections of this file, then the skills.

## Project Map

- This repository is the development environment (devcontainer, installer, site profiles, agent configuration). Feature work happens in the custom apps.
- `frappe-bench/` is created inside the devcontainer and is not in git. Each app in `frappe-bench/apps/` is its own git repository: run git commands for an app inside its folder.
- Core apps are `frappe`, `erpnext` and `hrms`. Every other app in `frappe-bench/apps/` is a custom app.
- The bench runs Frappe v15 or v16, and the version can change. Do not assume it. When the task depends on it, read `frappe-bench/apps/frappe/frappe/__init__.py`.
- This repository has a `version-15` and a `version-16` branch. A change to the environment usually needs one branch for each.

## Hard Rules

1. Never edit core apps. Implement every change in the target custom app with hooks or overrides. A hook denies edits to core apps.
2. Never commit without explicit user approval of that commit. A hook or rule asks the user before each `git commit`.
3. Never present a result you did not get. If you did not run a test or command, say "not run" and why. Never call a guess a result.
4. Never run commands, tests or data changes against staging or live sites. Assume that reported errors and data come from staging or live sites, unless the user says they are from local.
5. Always reply in English, even when the user writes in Arabic.

## Workflow

1. **Diagnose.** Read `.agents/rules/memory.local.md` and the `SKILL.md` of each relevant skill. Check whether the behavior already exists or works. Find the root cause and the impacted files. Reproduce on a local site before you fix (skill `fix-issue`).
2. **Propose.** Give the fix options, direct and concise. Wait for explicit user approval before you edit code or configuration. One approval covers the agreed change; ask again when the scope grows.
3. **Implement.** Change only the approved delta (see Change Scope). For tiny bug fixes, be fast and minimal. For features and rework, prioritize clear structure and intent.
4. **Verify.** Run the app's pre-commit hooks (`ruff`, `ruff-format`) on the touched files. Add or update a `FrappeTestCase` for each behavior change, and run it on a local site (see Commands). If you cannot run it, say so (Hard Rule 3).
5. **Report.** List the changed files and why each changed, and what you verified. Then mention, briefly and with your reason, any optional hardening or defensive logic you identified. Do not implement it.
6. **Stop.** Do not move to downstream steps (commit, push, merge request, backport, deploy) unless the user asks.

## Change Scope

- Adhere to strict minimalism. Prefer the smallest patch that solves the requirement, and keep diffs narrow and isolated.
- Do not refactor, restyle or reformat unrelated code. Do not introduce opportunistic cleanup.
- Preserve the existing coding style and structure in touched files. Keep functions small and modular (skill `code-style`).
- Keep function and variable names unchanged unless the task requires a change.
- Do not add defensive or fallback logic, or extra guards, ifs and checks, unless they are part of the explicit requirement. Suggest them in the report (Workflow step 5).
- Respect the app override order that the user states in the task.
- Do not make cross-app changes when the user asked for app-local changes.
- Group changes by relevance into focused module files. Do not mix unrelated feature logic in one file.
- Remove dead methods immediately; do not leave no-op placeholders. If a dead method is a hooked doc-event handler, remove its entry in `hooks.py` in the same change.
- In non-Python files, do not add trailing empty lines at the end of the file if they did not exist before. In Python files, `ruff-format` controls the end of the file.
- Resolve cherry-pick conflicts surgically. Do not apply blanket `--ours` or `--theirs` to all conflicted files (skill `resolve-backport-conflicts`). After you resolve them, verify that the commit diff holds only the intended cherry-picked delta and no unrelated local changes.

## Comments & Docstrings

- Add plain-English comments or docstrings only when the intent is not already obvious. Do not restate clear code.
- Give each new module file a module-level docstring that states its purpose and the responsibility of each method. When a change adds or removes a method in a module that has such a docstring, update the docstring.
- Add method-level docstrings or comments for non-obvious parts.
- Keep comments strictly technical. Never add comments or messages in code that speak to the user.
- Place newly added `@frappe.whitelist` methods at the bottom of the file or class. This rule wins over the function order in skill `code-style`.

## Engineering Principles

These principles apply to new and changed code only. They never justify refactoring code outside the requested change (see Change Scope).

### Python Style (PEP 8)
- Follow PEP 8 as the app's `pyproject.toml` configures it: line length 110, 4-space indentation, double quotes. Core apps (`frappe`, `erpnext`, `hrms`) use tabs; never edit them.
- Use `snake_case` for functions, variables, and modules; `PascalCase` for classes; `UPPER_SNAKE_CASE` for module constants.
- Put imports at the top of the module in three groups: standard library, then `frappe`/`erpnext`/`hrms`, then the local app. No wildcard imports. Import inside a function only to break a circular import or to load an optional app.
- Add type hints to new public functions and whitelisted methods. Frappe validates whitelisted argument types from these hints. Use `TYPE_CHECKING` imports for type-only references to other apps.
- Raise errors with `frappe.throw(_("..."))` or a specific Frappe exception. Never use a bare `except:`. Catch only the exception you handle, and re-raise after cleanup.
- No mutable default arguments. No `print`; use `frappe.logger()` or `frappe.log_error()`.

### SOLID in Frappe Code
- Single responsibility: a controller runs the lifecycle; calculation, validation, and posting logic go into small functions or focused service modules (for example `utils/leasing_payment_validation.py`).
- Open/closed: extend standard behavior through hooks (`doc_events`, `override_doctype_class`, `override_whitelisted_methods`, `doctype_js`, custom app hooks), never by editing core or another app.
- Liskov substitution: an override keeps the parent's method signature and return type and calls `super()`. Extend a returned collection (for example `get_valid_reference_doctypes()`); do not replace it.
- Interface segregation: a whitelisted method does one action and takes only the arguments it needs.
- Dependency inversion: when an app supports more than one accounting backend (`alqamzi_system`, `fabrica_accounting`), depend on a shared base class or compat function, and select the concrete class in one place (see `fabrica_factoring/overrides/backend.py`, `fabrica_leasing/utils/payment_request_compat.py`).

### Design Patterns
Use a pattern only when it removes real duplication or coupling. Do not add an abstraction for a single use.
- Template method: the Frappe lifecycle (`validate`, `before_submit`, `on_submit`, ...) is the template. Put logic in the correct hook; never call lifecycle methods by hand.
- Mixin or abstract base: share behavior across controllers with a mixin or `ABC` base placed before the concrete parent, for example `class AlqamziFactoringPaymentEntry(AbstractFactoringPaymentEntry, AlqamziPaymentEntry)`.
- Strategy or registry: when behavior depends on a type (reference doctype, entry type, backend), map the type to a handler in a dict or a custom hook read with `frappe.get_hooks()`, instead of a long `if/elif` chain.
- Adapter: keep schema differences between apps in one compat module; callers do not call `meta.has_field()` themselves.

### Frappe Patterns
- Data access: use the ORM (`frappe.get_doc`, `frappe.db.get_value`, `frappe.get_all`) for simple reads and `frappe.qb` for joins and aggregates. Use parameterized `frappe.db.sql` only as a last resort. Never format input into SQL. Read settings with `frappe.db.get_single_value()`; do not hard-code configuration or statuses.
- Transactions: never call `frappe.db.commit()` or `frappe.db.rollback()` in request or document-event code. For multi-document operations, use `frappe.db.savepoint()` and roll back to that savepoint. Lock rows that must not change concurrently with `for_update=True`.
- Override chains: `override_doctype_class` keeps only the last installed app's class. Before you add one, check the active class on the site and inherit from it, or use `doc_events` when a hook is enough.
- Schema: ship changes as DocType JSON, fixtures, or Custom Fields and Property Setters created in `after_migrate` or patches. Sync functions are idempotent and append options; they never overwrite another app's options.
- Permissions: whitelisted methods check permission explicitly (`frappe.has_permission`, `doc.check_permission`). Use `ignore_permissions=True` only for system-generated documents.
- Whitelisted methods: validate every argument. Restrict methods that change data to POST (`@frappe.whitelist(methods=["POST"])`). Use `allow_guest=True` only with explicit security checks. Return dicts or lists and let Frappe serialize them.
- Translations: wrap user-facing strings in `_()` in Python and `__()` in JavaScript.
- Background work: run long or bulk work with `frappe.enqueue`, not in the request.
- Client scripts: use the Form API (`frm.set_query`, `frm.set_value`, `frm.set_df_property`), not DOM manipulation. Change child rows with `frappe.model.set_value(row.doctype, row.name, field, value)`. Use `frappe.ui.Dialog`, `frappe.msgprint`, `frappe.confirm`, and `frappe.prompt`, not browser popups.
- Tests: add or update a `FrappeTestCase` in the app's test module for each behavior change.

## Commands

Run these from `development/` inside the devcontainer.

```bash
# Run tests on a local site. Tests can write to the site: do not use a site with data you need.
frappe-bench/env/bin/python scripts/run_tests.py --app <app> --site <site>
frappe-bench/env/bin/python scripts/run_tests.py --module <dotted.module> --site <site> --test <test name>

# Run the app's own lint and format hooks on touched files
cd frappe-bench/apps/<app> && pre-commit run --files <paths>
```

To inspect a local site without changing it (active controller class, hooks, fields, a dry run of a method), use the tools in `.agents/tools/` (see `.agents/tools/README.md`).

## Commits

- Write a commit message only when the user asks. Format it as a title line `<type>: <summary>` (`feat`, `fix`, `chore`, `docs`, `refactor`, `test`), followed by `-` prefixed points in Simplified Technical English (skill `technical-writing`).
- The points describe the actual changes since the last commit, not the conversational back-and-forth, retries, or discarded attempts.
- Commit only after explicit user approval (Hard Rule 2).

## Agent Assets

- `.agents/` is the single source for the skills, tools, hooks, subagent roles and memory of every agent (Claude Code, Codex, Antigravity). See `.agents/README.md` for the layout and which files each agent reads.
- Put every new local skill in `.agents/local-skills/<skill-name>/SKILL.md`. Keep its extra files in the same folder (for example `references/`). A local skill must not have the same name as an upstream skill.
- To add or remove an upstream skill, edit `.agents/skills.sources.json`, then run `.agents/sync.sh sync`. Each container start moves the installed upstream skills to their latest commit (`.agents/sync.sh daily`); to also pin them in `skills-lock.json`, run `.agents/sync.sh update`.
- Never edit `.agents/skills/` or `.claude/skills/`. Both are generated by `.agents/sync.sh` and are not in git. To change an upstream skill, add a local skill that extends it.
- Put every subagent role in `.agents/roles/<name>.md`, then run `.agents/sync.sh local`. Never edit `.claude/agents/`, `.codex/agents/` or `.agents/agents/`; `.agents/render_agents.py` generates them from the roles.
- Put every new hook check in `.agents/hooks/` and register it in `hook.py`, then add it to `.claude/settings.json`, `.codex/hooks.json` and `.agents/hooks.json`.
- Put every new tool (script, helper CLI, inspection query) in `.agents/tools/`. Start each tool with a docstring that states its purpose, inputs, and whether it writes data.
- Do not add local skills to `skills-lock.json`. The skills CLI writes that file; it pins each upstream skill to a commit.
- Put temporary or one-off scripts in a temporary directory outside the repository, never in `.agents/tools/` or in an app folder.

## Memory

Each developer keeps their own memory in `.agents/rules/memory.local.md`. It is not in git, and every agent reads and writes the same file. Claude Code and Antigravity load it automatically; Codex reads it by the first rule below. `.agents/sync.sh` creates it.

- At the start of a task, read `.agents/rules/memory.local.md` if it exists and follow it.
- When the user states a lasting personal preference ("always", "never", "from now on", "I don't want"), add it as one line to `.agents/rules/memory.local.md` under a matching heading, and tell the user the line you added.
- Keep the frontmatter (`trigger: always_on`) at the top of the file: Antigravity ignores a rule file without it. If the file does not exist, run `.agents/sync.sh local` to create it.
- When you learn a fact about the user's work that a later chat needs (current task, decision, app they own), add it under a `Work` heading in the same file.
- When a preference should apply to the whole team, do not write it anywhere. Suggest the exact AGENTS.md change and let the user decide.
- Do not save what git, the code or AGENTS.md already records. Remove a line when the user says it is wrong.

## Developer Skills

Instead of relying on hardcoded rules, always consult the developer skills that match your task. `.agents/sync.sh` installs them from upstream (`.agents/skills.sources.json`, pinned in `skills-lock.json`) and from `.agents/local-skills/`. Codex and Antigravity read them from `.agents/skills/` (`development/.agents/skills/` relative to repository root), and Claude Code reads the same skills from `.claude/skills/`. Each agent lists every skill with the description from its `SKILL.md`, so this file does not repeat them.

If a relevant skill exists, you must read its `SKILL.md` before proceeding with the implementation.

Notes that are not in the skills:
- `frappe-app-dev` is pinned to the last `bench` version upstream (`frappe/skills@959b9fc`); later upstream versions use Pilot. Consult its `references/` directory for targeted guides.
- Client scripts, server hooks, queries, and whitelisted methods: follow "Frappe Patterns" in this file, and the matching guides in `frappe-app-dev/references/` (`frontend-desk.md`, `controllers.md`, `hooks.md`, `database.md`, `api.md`).
- `archify` writes its output to `.archify/`, which is not in git.

## Subagent Workflow (Frappe/ERPNext)

Scale subagent usage dynamically based on task complexity to conserve quota:

### Simple Tasks (0 subagents — work inline)
Single-concern changes: 1-2 file edits, bug fixes, config tweaks, removing dead code, adding a parameter.
- Do all research, coding, and verification yourself in the main conversation.

### Medium Tasks (2-3 subagents — selective roles)
Multi-file features with 2-3 distinct concerns (e.g., server + client, or server + tests).
- Spawn only the roles actually needed from the list below.
- Prefer combining Validate into the coding subagent's scope when the change is small enough.

### Complex Tasks (up to 5 subagents — full distribution)
Large features, cross-app changes, architectural rework, or tasks touching 4+ files across layers.
- Distribute across all applicable roles.

### Available Roles
Use the named subagent when it exists. Coding subagents start only after the user approved the change (Workflow step 2).
- **Search/Research** (`frappe-researcher`): Explore the codebase, read Frappe framework documentation, find existing patterns. (Skills: `frappe-app-dev`, `frappe-doc-first-implementation`)
- **Code (Server-Side)** (`frappe-server-dev`): Implement Python logic, server hooks, and queries. (Skills: `frappe-app-dev`, `code-style`)
- **Code (Client-Side)** (`frappe-client-dev`): Implement JS client scripts, UI components, and forms. (Skills: `frappe-app-dev`, `ui-design`)
- **Validate** (`frappe-reviewer`; `security-auditor` for the security part): Targeted validation against Frappe clean code principles, security rules, and audit checks. (Skills: `frappe-code-review`, `deep-app-audit`)
- **Verify** (no named subagent): Run the tests on a local site and confirm the user-facing outcome without side effects. Report tests you could not run as "not run" (Hard Rule 3). (Skill: `frappe-app-dev/references/testing.md`)
- **Issue Diagnosis / Triage** (no named subagent): When investigating bugs from reports or GitHub issues, extract objective facts and isolate reproduction before proposing a fix. (Skill: `fix-issue`)

### Quota-Saving Rules
- Never spawn a subagent whose entire job can be done in a single tool call from the main conversation.
- If a subagent errors out (e.g., quota exhaustion), absorb its remaining work inline instead of retrying.
- Use the fastest, lowest-cost model of your agent for research-only subagents, and the parent's model for coding subagents.
