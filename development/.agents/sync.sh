#!/usr/bin/env bash
# sync.sh — install agent skills and render subagent roles for Claude Code, Codex and Antigravity.
#
# Files:
#   .agents/skills.sources.json  wanted upstream skills per source and target agents (edit by hand)
#   skills-lock.json             installed upstream skills, pinned to a commit (written by the skills CLI)
#   .agents/local-skills/        skills owned by this repository (edit by hand)
#   .agents/skills/              generated: read by Codex and Antigravity (do not edit)
#   .agents/.skills-updated      generated: date and lock hash of the last daily update
#   .agents/rules/memory.local.md  personal memory of every agent; created if missing (edited by agents)
#   .claude/skills/              generated: read by Claude Code (do not edit)
#   .agents/roles/               subagent roles (edit by hand); rendered by .agents/render_agents.py into
#                                .claude/agents/, .codex/agents/ and .agents/agents/ (do not edit)
#
# Commands (each one ends with "local"):
#   restore  install the locked upstream skills (devcontainer setup)
#   sync     make the lock match skills.sources.json (add and remove skills)
#   update   move every upstream skill to the latest commit of its source and pin it in skills-lock.json
#   daily    once a day: restore, then update in this container only; skills-lock.json is kept (container start)
#   local    copy the local skills, create the memory file and render the roles only (offline; runs at every agent session start)

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_PREFIX="skills"
source "$ROOT/scripts/lib/common.sh"

SOURCES_FILE="$ROOT/.agents/skills.sources.json"
LOCK_FILE="$ROOT/skills-lock.json"
LOCAL_DIR="$ROOT/.agents/local-skills"
TARGET_DIRS=("$ROOT/.agents/skills" "$ROOT/.claude/skills")
STAMP_FILE="$ROOT/.agents/.skills-updated"
MEMORY_FILE="$ROOT/.agents/rules/memory.local.md"

export DO_NOT_TRACK=1 DISABLE_TELEMETRY=1
cd "$ROOT"

# ── Readers ───────────────────────────────────────────────────────────────────

# Print "-a <agent>" pairs for the skills CLI.
agent_args() {
    python3 -c 'import json,sys; [print(f"-a\n{a}") for a in json.load(open(sys.argv[1]))["agents"]]' "$SOURCES_FILE"
}

# Print one "<source> <skill>" line per wanted upstream skill.
wanted_skills() {
    python3 -c 'import json,sys; [print(s, k) for s, ks in json.load(open(sys.argv[1]))["sources"].items() for k in ks]' "$SOURCES_FILE"
}

# Print the name of every skill in the lock.
locked_skills() {
    [[ -f "$LOCK_FILE" ]] || return 0
    python3 -c 'import json,sys; print(*json.load(open(sys.argv[1]))["skills"], sep="\n")' "$LOCK_FILE"
}

local_skills() {
    find "$LOCAL_DIR" -mindepth 2 -maxdepth 2 -name SKILL.md -printf '%h\n' | xargs -rn1 basename
}

# ── Steps ─────────────────────────────────────────────────────────────────────

SKILLS_CLI_VERSION="1.10.1"

# The skills CLI needs Node 22 or later. The Frappe bench image can ship an older Node,
# so the CLI then runs on a temporary Node 22 from npm and the bench Node stays unchanged.
skills_cli() {
    if (( $(node -p 'process.versions.node.split(".")[0]') >= 22 )); then
        npx -y "skills@$SKILLS_CLI_VERSION" "$@"
    else
        npx -y -p node@22 -p "skills@$SKILLS_CLI_VERSION" -- skills "$@"
    fi
}

add_wanted() {
    local source skill
    while read -r source; do
        local args=()
        while read -r skill; do args+=(--skill "$skill"); done < <(wanted_skills | awk -v s="$source" '$1 == s {print $2}')
        log_info "Adding from $source: $(printf '%s ' "${args[@]}" | sed 's/--skill //g')"
        mapfile -t agents < <(agent_args)
        skills_cli add "$source" "${args[@]}" "${agents[@]}" --copy -y -q
    done < <(wanted_skills | awk '{print $1}' | sort -u)
}

remove_unwanted() {
    local wanted skill
    wanted="$(wanted_skills | awk '{print $2}')"
    for skill in $(locked_skills); do
        grep -qx "$skill" <<<"$wanted" && continue
        log_info "Removing $skill (not in skills.sources.json)"
        skills_cli remove "$skill" -y
    done
}

# Copy each local skill into every target folder and delete generated folders that no source owns.
copy_local() {
    local owned skill target dir
    for skill in $(local_skills); do
        if locked_skills | grep -qx "$skill"; then
            log_err "Local skill '$skill' has the same name as an upstream skill. Rename one of them."
            exit 1
        fi
    done
    owned="$(locked_skills; local_skills)"
    for target in "${TARGET_DIRS[@]}"; do
        mkdir -p "$target"
        for dir in "$target"/*/; do
            [[ -d "$dir" ]] || continue
            grep -qx "$(basename "$dir")" <<<"$owned" || rm -rf "$dir"
        done
        for skill in $(local_skills); do
            rm -rf "${target:?}/$skill"
            cp -r "$LOCAL_DIR/$skill" "$target/$skill"
        done
    done
}

restore_locked() {
    mapfile -t agents < <(agent_args)
    skills_cli install --frozen-lockfile "${agents[@]}" -y
}

# Once a day, and after skills-lock.json changes: install the locked skills, then move them to the latest
# upstream commit in this container only. skills-lock.json is put back, so the git tree stays clean and the
# team pin changes only through the CI update merge request. When offline, the installed skills stay.
update_daily() {
    local state saved
    state="$(date +%F) $(sha256sum "$LOCK_FILE" | cut -d' ' -f1)"
    if [[ "$(cat "$STAMP_FILE" 2>/dev/null)" == "$state" ]]; then
        log_info "Skills already updated today"
        return
    fi
    saved="$(mktemp)"
    cp "$LOCK_FILE" "$saved"
    if restore_locked && skills_cli update -p -y; then
        echo "$state" > "$STAMP_FILE"
    else
        log_err "Skills update failed (offline?). Keeping the installed skills."
    fi
    cp "$saved" "$LOCK_FILE"
    rm -f "$saved"
}

# Create the personal memory file as an always-on Antigravity rule; Claude Code imports it in CLAUDE.md.
ensure_memory() {
    [[ -f "$MEMORY_FILE" ]] && return
    mkdir -p "$(dirname "$MEMORY_FILE")"
    printf -- '---\ntrigger: always_on\n---\n\n# Personal Memory\n\nPersonal preferences and work facts. Follow the Memory rules in AGENTS.md.\n' > "$MEMORY_FILE"
}

# ── Commands ──────────────────────────────────────────────────────────────────

case "${1:-}" in
    restore)
        restore_locked
        ;;
    sync)
        add_wanted
        remove_unwanted
        ;;
    update)
        skills_cli update -p -y
        ;;
    daily)
        update_daily
        ;;
    local)
        ;;
    *)
        echo "Usage: $0 {restore|sync|update|daily|local}" >&2
        exit 2
        ;;
esac
copy_local
ensure_memory
python3 "$ROOT/.agents/render_agents.py"
log_ok "Skills ready: $(ls "${TARGET_DIRS[0]}" | wc -l) in .agents/skills and .claude/skills; roles rendered"
