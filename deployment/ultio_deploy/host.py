"""Explicit, confirmed host changes for Nginx, Certbot and Ubuntu security updates."""

import http.client
import json
import os
import re
import ssl
import time
from pathlib import Path

from .deploy import DIRECTORY, Deployment
from .runner import Runner

NGINX = Path("/etc/nginx/conf.d")
WEBROOT = Path("/var/lib/ultio-acme")
PERIODIC = Path("/etc/apt/apt.conf.d/99ultio-periodic")


def privileged(run: Runner, *args: str, **kwargs):
    return run.cmd(*([] if os.geteuid() == 0 else ["sudo", "-n"]), *args, **kwargs)


def https_config(stack: Deployment, tls: bool) -> str:
    names = [site.name for site in stack.sites]
    if any(
        name.rsplit(".", 1)[-1] in {"local", "localhost", "test", "invalid", "example", "internal"}
        or not name.rsplit(".", 1)[-1].isalpha()
        for name in names
    ):
        raise ValueError("HTTPS needs public DNS names for every site")
    params = {
        "project": stack.project,
        "port": stack.port,
        "names": " ".join(names),
        "hosts": "|".join(name.replace(".", "[.]") for name in names),
        "variable": stack.project.replace("-", "_"),
        "webroot": WEBROOT / stack.project,
    }
    block = (DIRECTORY / "tls.conf.template").read_text().format(**params) if tls else ""
    return (
        (DIRECTORY / "https.conf.template")
        .read_text()
        .format(
            **params, tls=block, redirect="return 308 https://$host$request_uri;" if tls else "return 503;"
        )
    )


def probe(name: str, port: int, tls: bool = False) -> None:
    if tls:
        conn = http.client.HTTPSConnection(name, port, timeout=10, context=ssl.create_default_context())
    else:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.connect()
        if tls:
            expires = ssl.cert_time_to_seconds(conn.sock.getpeercert()["notAfter"])
            if expires < time.time() + 14 * 86400:
                raise RuntimeError(f"Certificate for {name} expires within 14 days")
        conn.request("GET", "/api/method/ping", headers={"Host": name})
        response = conn.getresponse()
        body = json.loads(response.read(4096))
        if response.status != 200 or not isinstance(body, dict) or body.get("message") != "pong":
            raise RuntimeError(f"Site ping failed for {name}")
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise RuntimeError(f"Could not verify {name} on port {port}") from error
    finally:
        conn.close()


def verify_public(name: str) -> None:
    # Give Nginx a moment to activate the new listeners after a graceful reload.
    for attempt in range(5):
        try:
            probe(name, 443, True)
            return
        except RuntimeError:
            if attempt == 4:
                raise
            time.sleep(1)


def public_path(stack: Deployment) -> Path:
    return NGINX / f"{stack.project}.https.conf"


def _install(run: Runner, path: Path, config: str | None) -> None:
    if config is None:
        privileged(run, "rm", "-f", "--", str(path))
    else:
        privileged(run, "install", "-m", "0644", "/dev/stdin", str(path), input=config)
    test = privileged(run, "nginx", "-t", quiet=True)
    if "conflicting server name" in test.stdout:
        raise RuntimeError("Conflicting Nginx hostname. Check existing virtual hosts.")
    privileged(run, "systemctl", "reload", "nginx")


def https(stack: Deployment, run: Runner, enable: bool) -> None:
    path = public_path(stack)
    if path.is_symlink():
        raise ValueError(f"Refusing to replace a symbolic link at {path}")
    old = path.read_text() if path.exists() else None
    if old is not None and not old.startswith(f"# Managed by Ultio for {stack.project}\n"):
        raise ValueError(f"Unmanaged configuration at {path}")
    if not enable and old is None:
        raise ValueError("No managed public listener for this stack")
    if enable:
        email = stack.operations.email
        if not email:
            raise ValueError("Set operations.email for the Let's Encrypt account")
        final = https_config(stack, True)
        for site in stack.sites:
            probe(site.name, stack.port)
        privileged(run, "install", "-d", "-m", "0755", str(WEBROOT / stack.project))
    try:
        if enable:
            run.stage("Validating HTTP challenges and requesting a certificate")
            if old != final:
                _install(run, path, https_config(stack, False))
            privileged(
                run,
                "certbot",
                "certonly",
                "--webroot",
                "-w",
                str(WEBROOT / stack.project),
                "--non-interactive",
                "--agree-tos",
                "--email",
                email,
                "--cert-name",
                stack.project,
                "--keep-until-expiring",
                "--expand",
                "--deploy-hook",
                "/usr/bin/systemctl reload nginx",
                *[arg for site in stack.sites for arg in ("-d", site.name)],
            )
            privileged(run, "systemctl", "enable", "--now", "certbot.timer")
            _install(run, path, final)
            for site in stack.sites:
                verify_public(site.name)
            run.stage("HTTPS verified for all sites. Certificate renewal enabled.")
        else:
            _install(run, path, None)
            run.stage("Public listener removed. The certificate remains in Certbot.")
    except BaseException:
        run.log("Restoring the previous Nginx configuration")
        _install(run, path, old)
        raise


def security_updates(run: Runner, apply: bool) -> None:
    """Respect the administrator's package allowlist and refuse a wider update policy."""
    policy = privileged(run, "apt-config", "dump", quiet=True).stdout
    sources = re.findall(r'(?im)^Unattended-Upgrade::(?:Allowed-Origins|Origins-Pattern):: "([^"]+)"', policy)
    allowed = {
        "${distro_id}:${distro_codename}",
        "${distro_id}:${distro_codename}-security",
        "${distro_id}ESMApps:${distro_codename}-apps-security",
        "${distro_id}ESM:${distro_codename}-infra-security",
    }
    if "${distro_id}:${distro_codename}-security" not in sources or not set(sources) <= allowed:
        raise ValueError(
            "Expected Ubuntu's security-only unattended-upgrades policy. Review apt-config dump."
        )
    if re.search(r'(?im)^Unattended-Upgrade::Automatic-Reboot "(?!false"|0")', policy):
        raise ValueError("Disable automatic reboots before running security updates")
    periodic = (
        'APT::Periodic::Enable "1";\n'
        'APT::Periodic::Update-Package-Lists "1";\n'
        'APT::Periodic::Unattended-Upgrade "1";\n'
    )
    if apply and (PERIODIC.is_symlink() or (PERIODIC.exists() and PERIODIC.read_text() != periodic)):
        raise ValueError(f"Refusing to replace an unmanaged APT file at {PERIODIC}")
    run.stage("Refreshing package indexes and previewing Ubuntu security updates")
    privileged(run, "apt-get", "update", "--error-on=any")
    privileged(run, "unattended-upgrade", "--dry-run", "--verbose")
    if apply:
        run.stage("Installing host updates and enabling daily Ubuntu timers")
        privileged(run, "unattended-upgrade", "--verbose")
        privileged(run, "install", "-m", "0644", "/dev/stdin", str(PERIODIC), input=periodic)
        current = privileged(run, "apt-config", "dump", quiet=True).stdout
        if not all(line in current for line in periodic.splitlines()):
            raise RuntimeError("A conflicting APT configuration prevents daily upgrades")
        privileged(run, "systemctl", "enable", "--now", "apt-daily.timer", "apt-daily-upgrade.timer")
    if Path("/run/reboot-required").exists():
        run.log("Schedule a host reboot to finish applying updates.")
