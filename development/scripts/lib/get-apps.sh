#!/usr/bin/env bash
# get-apps.sh — fetch and register apps into the bench.
#
# Usage:
#   BENCH_DIR=/path/to/bench bash get-apps.sh [apps.json]
#
# Behaviour per app entry:
#   - name set, no url  -> `bench get-app NAME --branch BRANCH`, then expand
#                          the refspec and fetch all branches/tags so later
#                          site scripts can checkout any configured ref.
#   - url set           -> clone the repo (default branch), uv-install it,
#                          register it in sites/apps.txt, then fetch all refs.
#   - registered folder -> only fix the refspec and fetch all refs.
#   - conflicting dependencies -> skip installation and continue with the next app.
#   - "frappe_app": false   -> clone/fetch only; skip uv-install and apps.txt.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_PREFIX="get-apps"
source "$SCRIPT_DIR/common.sh"

APPS_CONFIG="${1:-$SCRIPT_DIR/../apps/apps.json}"
BENCH_DIR="${BENCH_DIR:-/workspace/development/frappe-bench}"
APPS_DIR="$BENCH_DIR/apps"
APPS_TXT="$BENCH_DIR/sites/apps.txt"
declare -A SKIPPED_APPS=()
STATIC_CONSTRAINTS="$SCRIPT_DIR/../constraints.txt"
CONSTRAINTS_FILE="$(mktemp /tmp/frappe-bench-constraints.XXXXXX)"
trap 'unlink "$CONSTRAINTS_FILE"' EXIT

if [[ ! -f "$APPS_CONFIG" ]]; then
    log_err "Apps JSON not found: $APPS_CONFIG"
    exit 1
fi

APPS_CONFIG="$(realpath "$APPS_CONFIG")"
cd "$BENCH_DIR"

# ── Config reader ─────────────────────────────────────────────────────────────

# app_rows — prints "name\x1fbranch\x1furl\x1ffrappe_app" for every entry (empty fields kept).
app_rows() {
    python3 - "$APPS_CONFIG" << 'PY'
import json
import sys

data = json.load(open(sys.argv[1]))
apps = data.get("apps", data if isinstance(data, list) else [])

for app in apps:
    name = app.get("name") or ""
    branch = app.get("branch") or ""
    url = app.get("url") or app.get("repo_url") or ""
    frappe_app = "0" if app.get("frappe_app") is False else "1"
    print("\x1f".join([name, branch, url, frappe_app]))
PY
}

# ── Git helpers ───────────────────────────────────────────────────────────────

# app_folder_name APP_NAME REPO_URL — echoes the folder name for an app entry.
app_folder_name() {
    local app_name="$1"
    local repo_url="$2"

    if [[ -n "$repo_url" ]]; then
        basename "$repo_url" .git
    else
        printf '%s\n' "$app_name"
    fi
}

# remote_name_for APP_DIR — echoes the remote bench uses (upstream or origin).
remote_name_for() {
    local app_dir="$1"
    if git -C "$app_dir" remote get-url upstream &>/dev/null; then
        printf 'upstream\n'
    else
        printf 'origin\n'
    fi
}

# expand_remote_refs APP_DIR FOLDER_NAME — fetch all branches/tags of the app.
expand_remote_refs() {
    local app_dir="$1"
    local folder_name="$2"
    local remote_name remote_refspec

    remote_name="$(remote_name_for "$app_dir")"
    remote_refspec="$(git -C "$app_dir" config --get "remote.${remote_name}.fetch" || true)"

    if [[ "$folder_name" == "frappe" || "$folder_name" == "erpnext" ]]; then
        local current_branch
        current_branch="$(git -C "$app_dir" rev-parse --abbrev-ref HEAD 2>/dev/null || echo "version-16")"
        [[ "$current_branch" == "HEAD" ]] && current_branch="version-16"

        if [[ "$remote_refspec" == "+refs/heads/*:refs/remotes/${remote_name}/*" ]]; then
            log_info "Restricting refspec for $folder_name to $current_branch to prevent huge downloads"
            git -C "$app_dir" config "remote.${remote_name}.fetch" "+refs/heads/${current_branch}:refs/remotes/${remote_name}/${current_branch}"
        fi
    else
        if [[ "$remote_refspec" != "+refs/heads/*:refs/remotes/${remote_name}/*" ]]; then
            log_info "Fixing refspec: '$remote_refspec' -> '+refs/heads/*:refs/remotes/${remote_name}/*'"
            git -C "$app_dir" config "remote.${remote_name}.fetch" "+refs/heads/*:refs/remotes/${remote_name}/*"
        else
            log_ok "Refspec already correct."
        fi
    fi

    git_with_retry -C "$app_dir" fetch "$remote_name" --tags --depth=1 >&2
    log_ok "All branches and tags fetched for $folder_name"
}

