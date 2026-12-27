# Deploy Frappe and ERPNext v15 with Ultio

Run Ultio from a terminal on **one Linux Docker host**. The `deployment/` directory contains the complete deployment manager. You can use it over SSH without VS Code, a Dev Container or an existing Bench. A stack is one Docker Compose project with one Bench, a MariaDB server and one or more sites.

**Start privately.** Docker publishes application ports on `127.0.0.1`. The default site is `erp.localhost`. Public HTTPS, scheduled maintenance and host security updates each require a separate confirmation.

| Goal | Guide |
|---|---|
| Start a new installation | [Prepare the server](#prepare-the-server) · [Start a stack](#start-a-stack) · [Open the site](#open-the-site) |
| Understand the layout | [Compare architectures](#choose-an-architecture) · [Service diagrams](#how-the-stack-works) · [Recognize container names](#identify-the-stack-in-docker) |
| Change a deployment | [Profile fields](#configure-a-stack) · [Switch layouts](#switch-an-existing-stack) · [Add sites](#add-a-site-to-the-same-bench) · [Run multiple stacks](#run-multiple-stacks) |
| Manage a server | [Monitor usage](#monitor-server-usage) · [Backups and restore tests](#back-up-and-test-recovery) · [Schedules and alerts](#schedule-checks-backups-and-alerts) · [HTTPS](#publish-sites-over-https) · [Ubuntu updates](#install-host-security-updates) |
| Operate from scripts or investigate failures | [Command reference](#automation) · [Troubleshooting](#troubleshoot-a-deployment) · [Files and credentials](#where-data-lives) |

## Prepare the server

Keep the entire directory at a stable path. Docker mounts [provision.py](provision.py) and, for Compact, the [Procfile](Procfile) read-only. A maintenance timer also records the launcher and profile paths.

| Feature | What the host needs |
|---|---|
| All stacks | Linux, `python3`, [uv](https://docs.astral.sh/uv/getting-started/installation/), Docker Engine and the Docker Compose plugin with inline configs and `--wait` support. The manager requires Python 3.11 or newer in its uv environment. |
| Compact | Host Nginx. Standard includes a private Nginx container. |
| Public HTTPS with either layout | Host Nginx, Certbot, `certbot.timer`, public DNS and incoming TCP 80 and 443 |
| Encrypted backups and restore drills | Restic, OpenSSH client, a writable remote SFTP repository and enough temporary disk space |
| Scheduled maintenance | A systemd user manager that stays active after logout |
| Host package updates | Ubuntu with APT, `unattended-upgrades`, systemd and sudo access |

Use the same deployment account for every command on a stack. Run these checks on the server.

```sh
python3 --version
uv --version
docker version
docker compose version
docker context inspect --format '{{.Endpoints.docker.Host}}'
```

The Docker endpoint must start with `unix:///`. Leave `DOCKER_HOST` unset. Check that `docker version` can reach the server. The account needs access to the local Docker socket. The first run also needs access to the locked Python packages and the pinned Docker images unless already cached.

## Start a stack

### 1. Create the profile

From a repository checkout, run `cd deployment`. If you copied the directory alone, start in the folder containing `ultio` and [stack.example.toml](stack.example.toml). Preserve the executable bit on `ultio`. All remaining server commands assume this directory.

```sh
./ultio deploy init --name prod-erp
```

```text
Project   ultio-v15-prod-erp
Profile   /srv/ultio/deployment/stack.toml
Private credentials   /home/operator/.config/ultio/ultio-v15-prod-erp
```

The paths above are examples. The launcher uses uv to keep the manager’s Python environment under your home directory. `init` creates the profile and credentials without starting containers. For a new Compact installation, use `./ultio deploy init --name prod-erp --architecture compact` as your first command.

**Choose the site hostname before applying.** Keep `erp.localhost` for the private walkthrough. If you plan to enable HTTPS, replace it with your actual DNS name in `stack.toml` now. Run `./ultio deploy init` again after adding or changing site names. An existing site cannot be renamed by editing the profile. See [profile fields](#configure-a-stack).

### 2. Review and apply

```sh
./ultio deploy plan
./ultio deploy
```

`plan` validates the saved profile and prints its summary without contacting Docker. Check the project name, image, ports and site list. The second command opens the terminal dashboard. This abbreviated example shows the defaults.

```text
+-------------------------------------------------------------------+
| ULTIO  /  Deployment                                              |
| (•) Standard   9 containers · built-in Nginx                      |
| ( ) Compact    4 containers · host Nginx                          |
|                                                                   |
| /srv/ultio/deployment/stack.toml                                  |
| Local Docker host   ultio-v15-prod-erp   /   Frappe 15            |
| Container Nginx    127.0.0.1:8015                                 |
|   erp.localhost   frappe + erpnext                                |
| [Reload] [Status] [Monitor] [Logs] [Check] [Apply] [Stop]         |
| F5 Display       F6 Monitor       F7 Operations       Ctrl+Q Quit |
+-------------------------------------------------------------------+
```

Select **Standard** or **Compact** with the arrow keys and Space, or click a row. Select **Apply** and verify the project name before confirming. The dashboard streams progress and shows elapsed time. In a noninteractive terminal, run `./ultio deploy apply --yes` after reviewing the plan.

```mermaid
flowchart TD
    P["Review saved profile"] --> A["Confirm Apply"]
    A --> V["Check credentials, Compose and volumes"]
    V --> B["Start MariaDB, Redis and Bench"]
    B --> S{"Does the site exist?"}
    S -->|Yes| C["Verify installed apps"]
    S -->|No| N["Create site and enable scheduling"]
    C --> R["Start remaining services"]
    N --> R
    R --> D{"Layout"}
    D -->|Standard| G["Check bundled Nginx"]
    D -->|Compact| H["Check Bench directly"]
    H --> I["Install host Nginx block"]
    G --> K["Check all site routes"]
    I --> K
```

Ultio checks every listed site. If an existing site's app list differs or a site on the volume is missing from the profile, provisioning stops. Review [troubleshooting](#troubleshoot-a-deployment) before retrying.

### 3. Verify the routes

**Standard** checks the bundled Nginx route during Apply. **Compact** checks Bench directly first. For Compact, [install the host Nginx block](#configure-host-nginx) before running the following checks.

```sh
./ultio deploy status
./ultio deploy check
```

Expect nine running services for Standard or four for Compact, then a line such as `erp.localhost responded on 127.0.0.1:8015` for each site. [Open the site](#open-the-site) to finish the ERPNext setup wizard.

### Dashboard controls

| Control | Result |
|---|---|
| **Reload** | Reads edits from disk and discards an unconfirmed layout preview |
| **Status** / **Logs** | Shows this project's containers, including stopped ones, or recent service output |
| **Check** | Calls the HTTP ping endpoint for every hostname through the configured Nginx port |
| **Apply** / **Stop** | Confirms changes or takes the stack offline. Both preserve existing volumes. Apply again to resume. |
| **F5** | Toggles compact screen spacing and automatic log scrolling. Screen spacing has no effect on the container layout. |
| **F6** / **Monitor** | Opens the [live resource monitor](#monitor-server-usage), including **All stacks** without a valid profile |
| **F7** / **Operations** | Opens [server operations](#manage-server-operations) for the saved profile |
| **Ctrl+Q** | Quits the dashboard when idle. Wait for the active operation to finish before quitting. Docker keeps the stack running. |

## Configure a stack

`stack.toml` is local to the deployment directory by default. Start from [the version-specific example](stack.example.toml), which includes the full image digest. Keep this file separate from the JSON profiles used for development.

| Field | Example or default | Meaning |
|---|---|---|
| `major` | `15` | Must match this release of Ultio |
| `name` | `"prod-erp"` | Stable project identity. Start with a lowercase letter and use up to 32 lowercase letters, digits and single hyphens between words. |
| `architecture` | `"standard"` | New profiles use Standard. Older profiles missing this field retain Compact. |
| `port` | `8015` | Private HTTP and WebSocket entry point for either layout |
| `web_port` / `socketio_port` | `8115` / `9115` | Compact's private upstreams. Choose three distinct ports in the range 1024–65535. |
| `image` | `frappe/erpnext:v15.107.0` plus digest | Keep the full `@sha256:…` pin. Changing the image on an existing sites or database volume requires a migration plan. |
| `[[sites]]` | One table per site | At least one unique lowercase hostname with a domain and an `apps` list. Frappe is included automatically. |
| `[operations]` | Optional | [Contact email, SFTP repository, UTC backup hour and alert thresholds](#manage-server-operations) |

Edit the profile with a text editor, run `init` if you added sites, then run `plan`. In an open dashboard, choose **Reload**. Only **Apply** saves a layout selected on screen. Other actions use the saved configuration.

## Open the site

On the server, check the private route with the exact site hostname from the profile. Substitute your own hostname and port if you changed the defaults.

```sh
curl -fsS -H 'Host: erp.localhost' http://127.0.0.1:8015/api/method/ping
```

A successful request returns `{"message":"pong"}`.

```text
Laptop browser             SSH tunnel                 Linux server
erp.localhost:8015  ->  127.0.0.1:8015  =====>  127.0.0.1:8015  ->  Nginx
```

For a remote server, run this command on your computer. Replace `user@server` with your SSH destination. Keep the tunnel open while browsing.

```sh
ssh -N -L 127.0.0.1:8015:127.0.0.1:8015 user@server
```

For the default profile, visit [http://erp.localhost:8015](http://erp.localhost:8015). Sign in as `Administrator` with the initial password in the server file `~/.config/ultio/ultio-v15-prod-erp/erp.localhost.admin`. Change it after signing in. Finish the ERPNext setup wizard in the browser. There is no demo data.

For a public hostname, [enable HTTPS](#publish-sites-over-https) and browse to your site’s HTTPS address. The initial password filename follows the hostname, for example `erp.example.com.admin`.

Use a trusted terminal to access these files. Keep a secure copy of the credential directory and site encryption keys. Repeating `init` preserves existing files and adds credentials for new sites. It cannot reset passwords in a running database. Restore lost credentials from your secure backup.

## Choose an architecture

| | Standard | Compact |
|---|---|---|
| Containers | 9 | 4 |
| Nginx | Included in Compose | Install and configure on the host |
| Workers | Separate short and long processes in dedicated containers | One process in Bench handles short, default and long jobs |
| Scheduling and real-time updates | Each has its own container | Both run inside Bench |
| Tradeoff | Restart individual services and process jobs concurrently | Fewer processes. A long job can delay quick jobs. Restarting Bench restarts all its processes. |

Choose [Standard](#standard) if a long import and a short email job need to run at the same time. Choose [Compact](#compact) if you can share one worker and already manage Nginx on the host. Redis stores jobs until a Bench worker executes them.

### Switch an existing stack

Take a [verified backup](#back-up-and-test-recovery), schedule downtime and let active jobs finish. Keep the stack name, image and sites unchanged. Select the new layout, review it and confirm **Apply**. Cancel leaves the saved profile unchanged. The manager saves the choice in `stack.toml` before starting Docker. If Apply fails, review the saved settings and logs before retrying.

- **Standard to Compact** removes this stack’s five dedicated containers and recreates Bench with the combined processes. Configure host Nginx after applying.
- **Compact to Standard** requires the configured `port` to be free. Disable the old host Nginx listener for this stack and reload Nginx, or select a different free port in `stack.toml` before applying.

After the switch, check every route and verify any public listener. Both directions retain the database, site and queue volumes and reuse the same credentials. For automation, edit `architecture`, review `./ultio deploy plan` and run `./ultio deploy apply --yes`.

## Configure host Nginx

**Compact private listener.** Standard already includes this listener in Docker. Both layouts can use an additional [public HTTPS listener](#publish-sites-over-https) on the host.

Generate a server block from your site names and ports. Review it before installing it on the server. These commands assume the host includes `/etc/nginx/conf.d/*.conf` inside its HTTP configuration and uses systemd. Use a unique filename per stack and back up an existing file before replacing it.

```sh
./ultio deploy nginx > ultio-v15-prod-erp.conf
cat ultio-v15-prod-erp.conf
sudo install -m 0644 ultio-v15-prod-erp.conf /etc/nginx/conf.d/ultio-v15-prod-erp.conf
sudo nginx -t && sudo systemctl reload nginx
./ultio deploy check
```

The `nginx` command only prints the private configuration. Repeat this step after changing hostnames or ports. The generated block accepts only the configured hostnames. If the check fails, inspect the Nginx error log and `./ultio deploy logs`.

| Profile field | Default | Listener |
|---|---|---|
| `port` | `127.0.0.1:8015` | Host Nginx, used by browsers and SSH tunnels |
| `web_port` | `127.0.0.1:8115` | Bench HTTP on container port 8000 |
| `socketio_port` | `127.0.0.1:9115` | Socket.IO on container port 9000 |

## Identify the stack in Docker

Choose a stable name such as `prod-erp` during initialization. Changing the name selects different volumes and credentials.

```text
ultio-v15-prod-erp-bench-1
      |   |        |     |
      |   |        |     replica number
      |   |        service
      |   environment and customer
      Frappe major version
```

| Container suffix | Responsibilities |
|---|---|
| `bench-1` | Runs Frappe and ERPNext. In Compact, it also runs Socket.IO, a worker and the scheduler. The sites volume holds configuration and uploads. |
| `mariadb-1` | MariaDB 10.11 stores each site's business records in a separate database. |
| `redis-cache-1` | Redis caches frequently used data. |
| `redis-queue-1` | Redis holds pending jobs and carries real-time events. The queue uses a persistent volume. |

Standard adds five services to those four.

| Container suffix | Responsibilities |
|---|---|
| `nginx-1` | Serves assets, proxies HTTP to Bench and forwards WebSocket traffic. Only this container publishes a host port. |
| `node-socketio-1` | Delivers real-time browser updates. |
| `bench-worker-short-1` | Handles short and default jobs. |
| `bench-worker-long-1` | Handles long jobs and can help with default and short jobs. |
| `bench-scheduler-1` | Checks recurring tasks and queues jobs for workers. |

Use `./ultio deploy status` to list this stack. During Apply, Ultio runs site provisioning inside the existing Bench container.

## How the stack works

### Standard

The six application containers use the same ERPNext image and sites volume. Nginx serves static assets directly. The scheduler queues recurring tasks, and the workers run jobs outside web requests.

```mermaid
flowchart TD
    Browser["Private HTTP or host TLS proxy"] --> N["nginx · 8015 to 8080"]
    N -->|HTTP| B["bench"]
    N -->|WebSocket| S["node-socketio"]
    B --> DB[(mariadb)]
    B --> C[(redis-cache)]
    B --> Q[(redis-queue)]
    Q --> S
    Scheduler["bench-scheduler"] --> Q
    Q --> Short["bench-worker-short"]
    Q --> Long["bench-worker-long"]
    Short --> DB
    Long --> DB
```

### Compact

Host Nginx proxies HTTP, including assets and public uploads, to Gunicorn running Frappe with static file support. It forwards `/socket.io` to Node.js. Nginx needs no access to the sites volume.

```mermaid
flowchart TD
    Browser["Private HTTP or host TLS proxy"] --> Web["Host Nginx · 8015"]
    subgraph Bench["bench-1"]
        API["Gunicorn and Frappe"]
        Socket["Node.js and Socket.IO"]
        Scheduler["Scheduler"]
        Workers["Combined worker"]
    end
    Web -->|HTTP on 8115| API
    Web -->|Real-time on 9115| Socket
    API --> DB[(MariaDB 10.11)]
    API --> Cache[(Redis cache)]
    API --> Queue[(Redis queue)]
    Queue --> Socket
    Scheduler --> Queue
    Queue --> Workers
    Workers --> DB
```

[Honcho uses the Procfile](Procfile) to run the four processes together. The scheduler queues recurring tasks. The worker takes jobs from Redis. Restarting Bench restarts all four processes. The first start waits for successful provisioning. Later restarts reuse the sites volume.

## Add a site to the same bench

Keep the original site in `stack.toml`. Append a new table for each additional site. This example extends a private stack. For an HTTPS stack, use a public DNS name in place of `accounts.localhost` before you apply.

```toml
[[sites]]
name = "accounts.localhost"
apps = ["erpnext"]
```

Generate the additional credential and review the plan. Confirm that both sites appear before you select **Apply**.

```sh
./ultio deploy init
./ultio deploy plan
./ultio deploy
```

Standard updates its Nginx configuration automatically. In Compact, [regenerate the host Nginx configuration](#configure-host-nginx). With the tunnel open, visit `http://accounts.localhost:8015`. The new site gets a separate database and initial administrator password.

If the stack already serves public traffic, verify the new site’s private route and run [Enable public HTTPS](#publish-sites-over-https) again to update the certificate.

Sites share a single app image. Frappe is automatic. Use `apps = []` for a Frappe-only site. The default image includes ERPNext. For other apps, build a compatible [custom Frappe image](https://github.com/frappe/frappe_docker) and pin its digest **before the first apply**. Use a trusted image because provisioning gives it the database credentials. The development app catalog and tutorial settings are separate.

## Run multiple stacks

Choose **another site** when you want the same app image, workers and maintenance window. Choose **another stack** when you want independent ports, credentials, volumes, backups and restart times.

```text
One Linux host
|
+-- stack.toml   -> ultio-v15-prod-erp    127.0.0.1:8015
|   +-- erp.localhost          database A and site files
|   +-- accounts.localhost     database B and site files
|   +-- shared Bench, Redis, MariaDB server and backup
|
+-- hr.toml      -> ultio-v15-prod-hr     127.0.0.1:8215
    +-- hr.localhost           database C and site files
    +-- separate Bench, Redis, MariaDB server and backup
```

For a second Standard stack, create a second profile from the same deployment folder.

```sh
./ultio deploy init --name prod-hr --config hr.toml
```

In `hr.toml`, change the existing `port` to `8215` and the existing `[[sites]]` hostname to `hr.localhost`. Keep `major` and the full image digest. For Compact, also choose unused `web_port` and `socketio_port` values. Give each stack a separate SFTP path if you enable backups.

```sh
./ultio deploy init --config hr.toml
./ultio deploy plan --config hr.toml
./ultio deploy --config hr.toml
```

Select **Apply** after confirming that the header shows `ultio-v15-prod-hr` and the intended port. Pass `--config hr.toml` to subsequent commands for this stack. Omitting it selects `stack.toml`. **The project name determines which volumes and secrets Ultio uses.** A second filename alone does not create an independent stack.

## Where data lives

```text
Deployment account
  ~/.config/ultio/ultio-v15-prod-erp/
    db-root                 MariaDB root credential
    erp.localhost.admin     Initial Administrator password
    initialized             Names of previously created credentials
    operation.lock          Prevents overlapping changes to this stack
    restic-password         Recovery key created by backup-init
    alert-url               Optional HTTPS webhook supplied by the operator
    operations.sqlite3      Health checks, job results and alert state
  ~/.local/share/ultio/checkouts/
    ...                     Locked Python environment managed by uv

Docker volumes
  ultio-v15-prod-erp_sites      Site configuration, encryption keys and uploads
  ultio-v15-prod-erp_database   MariaDB data for all sites
  ultio-v15-prod-erp_queue      Persisted Redis queue
```

The credentials directory is private to the deployment account. Keep secrets out of Git, support tickets and screenshots. Use mode `0600` for secret files. Save the profile, original credentials and recovery key securely outside this server. Keep access to the original pinned images for recovery.

**Stop** takes the stack offline and leaves the volumes, credentials and profile in place. **Apply** starts it again. If the maintenance timer is active, it will continue to check the stopped stack. For planned extended downtime, disable scheduled maintenance first and re-enable it after checking the sites. The public Nginx listener has a separate [removal action](#publish-sites-over-https).

## Monitor server usage

Open `./ultio deploy`, press **F6** or choose **Monitor**, then select **All stacks**. The dashboard groups running containers by Docker Compose project, including projects outside Ultio. It refreshes every five seconds and lists the largest RAM users first. Choose **Sort by CPU** to find the busiest stack.

This example compares two release versions on a server with eight logical CPUs and 16 GiB of RAM. The ERP stack uses two cores and a quarter of the server’s memory.

```text
All Compose stacks   ·   14:32:05
Server capacity   8 logical CPUs   ·   16.00 GiB RAM

Compose project         CPU    Cores         RAM    RAM %
---------------------------------------------------------
Server               50.00%     4.00    8.00 GiB   50.00%
All stacks (2)       37.50%     3.00    6.00 GiB   37.50%

ultio-v16-prod-erp   25.00%     2.00    4.00 GiB   25.00%
ultio-v15-prod-hr    12.50%     1.00    2.00 GiB   12.50%

[ This stack ]   [ All stacks ]   [ Sort by CPU ]   [ Back ]
```

- **CPU** and **RAM %** use the server’s total capacity. One fully used logical CPU on this server accounts for 12.5%.
- **Server** covers the whole host. **All stacks** sums Docker’s usage for running Compose containers. Host processes such as Compact’s Nginx appear only in the server row.
- **This stack** shows the selected profile’s total and individual containers. Sites sharing a Bench share its resources. Press **Esc** to return to the deployment dashboard.

| Task | Command |
|---|---|
| Watch every running Compose project without a profile | `./ultio deploy monitor --all` |
| Watch the containers in one stack | `./ultio deploy monitor --config /path/to/stack.toml` |
| Print one snapshot of all stacks | `./ultio deploy monitor --all --once` |

Press **Ctrl+C** to exit the live command. Piping or redirecting the output produces a single snapshot. Live readings refresh only while the monitor is open. The separate [maintenance timer](#schedule-checks-backups-and-alerts) records periodic health checks for history.

## Manage server operations

Press **F7** from the deployment dashboard. The menu uses the saved profile. Use Tab and Enter or click an action. **Health check** and **Recent history** run immediately. Other actions show a confirmation with the stack name and expected changes. Choose **Cancel** to return without applying them.

```text
ULTIO  /  Server operations    ·    Esc to return

  Health check
  Recent history
  Initialize backup storage
  Back up stack
  Test latest restore
  Enable scheduled maintenance
  Disable scheduled maintenance
  Enable public HTTPS
  Remove public HTTPS
  Preview Ubuntu security updates
  Install Ubuntu security updates
  Back
```

Uncomment the optional `[operations]` table in `stack.toml` or add it once at the end. Replace the sample contact and remote path with your own. The example values below use UTC and percentages of total host capacity.

```toml
[operations]
email = "ops@example.com"
repository = "sftp:backup@vault.example.com:/data/ultio-v15-prod-erp"
backup_hour = 2
cpu_percent = 90
ram_percent = 90
disk_percent = 90
```

| Setting | When you need it |
|---|---|
| `email` | Let's Encrypt account contact for public HTTPS |
| `repository` | SFTP destination for backup initialization, backups, restore drills and scheduling. Keep passwords out of this URL. |
| `backup_hour` | Integer from 0 through 23. The default window starts at 02:00 UTC. |
| `cpu_percent`, `ram_percent`, `disk_percent` | Integer thresholds from 1 through 100. A health check fails when any host reading reaches or exceeds its threshold. Disk usage is measured on `/`. |

After editing, choose **Reload**. For HTTPS or Ubuntu updates, run `sudo -v` in the same terminal before starting Ultio. Privileged commands use `sudo -n` and fail if authorization expires. Backup and monitoring jobs run as your deployment account.

### Back up and test recovery

Install Restic and the OpenSSH client. Choose a dedicated [Restic SFTP repository](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html) on another server. Verify the remote SSH host key independently and configure key-based SFTP access for this account, including unattended jobs. The storage path must be writable. Ultio cannot determine whether a DNS name actually points off-host.

```sh
./ultio deploy backup-init --yes
# Save a separate copy of the generated recovery password now.
./ultio deploy backup --yes
./ultio deploy restore-test --yes
```

**Keep the recovery password outside this server.** It lives at `~/.config/ultio/ultio-v15-prod-erp/restic-password` for this example. Losing it can make every snapshot unusable. Initialize an empty repository once. For an existing Ultio repository, restore its original password file with permissions `0600`.

**Plan downtime.** Let long jobs finish first. Ultio checks the repository and running services, stops the stack, copies the sites, MariaDB and queue volumes, then restarts the original containers before uploading. Restic encrypts the archives, profile and original database and administrator credentials. Keep enough free space under the deployment account's home directory for an uncompressed copy and on Docker storage for the restore drill. Protect the host disk because temporary files contain private data. Ultio retains all snapshots. Set a retention policy on the backup server.

```mermaid
flowchart TD
    A["Check repository, services and space"] --> B["Stop the stack"]
    B --> C["Copy sites, database and queue"]
    C -->|Success| D["Restart original services"]
    C -->|Copy fails| E["Attempt restart and report failure"]
    D --> F["Upload encrypted snapshot"]
    F -.->|Separate restore drill| G["Download and verify the latest snapshot"]
    G --> H["Start isolated MariaDB and Redis"]
    H --> I["Verify installed apps on each site"]
    I --> J["Remove temporary resources"]
```

The local copy needs free space equal to the estimated size of the three volumes plus 10% and 64 MiB. Ultio checks this before stopping services. The stack returns to service before the network upload. After any interruption, verify **Status** and **Check**.

| Included in the encrypted snapshot | Keep separately |
|---|---|
| Sites, database and queue archives | Restic recovery password and SSH access to the vault |
| Profile and image identifiers in `manifest.json` | Deployment directory and access to the pinned Docker images |
| Original `db-root` and site `.admin` files | Host configuration, webhook URL and any separately rotated credentials |

The drill selects the latest snapshot tagged for this project, verifies the downloaded files and checks the project, image versions and sites. It starts isolated MariaDB and Redis containers on an internal network, then checks each site's installed apps using Bench. It publishes no ports and runs no workers. It removes the temporary resources after the check. A drill never overwrites the live stack. Actual disaster recovery and application migrations require an operator.

### Schedule checks, backups and alerts

Enabling the Ultio maintenance timer requires a reachable backup repository. The Bench scheduler that queues Frappe jobs runs independently. For a one-time check without a repository, run `./ultio deploy health`.

On a systemd host, enable user services after logout with `loginctl enable-linger` for the deployment account. Set up the repository and run a manual drill first. For Compact, install the [host Nginx configuration](#configure-host-nginx) so the local HTTP check can reach the sites.

```sh
./ultio deploy health
./ultio deploy schedule --yes
./ultio deploy history
systemctl --user list-timers 'ultio-*'
journalctl --user -u ultio-v15-prod-erp-maintenance.service
```

- Every five minutes, the user timer checks running services, site responses, host CPU, RAM and root filesystem usage. The history includes each stack's CPU and RAM share. Managed HTTPS sites also get a public certificate check with a 14-day expiry warning.
- During the selected UTC hour, Ultio attempts one backup per day and a restore drill every seven days. The first scheduled drill runs in the first backup window unless a recent drill succeeded. Jobs run sequentially. A failed backup can be retried manually. If the host misses the entire hour, the next window is the following day.
- **Recent history** shows the last 30 events. Ultio keeps 30 days of checks and backup results in `operations.sqlite3` in the stack's credentials directory.
- For external alerts, set up the private `alert-url` file described below with mode `0600`. Ultio sends a JSON POST containing `project`, `status` and `message` on the first failure and recovery of each job. Without a webhook, use history and the systemd journal. A separate external uptime check is needed to detect a failed host.
- Run `./ultio deploy unschedule --yes` before moving the profile or retiring a stack. This removes only its user timer and service. Ubuntu and certificate timers are shared across the host.

```text
Per-stack systemd user timer
  |
  +-- Every 5 minutes     health check -> local history -> failure or recovery alert
  |
  +-- 02:00–02:59 UTC     daily backup when due (default window)
                          weekly restore drill when due

Host services shared across projects
  +-- certbot.timer             certificate renewal
  +-- apt-daily.timer           package indexes
  +-- apt-daily-upgrade.timer   eligible Ubuntu updates
```

A recovered health check sends the following JSON payload.

```json
{
  "project": "ultio-v15-prod-erp",
  "status": "recovered",
  "message": "health recovered"
}
```

Use an endpoint that accepts HTTPS POST requests and returns a 2xx status. Keep the webhook URL in `~/.config/ultio/ultio-v15-prod-erp/alert-url` on one line. Alert states are `failed` and `recovered`. The timer runs health checks and any due jobs in sequence. Long backups or drills can delay the next health reading.

### Publish sites over HTTPS

Install host Nginx and Certbot with `certbot.timer`. Point every site name at this server and allow inbound TCP 80 and 443. Confirm that Nginx includes `/etc/nginx/conf.d/*.conf`, and that another virtual host does not own these names. Set `operations.email` and review the [Let's Encrypt subscriber agreement](https://letsencrypt.org/repository/) before confirming. Leave the Docker ports on loopback.

```mermaid
flowchart TD
    Browser["Public browser"] -->|HTTP 80| HTTP["Host Nginx"]
    HTTP -->|ACME challenge| W["Certificate webroot"]
    HTTP -->|Other requests| Redirect["308 redirect to HTTPS"]
    Browser -->|HTTPS 443| TLS["Host Nginx terminates TLS"]
    Redirect --> TLS
    TLS --> P["127.0.0.1:8015"]
    Tunnel["Private SSH tunnel"] --> P
    P -->|Standard| N["Bundled Nginx"]
    P -->|Compact| H["Private host Nginx block"]
    N --> App["Bench HTTP and Socket.IO"]
    H --> App
```

There are two Nginx roles. The public host block handles certificates and forwards requests to the private listener. The private listener routes the site's HTTP and WebSocket traffic. On Compact, the same host Nginx runs both blocks. Public HTTPS adds no Docker containers.

For Standard, run **Apply** to load the current proxy rules. For Compact, regenerate and install the private host Nginx block. Confirm that `./ultio deploy check` passes.

```sh
sudo -v
./ultio deploy https --yes
./ultio deploy health
```

Ultio installs `/etc/nginx/conf.d/ultio-v15-prod-erp.https.conf` for this example, obtains a certificate with [Certbot webroot](https://eff-certbot.readthedocs.io/en/stable/using.html#webroot), enables renewal with an Nginx reload hook and redirects HTTP to HTTPS. It tests Nginx before reload and checks the public route for each site. A failure triggers restoration of the previous Nginx configuration. Reapply HTTPS after adding a hostname or changing a port.

Run `./ultio deploy https-off --yes` to remove the managed public listener. The private endpoint, certificate files and shared Certbot timer remain. Review certificate retirement in Certbot if you permanently remove the domain.

### Install host security updates

On Ubuntu with `unattended-upgrades`, preview the host-wide changes before scheduling a maintenance window. Services may restart during package installation.

```sh
sudo -v
./ultio deploy updates-check --yes
```

Review the package list and arrange the maintenance window. When ready to install, run the following command once for the host.

```sh
sudo -v
./ultio deploy updates --yes
```

Ultio checks the [Ubuntu security update policy](https://ubuntu.com/server/docs/how-to/software/automatic-updates/), refreshes APT and simulates the upgrade. **Install Ubuntu security updates** also installs eligible packages, writes `/etc/apt/apt.conf.d/99ultio-periodic` and enables the daily APT timers. It refuses wider package sources and automatic reboots. Schedule required reboots yourself. This operation covers host packages. The pinned Frappe, MariaDB and Redis images still require separate release review and migration planning.

## Automation

Use `./ultio deploy --help` to list commands. Each example below runs from the deployment directory. Append `--config /path/to/stack.toml` to target a saved profile. The default path is beside the launcher. Use a terminal for the dashboard and explicit actions for scripts.

| Task | Command |
|---|---|
| Create a profile and credentials | `./ultio deploy init --name prod-erp --architecture standard` |
| Add credentials for newly listed sites | `./ultio deploy init` |
| Preview the saved profile | `./ultio deploy plan` |
| Create missing sites or resume the stack | `./ultio deploy apply --yes` |
| Print Compact's private Nginx configuration | `./ultio deploy nginx` |
| Verify HTTP routing for every site | `./ultio deploy check` |
| Inspect running and stopped services | `./ultio deploy status` |
| Show the last 80 log lines per service | `./ultio deploy logs` |
| Take the stack offline and keep the volumes | `./ultio deploy stop --yes` |
| Watch this stack's containers | `./ultio deploy monitor` |
| Read one snapshot of every running Compose project | `./ultio deploy monitor --all --once` |
| Record health and process alert state changes | `./ultio deploy health` |
| Read the latest 30 recorded events | `./ultio deploy history` |
| Initialize an empty SFTP repository | `./ultio deploy backup-init --yes` |
| Back up all sites in this project with downtime | `./ultio deploy backup --yes` |
| Test the latest matching snapshot in isolation | `./ultio deploy restore-test --yes` |
| Install or remove the per-project timer | `./ultio deploy schedule --yes` / `./ultio deploy unschedule --yes` |
| Run one scheduled cycle, including any due backup or drill | `./ultio deploy maintain --yes` |
| Enable or remove the public HTTPS listener | `./ultio deploy https --yes` / `./ultio deploy https-off --yes` |
| Refresh package indexes and simulate Ubuntu updates | `./ultio deploy updates-check --yes` |
| Install eligible host packages and enable daily APT timers | `./ultio deploy updates --yes` |

`--name` and `--architecture` apply to initialization. Repeating `init` preserves the existing project and layout. `--all` and `--once` are monitor options. `monitor --all` works without a profile.

For commands marked `--yes`, omitting confirmation prints a summary and exits with an argument error. Use `plan` for a successful read-only profile preview. Treat any nonzero exit as a failed or interrupted command. Check **Status** and **Logs** before retrying changes.

## Troubleshoot a deployment

Start with the saved profile and the stack's state. For a nondefault profile, add the same `--config` argument to each command.

```sh
./ultio deploy plan
./ultio deploy status
./ultio deploy logs
./ultio deploy check
```

| Symptom | What to check |
|---|---|
| Profile missing or **Apply** disabled | Check the path and branch. For a new stack, run `init`. For an existing stack, recover the original profile and credentials. Select **Reload**. |
| Docker context or socket error | Use the deployment account on the Docker server. Check `docker version`, the local Unix endpoint and `DOCKER_HOST` in [server preparation](#prepare-the-server). |
| Address already in use | Compare the profile's ports with `docker ps` and `ss -ltn`. During a layout switch, check for a leftover private host Nginx listener. |
| Compact says Bench is ready but **Check** fails | Install or regenerate the [host Nginx block](#configure-host-nginx). Confirm the upstream ports and hostname, then test with `sudo nginx -t`. |
| Browser shows a missing site | Use the hostname in `[[sites]]`. Requests to a bare IP lack the expected Host header. Compare with the [curl check](#open-the-site). |
| Existing site, image or app mismatch | Compare the saved site list, app names, major and image digest with the last working profile. Apply cannot migrate or uninstall apps. |
| Backup fails before shutdown | Verify SFTP access, host key trust, repository password, free space and all expected running services. Check the [backup requirements](#back-up-and-test-recovery). |
| Backup or restore drill fails | Check the latest event, service output and repository. Verify the original pinned images and site list. After a failed backup, verify that the source stack restarted. |
| No scheduled runs | Check the deployment account's user timer, login lingering, journal, profile path, stack name and UTC hour. Review [the schedule](#schedule-checks-backups-and-alerts). |
| HTTPS activation fails | Check every DNS name, port 80 reachability, duplicate virtual hosts, Certbot and the private HTTP route. Review `sudo nginx -t` and the previous listener after rollback. |
| Another operation is running | Wait for the active command or maintenance job to finish. Leave the lock file in place. |
| Credentials or a volume are missing | Stop changes. Confirm the project name and account, then investigate the original volumes and recover the matching credentials. Avoid creating replacement data over a partial installation. |

**If a deployment stops halfway through**, some sites or containers may already exist. Preserve the logs and volumes, correct the cause, review the plan and retry only when the profile matches the existing data. A restore drill verifies a backup in isolation. It cannot repair or replace a live database.

## Deployment files

```text
deployment/
  ultio                 Python launcher
  pyproject.toml        Runtime dependencies and test tools
  uv.lock               Locked versions
  ultio_deploy/
    cli.py, ui.py       Commands and deployment dashboard
    views.py, ui.tcss   Screens, dialogs and styling
    deploy.py           Profiles, credentials and Compose lifecycle
    checks.py           Local Docker, project lock and HTTP checks
    runner.py           Process execution and credential redaction
    monitor.py          Live host and Compose resource usage
    operations.py       Operations shared by CLI and dashboard
    backups.py          Restic snapshots and restore drills
    maintenance.py      Timer, health history and alerts
    host.py             HTTPS and Ubuntu updates
  stack.example.toml    Version-specific defaults
  compose.yaml          Services and volumes shared by both layouts
  compose.standard.yaml Dedicated services and container Nginx
  compose.compact.yaml  Combined processes and host ports
  Procfile              Compact processes inside Bench
  provision.py          Site creation and verification
  nginx.conf.template   Shared loopback proxy rules
  https.conf.template   HTTP challenges and redirects
  tls.conf.template     Host TLS and WebSocket proxy
  tests/                Host and provisioning tests
```

### Test the deployment manager

From this directory, run the following checks in a temporary uv environment. The test suite uses temporary profiles and simulated Docker and host operations.

```sh
uv run --isolated --locked --group dev python -m pytest -q
uv run --isolated --locked --group dev ruff check ultio_deploy tests provision.py ultio
```

These checks do not issue certificates, publish sites or install host updates.
