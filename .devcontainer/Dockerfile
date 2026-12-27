FROM docker.io/frappe/bench:v5.31.1

LABEL maintainer="Ultio Project"
LABEL description="Extended Frappe Bench image with GitLab CLI, pre-commit, and devcontainer tooling"

USER root

# Install latest GitLab CLI (glab) and GitHub CLI (gh)
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends curl ca-certificates; \
    # 1. Install latest GitHub CLI (gh) via official APT repository
    mkdir -p -m 755 /etc/apt/keyrings; \
    curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg; \
    chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg; \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list; \
    apt-get update; \
    apt-get install -y --no-install-recommends gh; \
    # 2. Install latest GitLab CLI (glab) from official release
    ARCH="$(dpkg --print-architecture)"; \
    GLAB_TAG="$(curl -sI https://gitlab.com/gitlab-org/cli/-/releases/permalink/latest | grep -i "^location:" | tr -d '\r' | awk -F'/' '{print $NF}')"; \
    GLAB_VERSION="${GLAB_TAG#v}"; \
    curl -fsSL "https://gitlab.com/gitlab-org/cli/-/releases/${GLAB_TAG}/downloads/glab_${GLAB_VERSION}_linux_${ARCH}.deb" -o /tmp/glab.deb; \
    dpkg -i /tmp/glab.deb; \
    rm -f /tmp/glab.deb; \
    # Cleanup apt caches
    rm -rf /var/lib/apt/lists/*; \
    # Verify installations
    gh --version; \
    glab --version

# Configure system-wide Git HTTP performance optimizations and SSH defaults
RUN git config --system http.version HTTP/1.1 \
    && git config --system http.postBuffer 1048576000 \
    && git config --system http.lowSpeedLimit 0 \
    && git config --system http.lowSpeedTime 999999 \
    && git config --system gpg.format ssh \
    && git config --system gpg.ssh.allowedSignersFile /home/frappe/.ssh/allowed_signers

# Install pre-commit via uv for the frappe user
USER frappe
ENV PATH="/home/frappe/.local/bin:${PATH}"
RUN uv tool install pre-commit
# pyright serves the pyright-lsp Claude Code plugin; the agent home folders must exist so their volumes are owned by frappe
RUN uv tool install pyright && mkdir -p /home/frappe/.claude /home/frappe/.codex /home/frappe/.gemini

# Use the Bench image's uv and Python. Keep Ultio isolated from Bench and the workspace.
COPY --chown=frappe:frappe development/pyproject.toml development/uv.lock /workspace/development/
RUN uv --version && UV_PROJECT_ENVIRONMENT=/home/frappe/.local/share/ultio/venv \
    uv sync --directory /workspace/development --locked --no-python-downloads --python python3 --no-install-project

# Install editable at the bind mount path so source edits are visible immediately.
COPY --chown=frappe:frappe development/ultio/ /workspace/development/ultio/
RUN UV_PROJECT_ENVIRONMENT=/home/frappe/.local/share/ultio/venv \
    uv sync --directory /workspace/development --locked --no-python-downloads --python python3

# Expose only the commands, leaving the image's default Python on PATH.
USER root
RUN ln -sf /home/frappe/.local/share/ultio/venv/bin/ultio /usr/local/bin/ultio \
    && ln -sf /home/frappe/.local/bin/pre-commit /usr/local/bin/pre-commit \
    && ln -sf /home/frappe/.local/bin/pyright /usr/local/bin/pyright \
    && ln -sf /home/frappe/.local/bin/pyright-langserver /usr/local/bin/pyright-langserver

COPY .devcontainer/scripts/lifecycle.py /usr/local/bin/devcontainer-lifecycle.py

# Revert to standard bench user
USER frappe