# Keep direct URL requirements and protect packages already in the shared environment.
generate_constraints() {
    python3 - "$STATIC_CONSTRAINTS" "$APPS_DIR" "$CONSTRAINTS_FILE" << 'PY'
import sys, os, glob, re

static_file, apps_dir, out_file = sys.argv[1], sys.argv[2], sys.argv[3]
constraints = set()

# 1. Read static baseline if available
if os.path.isfile(static_file):
    with open(static_file, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                constraints.add(line)

# 2. Dynamically extract direct URL requirements from all bench apps
url_pattern = re.compile(r"""^\s*["']?([a-zA-Z0-9_.\-]+(?:\s*\[[^\]]+\])?\s*@\s*[^"'#\r\n]+)""")

for toml_path in glob.glob(os.path.join(apps_dir, "*/pyproject.toml")):
    try:
        with open(toml_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if "@" in line and not line.strip().startswith("#"):
                    m = url_pattern.search(line.strip().rstrip(","))
                    if m:
                        constraints.add(m.group(1).strip().strip("\"'").rstrip(","))
    except Exception:
        pass

for req_path in glob.glob(os.path.join(apps_dir, "*/requirements.txt")):
    try:
        with open(req_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if "@" in line and not line.strip().startswith("#"):
                    m = url_pattern.search(line.strip())
                    if m:
                        constraints.add(m.group(1).strip().strip("\"'").rstrip(","))
    except Exception:
        pass

# 3. Write consolidated constraints file
os.makedirs(os.path.dirname(os.path.abspath(out_file)), exist_ok=True)
with open(out_file, "w", encoding="utf-8") as f:
    for c in sorted(constraints):
        f.write(c + "\n")
PY
    uv pip list --python "$BENCH_DIR/env/bin/python" --format freeze >> "$CONSTRAINTS_FILE"
}

# register_app_in_bench FOLDER_NAME — install the app and add it to apps.txt.
register_app_in_bench() {
    local folder_name="$1"
    local app_path="$BENCH_DIR/apps/$folder_name"
    local registered=false

    # Bench can rebuild apps.txt from cloned folders after a failed install.
    if grep -Fxq "$folder_name" "$APPS_TXT" 2>/dev/null; then
        registered=true
        if uv pip show --quiet --python "$BENCH_DIR/env/bin/python" "$folder_name"; then
            log_info "'$folder_name' already registered. Skipping Python installation."
            return
        fi
    fi

    generate_constraints

    local install_args=(
        --python "$BENCH_DIR/env/bin/python"
        --constraint "$CONSTRAINTS_FILE"
        --editable "$app_path"
    )
    if [[ -f "$app_path/requirements.txt" ]]; then
        install_args+=(--requirement "$app_path/requirements.txt")
    fi

    log_info "Checking dependencies for $folder_name..."
    local check_output
    if ! check_output="$(uv pip install --dry-run "${install_args[@]}" 2>&1)"; then
        printf '%s\n' "$check_output" >&2
        if [[ "$check_output" == *"No solution found when resolving dependencies"* ]]; then
            log_info "Skipping $folder_name due to a dependency conflict."
            SKIPPED_APPS["$folder_name"]=1
            return
        fi
        log_err "Dependency check failed for $folder_name. Stopping before installation."
        exit 1
    fi

    uv pip install "${install_args[@]}"

    if [[ "$registered" == true ]]; then
        return
    fi

    if [[ -s "$APPS_TXT" ]] && [[ "$(tail -c1 "$APPS_TXT" | wc -l)" -eq 0 ]]; then
        echo "" >> "$APPS_TXT"
    fi
    echo "$folder_name" >> "$APPS_TXT"
    log_ok "Added '$folder_name' to apps.txt"
}

# ── Install paths ─────────────────────────────────────────────────────────────

install_by_name() {
    local app_name="$1"
    local branch="$2"
    local app_dir="$APPS_DIR/$app_name"

    local args=(get-app "$app_name")
    [[ -n "$branch" ]] && args+=(--branch "$branch")

    generate_constraints
    log_info "Running: bench ${args[*]}"
    UV_CONSTRAINT="$CONSTRAINTS_FILE" PIP_CONSTRAINT="$CONSTRAINTS_FILE" bench "${args[@]}"

    log_info "Expanding refspec to fetch all branches and tags..."
    expand_remote_refs "$app_dir" "$app_name"
    log_ok "$app_name installed with all branches/tags fetched"
}

get_app() {
    local app_name="${1:-}"
    local branch="${2:-}"
    local repo_url="${3:-}"
    local frappe_app="${4:-1}"
    local folder_name app_dir

    folder_name="$(app_folder_name "$app_name" "$repo_url")"
    if [[ -z "$folder_name" ]]; then
        log_info "Skipping app entry with empty name and empty url."
        return
    fi

    app_dir="$APPS_DIR/$folder_name"

    echo -e "\n${YELLOW}========================================${NC}"
    echo -e "${YELLOW}GETTING APP: $folder_name${NC}"
    echo -e "${YELLOW}========================================${NC}"

    if [[ -d "$app_dir" ]]; then
        log_info "App '$folder_name' already exists."
    elif [[ -n "$repo_url" ]]; then
        log_info "Cloning $folder_name from: $repo_url (default branch)"
        git_with_retry clone "$repo_url" "$app_dir" >&2
    else
        install_by_name "$app_name" "$branch"
        return
    fi

    [[ "$frappe_app" == "1" ]] && register_app_in_bench "$folder_name"
    if [[ -z "${SKIPPED_APPS[$folder_name]:-}" ]]; then
        expand_remote_refs "$app_dir" "$folder_name"
    fi
}

# ── Main ──────────────────────────────────────────────────────────────────────

while IFS=$'\x1f' read -r app branch url frappe_app; do
    get_app "$app" "$branch" "$url" "$frappe_app"
done < <(app_rows)

if (( ${#SKIPPED_APPS[@]} )); then
    log_info "Skipped due to dependency conflicts: ${!SKIPPED_APPS[*]}"
    if [[ -n "${SKIPPED_APPS_FILE:-}" ]]; then
        printf '%s\n' "${!SKIPPED_APPS[@]}" > "$SKIPPED_APPS_FILE"
    fi
else
    log_ok "All selected apps fetched and registered successfully!"
fi
