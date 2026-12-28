# Ultio Project

Ultio manages **Frappe v16 and ERPNext v16** development in a VS Code Dev Container. Use the Python terminal interface to create sites, select apps, switch Git branches and tags, and start Bench.

This branch uses Python 3.14, Node.js 24 and MariaDB 11.8. Keep a separate bench directory for each Frappe major version.

Looking to deploy on a server? See the [separate deployment guide](deployment/README.md).

[First launch](#first-launch) · [Choose a workflow](#choose-a-workflow) · [Terminal controls](#terminal-controls) · [Automation](#automation) · [Installation order](#installation-order) · [Test the manager](#test-the-manager)

## 🚀 Development quick start

### 1. Open the Environment

Install Docker, VS Code and the [Dev Containers extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-containers). You can also use GitHub Codespaces.

If you already have this checkout, open its root folder in VS Code. For a new clone, replace `<repo-url>` and `<branch>` with the repository URL and the branch that contains Ultio for v16.

```sh
git clone --branch <branch> <repo-url> ultio-project-v16
cd ultio-project-v16
code .
```

In VS Code, open the command palette and select **Dev Containers: Reopen in Container**. If you used the previous installer, select **Dev Containers: Rebuild Container** to install the Python startup commands.

When you open the project, VS Code can run **Setup Host Environment** to configure Docker Buildx. On Linux and macOS, this task uses `python3` to add `export BUILDX_BAKE_ENTITLEMENTS_FS=0` to your shell profiles. On Windows, it uses PowerShell to set the user environment variable.

The container mounts your host’s `~/.ssh` directory at `/home/frappe/.ssh` for access to private repositories.

### 2. Set up the tutorial site

Open the integrated terminal inside the container.

```sh
cd /workspace/development
ultio
```

#### First launch

Ultio opens the **Dashboard**. This example shows a new bench with all three services reachable. The diagrams omit tool paths and some spacing.

```text
+-------------------------------------------------------------------------+
| ULTIO    /    Frappe 16                                                 |
+-----------------+-------------------------------------------------------+
| > Dashboard     | Development bench                                     |
|   Setup         | New   /workspace/development/frappe-bench             |
|   Applications  | Frappe target 16 / Python 3.14.11 / 0 registered apps |
|   Switch refs   | Sites   None yet                                      |
|   Settings      |                                                       |
|   Logs          | Services                                              |
|                 | mariadb        reachable                              |
|                 | redis-cache    reachable                              |
|                 | redis-queue    reachable                              |
|                 |                                                       |
|                 | [Set up]  [Start bench]  [Switch refs]  [Refresh]     |
+-----------------+-------------------------------------------------------+
| Ctrl+Q Quit    F2 Review    F3 Logs    F4 Theme    F5 Display           |
+-------------------------------------------------------------------------+
```

Press **Enter** to activate **Set up**. Use **Tab** to move between controls. In a list, use the **arrow keys** to move and **Space** to toggle a row. You can also click the controls.

- If a service shows `unreachable`, check its container and select **Refresh**.
- If the dashboard shows `Existing`, select **Start bench** to review and start it. This button is disabled for a new bench.
- To add apps to an existing bench, see [Choose a workflow](#choose-a-workflow).

#### Select the tutorial apps

1. In **Setup**, choose **Install apps and set up sites**. Leave only **tutorial** checked under **Site profiles**.
2. Select **Choose apps**. Ultio starts with the entire catalog selected.
3. Empty the search field and select **Clear**. With a search filter, **Clear** affects only visible rows.
4. Check `frappe`, `erpnext`, `hrms`, `airplane_mode` and `commit`. Select **Done** to return to **Setup**.

Keep both checkboxes selected to load demo data and start Bench. Check the app count against this example. The total changes if you edit the catalog.

```text
+-------------------------------------------------------------------------+
| ULTIO    /    Frappe 16                                                 |
+-----------------+-------------------------------------------------------+
|   Dashboard     | What do you want to do?                               |
| > Setup         | [ Install apps and set up sites               v ]     |
|   Applications  |                                                       |
|   Switch refs   | Site profiles                                         |
|   Settings      | [x] tutorial   /   tutorial.localhost                 |
|   Logs          |                                                       |
|                 | [x] Run setup wizard with demo data                   |
|                 | [x] Start Bench after setup                           |
|                 | 5 of 13 apps selected                                 |
|                 |                                                       |
|                 | [ Choose apps ]    [ Review ]                         |
+-------------------------------------------------------------------------+
```

Select **Review** or press **F2**. Check the bench path, `tutorial.localhost` and the app versions. Select **Back** to edit the plan or **Run** to apply it.

Ultio opens **Logs** automatically. Keep Bench running while you use the site. Select **Stop** when you finish.

> **Moving from v15?** Ultio reuses an existing bench and skips initialization. Use a separate checkout for v16 to avoid reusing a v15 bench. The v16 database uses the separate `mariadb-v16-data` volume.

### 3. Access Your Site

When `bench start` is running:

- **Browser URL**: `http://<site-name>:8000` (e.g. `http://tutorial.localhost:8000`)
- **Username**: `Administrator`
- **Password**: `admin` (or the password configured during setup)

---

## ⚡ Daily Commands (Cheat Sheet)

Run these inside `/workspace/development/frappe-bench`:

```bash
# Start bench services (web server, worker queues, scheduler, socketio)
bench start

# Stop bench
Ctrl + C

# Open Frappe interactive Python console for a specific site
bench --site <site-name> console

# Run database migrations for a site
bench --site <site-name> migrate

# Clear site cache
bench --site <site-name> clear-cache

# Build/compile frontend assets
bench build

# View installed apps on a site
bench --site <site-name> list-apps
```

---

## 🧪 Testing Apps on Local Sites

> ⚠️ Tests can write to the selected site. Do not use a site with data that you need.

### From VS Code
Open a `test_*.py` file of an app, then use one of these:

| Goal | Steps |
|---|---|
| Run the open test file | `Ctrl + Shift + P` → **Tasks: Run Test Task** → **Frappe: test current file** |
| Run all tests of an app | `Ctrl + Shift + P` → **Tasks: Run Test Task** → **Frappe: test app** |
| Debug the open test file | Set a breakpoint → `Ctrl + Shift + D` → **Frappe: debug current test file** → `F5` |
| Debug a module or an app | `Ctrl + Shift + D` → **Frappe: debug test module** or **Frappe: debug app tests** → `F5` |

The terminal lists the sites of your bench. Enter the number or the name of a site.

### From the Terminal
Run these inside `/workspace/development`:

```bash
# Select the site from a list
frappe-bench/env/bin/python scripts/run_tests.py --app airplane_mode

# Run one test of one module on one site
frappe-bench/env/bin/python scripts/run_tests.py --site tutorial.localhost \
  --module <app>.<module>.doctype.<doctype>.test_<doctype> --test <test_name>
```

- New benches allow tests on all sites. For an older bench, `run_tests.py` turns on `allow_tests` for the selected site.
- Frappe 16 removed the `--skip-test-records` option, so the script does not pass it, and the run creates test records. On a Frappe 15 bench, the script adds it.
- The **Testing** panel (beaker icon) is off, because Frappe tests need `bench run-tests` to connect to a site.

---

## Ultio terminal interface

Run `ultio` from `/workspace/development` in an interactive terminal. The manager supports Python 3.11 and later. Use the Python version in the branch’s container for Frappe.

### Choose a workflow

Start from the [Dashboard](#first-launch). Every path opens **Review changes** before Ultio runs a command.

```mermaid
flowchart TD
    home["Dashboard"] -->|Set up| setup["Setup"]
    home -->|Start bench| review["Review changes"]
    home -->|Switch refs| refs["Choose a site JSON file and check app targets"]
    setup -->|Install apps and set up sites| profile["Select site profiles"]
    profile --> apps["Choose apps"]
    setup -->|Fetch and register apps only| apps
    apps -->|Done| ready["Setup with your selection"]
    refs -->|Review| review
    ready -->|Review| review
    review -->|Run| logs["Logs"]
    logs -->|After completion or Stop| done["Return to Dashboard"]
```

**Adding one app?** In **Setup**, select **Fetch and register apps only**, then **Choose apps**. With an empty search field, select **Clear**. Check the app, select **Done**, then **Review**.

- **Fetch** lists repositories missing from the bench.
- **Check and reuse** lists existing repositories.

Select **Run** to register the app in the bench. This leaves site databases unchanged. See [Installation order](#installation-order) for the command to enable the app on a site.

| Screen | What you can do |
|---|---|
| Dashboard | Check registered apps, sites, tool paths and database and Redis connections. Select **Refresh** to repeat the checks or **Start bench** to run an existing bench. |
| Settings | Set the bench directory, database and administrator password. Enable the PostgreSQL service in Compose before selecting it. |
| Setup | Install a site profile, create sites without apps, create one clean site or fetch apps only. Ultio hides profiles that specify another Frappe or ERPNext major version. |
| Applications | Search by app name or branch. **Select all** and **Clear** affect visible rows only. |
| Switch refs | Choose one site JSON file and review its branches and tags for existing repositories. |
| Review | Check the plan before running it. Use **Back** to change your selection. |
| Logs | See the current step, elapsed time, progress and the last 5,000 lines of output. |

**App selection and site profiles serve different purposes.** The [app catalog](development/scripts/apps/apps.json) lists repositories Ultio can fetch into the bench. The [site profile](development/scripts/sites/tutorial.json) lists apps and Git refs for a site. Each required app must already exist in the bench or be selected for retrieval.

**Stop** interrupts active processes and keeps completed changes. **Review again** lets you check the plan after an error or interruption. Inspect any partially created site first. Ultio skips site directories that already exist.

### Switch app branches and tags without installing anything

1. Open `ultio` in the development container and choose **Switch refs** on the dashboard or sidebar.
2. Select one file from [development/scripts/sites](development/scripts/sites). Ultio reads each app’s `name` and `branch` from that file. The `branch` field accepts a branch name or a tag. Your Setup selections stay separate.
3. Check the targets. Clear **Fetch branches and tags first** to use local refs only. Choose **Review** or press **F2**, then select **Run**.

```text
Switch app branches and tags
Existing repositories only. No installation, build or migration.
[ tutorial.json   ·   tutorial.localhost                  v ]

  frappe   →   v16.64.0
  erpnext   →   v16.62.0
  hrms   →   v16.60.2
  airplane_mode   →   main
  commit   →   main

[x] Fetch branches and tags first
[ ] Continue if a repository fails
[ Review ]
```

**Changing an app affects every site on the same Bench.** Ultio checks for tracked edits before each checkout. A missing repository or a failed checkout stops the run unless you select **Continue if a repository fails**. Earlier checkouts stay in place. Ultio leaves site databases, dependencies and built assets unchanged.

### Terminal controls

| Keys | Action |
|---|---|
| Tab / Shift+Tab | Move to the next or previous control |
| Arrow keys / Space / Enter | Navigate, toggle a selection or activate a control |
| F2 | Review the current plan |
| F3 | Open logs |
| F4 | Cycle through Dark, Light, Cyberpunk 2077, and Edgerunners |
| F5 | Set **Compact layout** and **Follow live output** |
| Ctrl+Q | Quit while idle |

### Automation

From `/workspace/development`, use a command for CI or a terminal without interactive input. Preview the tutorial with the five required apps.

```sh
ultio install --site tutorial --dry-run \
  --app frappe --app erpnext --app hrms --app airplane_mode --app commit
```

Remove `--dry-run` to apply the plan. Add `--start` to start Bench after site setup. The preview checks your selection without running Git or Bench.

| Task | Command |
|---|---|
| Create the site named in the profile without installing its apps | `ultio sites-only --site tutorial` |
| Create one clean site | `ultio clean --site clean.localhost` |
| Fetch and register selected apps | `ultio get-apps --app erpnext --app hrms` |
| Switch existing apps using local Git refs | `ultio switch-refs tutorial --no-fetch` |
| Run an existing bench | `ultio start` |
| List all flags | `ultio --help` |

- For `install` and `sites-only`, repeat `--site` to select several profiles. Omit it to use all compatible profiles. Each profile can be a name, JSON filename or path.
- For `install` and `get-apps`, repeat `--app` to select app folders. Omit it to check the entire catalog. Use `--apps-file` to select another catalog.
- For `switch-refs`, supply one profile. Use `--continue-on-error` to try the remaining repositories after a failure. Any failed checkout returns a nonzero exit code.

### Configuration and failures

| Setting | Default | Override |
|---|---|---|
| Bench directory | `frappe-bench` | `--bench` or `BENCH_DIR` |
| Database | `mariadb` | `--db` or `DB_TYPE` |
| Site administrator password | `admin` | Settings or `ADMIN_PASSWORD` |
| Setup wizard with demo data | Enabled for full setup | `--no-wizard` or `WAIT_FOR_INITIAL_SETUP=0` |

For a new bench, use `--repo`, `--branch`, `--python` and `--verbose` to customize initialization. The Python value can be an installed pyenv version or a path to an executable. Use `--node` with a numeric Node.js version installed by nvm.

If a site app fails to install, automation stops by default. Use `--on-install-error skip` to continue. Use `--on-install-error rollback` to try to uninstall that app **without a backup** and stop.

### Installation order

Ultio initializes a missing bench and configures Redis, developer mode and tests. It overlaps up to three independent Git transfers while processing shared dependency changes in order. It uses `bench get-app` for named apps and clones URL entries on their default branches. A URL entry with `frappe_app: false` only needs Git. The installer checks editable dependencies with uv, skips conflicts and stops site setup if a core app was skipped.

Full setup checks out profile refs, creates the database, installs Frappe, ERPNext and HRMS, and runs the optional setup wizard.

Before the wizard runs, Ultio checks the default queue and its registry of started jobs for references to missing sites. If it finds any, Ultio lists those sites and runs ERPNext’s demo function directly on the new site after the wizard finishes. It leaves the orphaned jobs untouched. Otherwise, the default worker processes the demo job. In both cases, setup stops if the demo company or its submitted demo transactions are missing.

Ultio then installs the remaining apps in profile order, migrates the site and builds any pending assets. On app installation failure, the interactive workflow offers skip or rollback.

### Add an app to an existing bench

Select **Fetch and register apps only** in Setup, or specify the app in the terminal.

```sh
ultio get-apps --app hrms
```

Ultio checks the app folder, `sites/apps.txt` and installed Python packages. It reuses matching apps without fetching Git refs, installing dependencies or rebuilding assets. It also reuses existing clone-only repositories. If the Python package is missing, Ultio repairs the installation.

Bench builds new apps from `bench get-app` itself. Ultio tracks pending builds for apps it registers with uv and for checkouts that change the Git commit. It stores this state in `.ultio/pending-assets/` inside the bench.

When setting up a new site, Ultio installs each profile app on that site. Only pending apps with a `package.json` get Node dependencies. After a successful build, other sites on the same commit reuse the assets.

`get-apps` leaves existing site databases unchanged. To enable a registered app on an existing local site, run `bench --site <site-name> install-app <app-name>` from the bench directory.

### Test the manager

The image build uses its Python and `uv` to install Ultio, Textual, Rich and Pydantic from `development/uv.lock` in `/home/frappe/.local/share/ultio/venv`. Run `ultio` directly. It needs no activation or package downloads to open, and the only Python environment in the workspace is `frappe-bench/env` once Bench is initialized.

Changes to `development/ultio/` take effect on the next launch. Rebuild the container after changing dependencies or the entry point in `development/pyproject.toml` or updating `development/uv.lock`.

From `/workspace/development`, run the tests in a separate temporary environment to keep test packages outside the workspace.

```sh
UV_PROJECT_ENVIRONMENT=/tmp/ultio-ci uv run --locked --group dev pytest tests
```

The suite uses temporary directories, command doubles and Textual's headless pilot. It does not require a local Frappe site.

---

## 🦊 GitLab CLI (`glab`) & Merge Requests

The container includes the official **GitLab CLI (`glab`)** pre-installed and ready to interact with `git.fabrica-dev.com`.

### 1. Log in to `glab`

#### Step 1: Create a Personal Access Token (PAT)
1. Open your browser and go to:  
   **`https://git.fabrica-dev.com/-/user_settings/personal_access_tokens`**  
   *(Or click your avatar in GitLab &rarr; **Preferences** &rarr; **Access Tokens**)*
2. Set a name (e.g., `glab-cli`).
3. Check the following scopes:
   - [x] **`api`**
   - [x] **`read_repository`**
   - [x] **`write_repository`**
4. Click **Create personal access token** and copy the token.

---

#### Step 2: Log in using the Token flag
Pass the token directly via the `--token` flag to skip the OAuth Application prompt:

```bash
glab auth login --hostname git.fabrica-dev.com --token <YOUR_COPIED_TOKEN>
```

Alternatively, you can pass it via `stdin`:

```bash
glab auth login --hostname git.fabrica-dev.com --stdin
```
*(Paste your token and press **Enter**)*

---

#### Step 3: Verify Authentication
Check the authentication status:

```bash
glab auth status --hostname git.fabrica-dev.com
```

> **Tip for Docker / Bench environments:**  
> You can also authenticate without writing configuration files by setting environment variables in your `~/.bashrc`:
> ```bash
> export GITLAB_HOST="git.fabrica-dev.com"
> export GITLAB_TOKEN="<YOUR_COPIED_TOKEN>"
> ```

---

### 2. Creating Merge Requests with `glab`

To create two Merge Requests (one targeting `develop` and one targeting `main`) using `glab`, follow these steps:

#### Step 1: Make sure you are in the app folder and push your branches
First, navigate to your app directory:
```bash
cd /workspace/development/frappe-bench/apps/<app-name>
```

Make sure both branches are pushed to GitLab:
```bash
git push -u origin <your-develop-branch>
git push -u origin <your-main-branch>
```

---

#### Step 2: Create the Merge Requests with `glab`
You can specify `--source-branch` and `--target-branch` directly without even having to switch branches:

##### 1. MR targeting `develop`:
```bash
glab mr create \
  --source-branch <your-develop-branch> \
  --target-branch develop \
  --title "Your MR title for develop" \
  --description "Description of changes"
```

##### 2. MR targeting `main`:
```bash
glab mr create \
  --source-branch <your-main-branch> \
  --target-branch main \
  --title "Your MR title for main" \
  --description "Description of changes"
```

---

#### Quick Shortcut (Using `--fill`)
If you want `glab` to automatically take the title and description from your commit messages:

```bash
# 1. Switch to the develop branch and create MR to develop
git checkout <your-develop-branch>
glab mr create --target-branch develop --fill --yes

# 2. Switch to the main branch and create MR to main
git checkout <your-main-branch>
glab mr create --target-branch main --fill --yes
```

---

#### Useful Flags:
- `--remove-source-branch`: Automatically deletes the branch once merged.
- `--squash-before-merge`: Squashes commits upon merge.
- `--assignee @username`: Assigns the MR to someone.
- `--draft`: Marks the MR as a draft / WIP.

*(Note: If you literally meant merging the two feature branches into one another, you can simply set `--source-branch <branch-1> --target-branch <branch-2>` using the same command).*

---

## 🚦 CI/CD Pipeline & Merge Request Protection

The repository includes a comprehensive **GitLab CI/CD Pipeline (`.gitlab-ci.yml`)** (and mirrored **GitHub Actions (`.github/workflows/docker-test.yml`)**) to automatically validate scripts, build containers, and test container services before Merge Requests (MRs) can be merged.

### 🛡️ Pre-Merge Protection
GitLab is configured to require all pipeline jobs to pass before a Merge Request can be accepted:
- **Detached MR Pipelines (`merge_request_event`)**: Automatically triggers whenever an MR is created or updated.
- **One pipeline per change**: pushes to `feat/` and `fix/` branches run no branch pipeline; they run only in their MR. Open a draft MR to run CI early. The long-lived branches in `workflow:rules` and tags still run on push.
- **Merge Block**: If any script validation, build step, or container smoke test fails, the Merge button is blocked until fixes are committed.

### 📋 Pipeline Stages & Jobs

| Stage | Job | Description |
|---|---|---|
| `build` | `build` | Validates `.devcontainer/devcontainer.json`, validates `.devcontainer/docker-compose.yml` (`docker compose config`), and builds the DevContainer Docker image with plain progress. |
| `test` | `test-containers` | Validates JSON, starts the stack, checks services and tools, runs the Python lifecycle commands and tests Ultio in the Frappe container. |
| `test` | `skills-update` | Scheduled only (`SKILLS_UPDATE=1`). Moves the upstream agent skills to their latest commit and, when `skills-lock.json` changes, opens an MR with the skill diff for review. |

### 🧪 Running Validations Locally

You can run the same steps locally:

```bash
# 1. Validate JSON configurations:
python3 -m json.tool .devcontainer/devcontainer.json > /dev/null
python3 -m json.tool development/scripts/apps/apps.json > /dev/null
for f in development/scripts/sites/*.json; do [ -f "$f" ] && python3 -m json.tool "$f" > /dev/null; done

# 2. Build and start containers:
cd .devcontainer
docker compose up -d --build
```

---

## 🏗️ Architecture & Directory Structure

```text
ultio-project/
├── .devcontainer/
│   ├── Dockerfile                  # Frappe Bench image with Ultio, uv, glab and pre-commit
│   ├── devcontainer.json           # Dev container definition, lifecycle scripts & AI/dev extensions
│   ├── docker-compose.yml          # MariaDB, Redis (cache & queue), and Frappe bench custom build
│   └── scripts/
│       ├── lifecycle.py            # Container creation and startup
│       ├── setup-host.py           # Docker Buildx setup for Linux and macOS
│       └── setup-host.ps1          # Docker Buildx setup for Windows
├── development/
│   ├── pyproject.toml              # ultio entry point and Python dependencies
│   ├── uv.lock                     # Locked packages
│   ├── ultio/                      # Textual UI, automation and Bench operations
│   ├── tests/                      # Manager and lifecycle tests
│   ├── AGENTS.md                   # Engineering standards, workflow & pair-programming rules (all agents)
│   ├── CLAUDE.md                   # Claude Code entry: imports AGENTS.md and the shared memory
│   ├── skills-lock.json            # Upstream agent skills pinned to a commit (written by the skills CLI)
│   ├── .agents/                    # Single source for agent skills, roles, hooks, tools & memory (see .agents/README.md)
│   ├── .claude/                    # Claude Code settings & hooks config; generated agents/ and skills/
│   ├── .codex/                     # Codex hooks config & commit rule; generated agents/
│   ├── scripts/
│   │   ├── apps/
│   │   │   └── apps.json           # Master registry of upstream & custom apps with Git URLs
│   │   ├── sites/                  # Individual site definitions (*.json)
│   │   ├── run_tests.py            # Run or debug app tests on a local site
│   │   └── constraints.txt         # Baseline direct URL dependencies
│   ├── frappe-bench/               # Active Frappe bench workspace (Git ignored)
│   └── backups/                    # Local site database backups and dumps (Git ignored)
└── README.md                       # Workspace guide & technical reference
```

---

## 📋 Included Site Profiles (`scripts/sites/`)

Each JSON file in `development/scripts/sites/` defines a site name, setup wizard parameters, and an ordered list of apps and their required branches/tags.

| Config File | Site Name | Included Custom Applications |
|---|---|---|
| `tutorial.json` | `tutorial.localhost` | Lightweight learning sandbox (`airplane_mode`, `commit`) |

*Add your own profile by copying `tutorial.json` and listing the apps (from `scripts/apps/apps.json`) and branches you need.*

---

## 🔌 Container Infrastructure & Stack

Configured through `.devcontainer/docker-compose.yml`:

| Service | Image | Internal Host | Ports | Credentials / Configuration |
|---|---|---|---|---|
| **Frappe Bench** | Custom (`.devcontainer/Dockerfile` based on `frappe/bench:v5.31.1`, with Python 3.14 and Node 24) | `frappe` | `8000-8005`, `9000-9005` | Pre-configured with `glab`, `pre-commit`, Git HTTP tuning, SSH signing, and AI extensions |
| **MariaDB** | `mariadb:11.8` | `mariadb` | `3306` | Root user: `root`, Password: `123`. Data in the `mariadb-v16-data` volume, separate from `version-15`. |
| **Redis Cache** | `redis:alpine` | `redis-cache` | `6379` | `redis://redis-cache:6379` |
| **Redis Queue** | `redis:alpine` | `redis-queue` | `6379` | `redis://redis-queue:6379` (Worker queues & Socket.IO) |

### Pre-configured VS Code Extensions
The Dev Container environment automatically installs the following developer tools and AI companions:
- **Core Python, Web & Markdown**: `ms-python.python`, `ms-vscode.live-server`, `grapecity.gc-excelviewer`, `bierner.markdown-mermaid` (Mermaid diagram preview)
- **Database**: `mtxr.sqltools`, `mtxr.sqltools-driver-mysql`
- **Git & Productivity**: `visualstudioexptteam.vscodeintellicode`, `eamodio.gitlens`
- **AI Coding Agents**:
  - `Google.google-antigravity` (Google Antigravity)
  - `openai.chatgpt` (Codex – OpenAI's coding agent)
  - `anthropic.claude-code` (Claude Code)

---

## 🤖 AI Coding Agents (Claude Code, Codex, Antigravity)

All three agents share one configuration in `development/.agents/`. Edit it there; the agent-specific files are generated or only point to it. See [`development/.agents/README.md`](development/.agents/README.md) for the full layout and the feature matrix per agent.

| What | Source | Notes |
|---|---|---|
| Rules | `development/AGENTS.md` | Codex and Antigravity read it directly; `CLAUDE.md` imports it. |
| Skills | `.agents/skills.sources.json` (upstream) and `.agents/local-skills/` | Installed into `.agents/skills/` and `.claude/skills/`. Not in git. |
| Subagents | `.agents/roles/` | Rendered into `.claude/agents/`, `.codex/agents/` and `.agents/agents/`. |
| Hooks | `.agents/hooks/` | Deny edits to `frappe`, `erpnext` and `hrms`; ask before `git commit`; run the app's ruff after a Python edit. |
| Tools | `.agents/tools/` | Read-only Frappe inspection helpers. |
| Personal memory | `.agents/rules/memory.local.md` | Your preferences and work facts, shared by all agents. Not in git. Claude Code and Antigravity load it automatically; Codex reads it by a rule in `AGENTS.md`. |

### Skill updates
- **Container start:** `lifecycle.py start` runs `.agents/sync.py daily`. Once a day, and after `skills-lock.json` changes, it moves the installed skills to their latest upstream commit. `skills-lock.json` stays unchanged, and an offline start keeps the installed skills.
- **Team pin:** the scheduled `skills-update` CI job updates `skills-lock.json` through an MR.
- **New upstream skills** are not installed until you add them to `.agents/skills.sources.json` and run `python3 .agents/sync.py sync`.

```bash
cd /workspace/development
python3 .agents/sync.py daily     # update skills now (once a day)
python3 .agents/sync.py sync      # apply changes to skills.sources.json
python3 .agents/sync.py local     # copy local skills and render subagents (offline)
```

### First use
- **Codex:** trust the project, then review and trust the project hooks with `/hooks`.
- **Antigravity:** check the hooks under **…** > **Customizations** > **Hooks**.
- **Claude Code:** nothing to do.

Each agent's own home folder (`~/.claude`, `~/.codex`, `~/.gemini`) is a Docker volume, so logins, built-in memory and chat history survive container rebuilds.

The image includes [lifecycle.py](.devcontainer/scripts/lifecycle.py). Rebuild the container after changing this file.

---

## 🐞 VS Code Debugging Configurations

The workspace includes pre-configured debug profiles in `.vscode/launch.json`:

- **`Bench Web`**: Launches and debugs the Frappe web process with `debugpy` attached.
- **`Bench Default Worker`**: Debugs background job executions dispatched to the default queue.
- **`Bench Short Worker` / `Bench Long Worker`**: Debugs short/long burst queue execution.
- **`Frappe: debug current test file`**, **`Frappe: debug test module`**, **`Frappe: debug app tests`**: Debug app tests on a local site. See [Testing Apps on Local Sites](#-testing-apps-on-local-sites).
- **`Honcho + Web debug`**: Compound debug task running Honcho process orchestration alongside the web server debugger.

To start debugging:
1. Open the Debug View (`Ctrl + Shift + D`).
2. Select **`Bench Web`** from the configuration dropdown.
3. Press **`F5`** to launch with breakpoints enabled.

---

## ❓ Troubleshooting

### 1. Permission Denied (publickey) on Private Repositories
- **Symptom**: `git clone git@git.fabrica-dev.com:...` fails.
- **Solution**: Confirm SSH access on your host with `ssh -T git@git.fabrica-dev.com`. Make sure your key is in `~/.ssh/` before the Dev Container is built, as the container mounts this directory into `/home/frappe/.ssh`.

### 2. Browser Displays "Site Not Found"
- **Symptom**: Opening `http://<site-name>:8000` shows Frappe's 404 page.
- **Solution**: Run `bench use <site-name>` inside `frappe-bench`, restart `bench start`, and reload.

### 3. Switch Refs Fails with "Uncommitted Changes"
- **Symptom**: `ultio switch-refs tutorial` halts reporting dirty working trees.
- **Solution**: Run `git status` inside the reported app folder under `development/frappe-bench/apps/<app>`, then commit or stash changes before re-running the switcher.

### 4. Node / Asset Compilation Out of Sync
- **Symptom**: Desk UI components or custom app styles fail to render.
- **Solution**: Run:
  ```bash
  bench setup requirements --node
  bench build
  bench --site <site-name> clear-cache
  ```

---

## 📖 Official References

- [Frappe Framework Docs](https://docs.frappe.io/framework/user/en/introduction)
- [ERPNext Documentation](https://docs.erpnext.com/)
- [Frappe Bench CLI Reference](https://docs.frappe.io/framework/user/en/bench/frappe-commands)
- [VS Code Dev Containers Documentation](https://code.visualstudio.com/docs/devcontainers/containers)
