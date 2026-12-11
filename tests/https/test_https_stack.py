"""HTTPS in Docker: compose.yaml with compose.https.yaml, Caddy in front of todosmith, for real.

Marked `docker` and skipped by a plain `pytest`; run them with `pytest -m docker` (Docker with Compose, curl and
openssl needed; the installability test also needs Chromium: `uv run playwright install chromium`). The stack runs as
its own Compose project with its own image names, on a free port on 127.0.0.1, so it can't touch a todosmith you run.

Names are resolved with curl's --resolve and Chromium's host resolver rules: todo.test is never looked up in DNS.
Let's Encrypt itself isn't contacted: its tests check what the setup builds and configures, not a certificate.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

pytestmark = pytest.mark.docker

ROOT = Path(__file__).resolve().parents[2]
NAME = "todo.test"
TOKEN = secrets.token_hex(32)
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
}


# The tests' shared fixture gives each test a fake HOME (to keep your git config out); docker needs the real one for
# its Compose plugin, and Playwright for its browsers.
REAL_HOME = os.environ.get("HOME", "")


@pytest.fixture(autouse=True)
def real_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", REAL_HOME)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class Stack:
    tmp: Path
    port: int
    project: str = field(default_factory=lambda: f"todosmith-https-test-{secrets.token_hex(3)}")
    env: dict[str, str] = field(default_factory=dict)

    @property
    def data(self) -> Path:
        return self.tmp / "todo"

    @property
    def certs(self) -> Path:
        return self.tmp / "certs"

    def write_env(self, **changes: str) -> None:
        self.env.update(changes)
        (self.tmp / ".env").write_text("".join(f"{k}={v}\n" for k, v in self.env.items()))

    def compose(self, *args: str, check: bool = True, timeout: float = 600) -> subprocess.CompletedProcess[str]:
        cmd = [
            "docker",
            "compose",
            "--project-name",
            self.project,
            "--project-directory",
            str(ROOT),
            "--env-file",
            str(self.tmp / ".env"),
            "-f",
            str(ROOT / "compose.yaml"),
            "-f",
            str(ROOT / "compose.https.yaml"),
            "-f",
            str(self.tmp / "test.yaml"),
            *args,
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if check and r.returncode != 0:
            raise AssertionError(f"{' '.join(args)} failed:\n{r.stdout}\n{r.stderr}")
        return r

    def curl(self, path: str, *args: str, name: str = NAME, scheme: str = "https", ca: Path | None = None) -> str:
        """curl through Caddy, `name` resolved to 127.0.0.1; returns headers and body."""
        ca = ca or self.tmp / "root.crt"
        url = f"{scheme}://{name}:{self.port}{path}"
        cmd = [
            "curl",
            "-sS",
            "-i",
            "--max-time",
            "10",
            "--resolve",
            f"{name}:{self.port}:127.0.0.1",
            "--cacert",
            str(ca),
        ]
        r = subprocess.run([*cmd, *args, url], capture_output=True, text=True)
        if r.returncode != 0:
            raise ConnectionError(f"curl {url}: exit {r.returncode}: {r.stderr.strip()}")
        return r.stdout

    def inspect(self, service: str, template: str) -> str:
        cid = self.compose("ps", "-q", service).stdout.strip()
        return subprocess.run(
            ["docker", "inspect", "-f", template, cid], capture_output=True, text=True, check=True
        ).stdout.strip()

    def up(self) -> None:
        self.compose("up", "-d", "--wait", "--wait-timeout", "120")

    def caddy_logs(self) -> str:
        return self.compose("logs", "caddy", check=False).stdout


# curl -i output, read in text mode: lines end in \n


def _status(response: str) -> int:
    return int(response.split("\n", 1)[0].split()[1])


def _header(response: str, name: str) -> list[str]:
    head = response.split("\n\n", 1)[0]
    return [line.split(":", 1)[1].strip() for line in head.split("\n")[1:] if line.lower().startswith(name + ":")]


def _body(response: str) -> str:
    return response.split("\n\n", 1)[1]


def _wait_for(check: Callable[[], object], seconds: float = 30) -> None:
    """Until `check` returns something true; connection errors and failed asserts count as "not yet"."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            if check():
                return
        except (ConnectionError, OSError, AssertionError):
            if time.monotonic() > deadline:
                raise
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        time.sleep(0.5)


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    for tool in ("docker", "curl", "openssl"):
        if not shutil.which(tool):
            pytest.skip(f"needs {tool}")
    tmp = tmp_path_factory.mktemp("https")
    st = Stack(tmp, _free_port())
    st.data.mkdir()
    st.certs.mkdir()
    # Our own image names, so a todosmith you run (todosmith:latest) is never replaced by this branch's build; the
    # certs folder from the test's temporary folder.
    (tmp / "test.yaml").write_text(
        f"""
services:
  todosmith:
    image: todosmith-https-test-app:test
  caddy:
    image: todosmith-https-test-caddy:test
    volumes:
      - {st.certs}:/certs:ro
"""
    )
    st.write_env(
        TODOSMITH_DATA_DIR=str(st.data),
        TODOSMITH_TOKEN=TOKEN,
        TODOSMITH_BIND="127.0.0.1",
        TODOSMITH_PORT=str(st.port),
        TODOSMITH_HTTPS_NAME=NAME,
        TODOSMITH_HTTPS_CERTS="internal",
        TZ="America/New_York",
    )
    subprocess.run(
        [str(Path(sys.executable).with_name("todosmith")), "init", str(st.data)],
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
    )
    subprocess.run(["chmod", "-R", "a+rwX", str(st.data)], check=True)  # the container's user is uid 1000
    try:
        st.compose("build")
        st.up()
        # Caddy's root certificate: made at the first start
        _wait_for(lambda: st.compose("cp", "caddy:/data/caddy/pki/authorities/local/root.crt", str(tmp / "root.crt")))
        _wait_for(lambda: _status(st.curl("/healthz")) == 200)
        yield st
    finally:
        print(st.caddy_logs())
        # let the host delete what the container wrote (as uid 1000)
        st.compose(
            "run", "--rm", "--no-deps", "--entrypoint", "sh", "todosmith", "-c", "chmod -R a+rwX /data", check=False
        )
        st.compose("down", "-v", "--remove-orphans", check=False)


# ---- Caddy's own certificate authority (the default) ----


def test_https_with_a_valid_certificate(stack: Stack) -> None:
    r = stack.curl("/healthz")
    assert _status(r) == 200 and json.loads(_body(r)) == {"status": "ok"}
    page = stack.curl("/")
    assert _status(page) == 200 and "app.js" in page


def test_only_caddy_is_published(stack: Stack) -> None:
    assert stack.inspect("todosmith", "{{json .HostConfig.PortBindings}}") in ("{}", "null")
    bindings = json.loads(stack.inspect("caddy", "{{json .HostConfig.PortBindings}}"))
    assert bindings == {f"{stack.port}/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(stack.port)}]}


def test_plain_http_is_redirected(stack: Stack) -> None:
    r = stack.curl("/api/list", scheme="http")
    assert _status(r) in (301, 302, 307, 308)
    assert _header(r, "location") == [f"https://{NAME}:{stack.port}/api/list"]


def test_names_caddy_has_no_certificate_for_are_refused(stack: Stack) -> None:
    with pytest.raises(ConnectionError):
        stack.curl("/healthz", name="evil.test")


def test_sign_in_cookie_is_secure(stack: Stack) -> None:
    r = stack.curl("/api/session", "-H", "content-type: application/json", "--data", json.dumps({"token": TOKEN}))
    assert _status(r) == 200
    (cookie,) = _header(r, "set-cookie")
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie


def test_changes_and_origins_through_caddy(stack: Stack) -> None:
    auth = ["-H", f"authorization: Bearer {TOKEN}", "-H", "content-type: application/json"]
    r = stack.curl("/api/add", *auth, "--data", json.dumps({"text": "Over HTTPS"}))
    assert _status(r) == 200, r
    # written by the container's uid 1000: on Linux not the owner of the test, so git needs safe.directory to read it
    git = ["git", "-c", "safe.directory=*", "-C", str(stack.data), "log", "--format=%s"]
    log = subprocess.run(git, capture_output=True, text=True, check=True)
    assert 'add: "Over HTTPS" to This week' in log.stdout.splitlines()
    page = ["-H", f"origin: https://{NAME}:{stack.port}"]
    assert _status(stack.curl("/api/list", *auth, *page)) == 200
    r = stack.curl("/api/list", *auth, "-H", "origin: https://evil.test")
    assert _status(r) == 403


def test_mcp_through_caddy(stack: Stack) -> None:
    headers = ["-H", "content-type: application/json", "-H", "accept: application/json, text/event-stream"]
    r = stack.curl("/mcp", *headers, "--data", json.dumps(INIT))
    assert _status(r) == 401
    r = stack.curl("/mcp", *headers, "-H", f"authorization: Bearer {TOKEN}", "--data", json.dumps(INIT))
    assert _status(r) == 200 and "mcplate" in r


def test_live_updates_through_caddy(stack: Stack) -> None:
    """Caddy must pass the event stream on as it comes, not buffer it."""
    cmd = ["curl", "-sS", "-N", "--max-time", "20", "--resolve", f"{NAME}:{stack.port}:127.0.0.1"]
    cmd += ["--cacert", str(stack.tmp / "root.crt"), "-H", f"authorization: Bearer {TOKEN}"]
    proc = subprocess.Popen([*cmd, f"https://{NAME}:{stack.port}/api/events"], stdout=subprocess.PIPE, text=True)
    versions: list[str] = []

    def read() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            if line.startswith("data: "):
                versions.append(line[6:].strip())

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        _wait_for(lambda: len(versions) == 1, 10)
        auth = ["-H", f"authorization: Bearer {TOKEN}", "-H", "content-type: application/json"]
        assert _status(stack.curl("/api/add", *auth, "--data", json.dumps({"text": "Live"}))) == 200
        _wait_for(lambda: len(versions) == 2, 5)
        assert versions[0] != versions[1]
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_caddy_is_locked_down(stack: Stack) -> None:
    assert stack.inspect("caddy", "{{.HostConfig.ReadonlyRootfs}}") == "true"
    assert stack.inspect("caddy", "{{json .HostConfig.CapDrop}}") == '["ALL"]'
    assert "no-new-privileges:true" in stack.inspect("caddy", "{{json .HostConfig.SecurityOpt}}")
    assert stack.inspect("caddy", "{{.Config.User}}") == "1000:1000"


def _spki_hash(cert: Path) -> str:
    """The base64 SHA-256 of a certificate's public key, for Chromium's --ignore-certificate-errors-spki-list."""
    pub = subprocess.run(["openssl", "x509", "-in", str(cert), "-pubkey", "-noout"], capture_output=True, check=True)
    der = subprocess.run(["openssl", "pkey", "-pubin", "-outform", "der"], input=pub.stdout, capture_output=True)
    return base64.b64encode(hashlib.sha256(der.stdout).digest()).decode()


def _installability_errors(url: str, *chromium_args: str) -> list[str]:
    """What Chromium says stands in the way of installing the page as an app. Full Chromium, not the headless shell
    Playwright uses by default (it can't install apps, and says nothing is in the way of any page), with a normal
    profile, not a private one (in which nothing can be installed)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p, tempfile.TemporaryDirectory() as profile:
        try:
            context = p.chromium.launch_persistent_context(profile, channel="chromium", args=list(chromium_args))
        except Exception as e:  # Chromium isn't installed
            pytest.skip(f"Chromium: {e}")
        try:
            page = context.new_page()
            page.goto(url)
            page.wait_for_load_state("networkidle")
            cdp = context.new_cdp_session(page)
            assert cdp.send("Page.getAppManifest").get("data"), "the page's manifest wasn't found"
            result = cdp.send("Page.getInstallabilityErrors")
            return [e["errorId"] for e in result["installabilityErrors"]]
        finally:
            context.close()


def test_the_web_app_is_installable_over_https(stack: Stack) -> None:
    """What this is all about: a phone or desktop browser installs the web app as an app only from a secure origin."""
    leaf = stack.tmp / "leaf.pem"
    out = subprocess.run(
        ["openssl", "s_client", "-connect", f"127.0.0.1:{stack.port}", "-servername", NAME],
        input="",
        capture_output=True,
        text=True,
    ).stdout
    leaf.write_text(re.search(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", out, re.S).group(0))  # type: ignore[union-attr]
    resolve = f"--host-resolver-rules=MAP {NAME} 127.0.0.1"
    trust = f"--ignore-certificate-errors-spki-list={_spki_hash(leaf)}"
    assert _installability_errors(f"https://{NAME}:{stack.port}/", resolve, trust) == []


def test_the_web_app_is_not_installable_over_plain_http(tmp_path: Path) -> None:
    """The same web app over plain HTTP, by name (not localhost, which browsers treat as secure)."""
    data = tmp_path / "todo"
    env = {**os.environ, "TODOSMITH_DATA": str(data), "TODOSMITH_TOKEN": TOKEN}
    todosmith = str(Path(sys.executable).with_name("todosmith"))
    subprocess.run([todosmith, "init", str(data)], env=env, check=True, capture_output=True)
    port = _free_port()
    cmd = [todosmith, "serve", "--port", str(port), "--public-url", f"http://{NAME}:{port}"]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_for(lambda: socket.create_connection(("127.0.0.1", port), timeout=1).close() is None, 10)
        errors = _installability_errors(f"http://{NAME}:{port}/", f"--host-resolver-rules=MAP {NAME} 127.0.0.1")
        assert "not-from-secure-origin" in errors
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_an_ip_address_instead_of_a_name(stack: Stack) -> None:
    """Without a name in DNS: Caddy's certificate authority signs a certificate for the address itself."""
    stack.write_env(TODOSMITH_HTTPS_NAME="127.0.0.1")
    try:
        stack.up()
        _wait_for(lambda: _status(stack.curl("/healthz", name="127.0.0.1")) == 200)
        r = stack.curl("/api/session", "-H", "content-type: application/json", "--data", json.dumps({"token": TOKEN}),
                       name="127.0.0.1")  # fmt: skip
        assert _status(r) == 200 and "Secure" in _header(r, "set-cookie")[0]
    finally:
        stack.write_env(TODOSMITH_HTTPS_NAME=NAME)
        stack.up()
        _wait_for(lambda: _status(stack.curl("/healthz")) == 200)


# ---- your own certificate files ----


def _own_ca(folder: Path) -> Path:
    """A certificate authority and a certificate for todo.test from it, as an IT department would hand them out. RSA:
    macOS's openssl (LibreSSL) writes EC keys with explicit parameters, which Go (Caddy) rejects."""

    def run(*args: str) -> None:
        subprocess.run(["openssl", *args], cwd=folder, check=True, capture_output=True)

    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
        "-subj", "/CN=Test IT CA", "-keyout", "ca.key", "-out", "ca.pem")  # fmt: skip
    (folder / "ext.cnf").write_text(f"subjectAltName=DNS:{NAME}\nextendedKeyUsage=serverAuth\n")
    run("req", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={NAME}",
        "-keyout", "key.pem", "-out", "leaf.csr")  # fmt: skip
    run("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2",
        "-extfile", "ext.cnf", "-out", "cert.pem")  # fmt: skip
    return folder / "ca.pem"


def test_your_own_certificate_files(stack: Stack, tmp_path: Path) -> None:
    ca = _own_ca(tmp_path)
    shutil.copy(tmp_path / "cert.pem", stack.certs / "cert.pem")
    shutil.copy(tmp_path / "key.pem", stack.certs / "key.pem")
    (stack.certs / "key.pem").chmod(0o644)  # readable by the container's uid 1000; on a server: chown 1000, mode 600
    stack.write_env(TODOSMITH_HTTPS_CERTS="files")
    try:
        stack.up()
        _wait_for(lambda: _status(stack.curl("/healthz", ca=ca)) == 200)
        with pytest.raises(ConnectionError):  # not Caddy's own any more
            stack.curl("/healthz")
    finally:
        stack.write_env(TODOSMITH_HTTPS_CERTS="internal")
        stack.up()
        _wait_for(lambda: _status(stack.curl("/healthz")) == 200)


# ---- the settings check, and Let's Encrypt as far as it goes without a domain ----


def _start_with(stack: Stack, **env: str) -> subprocess.CompletedProcess[str]:
    """Run the caddy service once with these settings, as `up` would start it."""
    args = [a for k, v in env.items() for a in ("-e", f"{k}={v}")]
    return stack.compose("run", "--rm", "--no-deps", *args, "caddy", check=False, timeout=60)


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"HTTPS_CERTS": "bogus"}, "TODOSMITH_HTTPS_CERTS must be internal, files or letsencrypt, not 'bogus'"),
        ({"HTTPS_CERTS": "letsencrypt"}, "TODOSMITH_HTTPS_CERTS=letsencrypt needs TODOSMITH_HTTPS_DNS"),
        ({"HTTPS_CERTS": "letsencrypt", "HTTPS_DNS": "cloudflare"}, "no add-on for the DNS provider 'cloudflare'"),
        ({"HTTPS_NAME": ""}, "set TODOSMITH_HTTPS_NAME"),
    ],
)
def test_bad_settings_get_a_plain_message(stack: Stack, env: dict[str, str], message: str) -> None:
    r = _start_with(stack, **env)
    assert r.returncode != 0 and message in r.stderr, r.stderr


def test_files_missing(stack: Stack) -> None:
    for f in stack.certs.iterdir():
        f.unlink()
    r = _start_with(stack, HTTPS_CERTS="files")
    assert r.returncode != 0 and "/certs/cert.pem is missing" in r.stderr, r.stderr


def test_lets_encrypt_setup(stack: Stack) -> None:
    """Built with a DNS provider's add-on, the configuration asks the right CA for a certificate through that
    provider. (Getting one needs a real domain: try it with TODOSMITH_HTTPS_ACME_CA set to Let's Encrypt's staging.)"""
    stack.write_env(TODOSMITH_HTTPS_DNS="duckdns")
    try:
        stack.compose("build", "caddy")
        assert "dns.providers.duckdns" in stack.compose("run", "--rm", "--no-deps", "--entrypoint", "caddy", "caddy",
                                                        "list-modules", "--skip-standard").stdout  # fmt: skip
        r = _start_with(stack, HTTPS_CERTS="letsencrypt")
        assert r.returncode != 0 and "needs TODOSMITH_HTTPS_DNS_TOKEN" in r.stderr, r.stderr
        staging = "https://acme-staging-v02.api.letsencrypt.org/directory"
        env = {"HTTPS_CERTS": "letsencrypt", "HTTPS_DNS_TOKEN": "a-token", "HTTPS_ACME_CA": staging}
        args = [a for k, v in env.items() for a in ("-e", f"{k}={v}")]
        r = stack.compose("run", "--rm", "--no-deps", *args, "--entrypoint", "caddy", "caddy",
                          "adapt", "--config", "/etc/caddy/Caddyfile", "--validate")  # fmt: skip
        config = json.loads(r.stdout)
        policies = config["apps"]["tls"]["automation"]["policies"]
        (policy,) = [p for p in policies if NAME in p.get("subjects", [])]
        (issuer,) = [i for i in policy["issuers"] if i["module"] == "acme"]
        assert issuer["ca"] == staging
        assert issuer["challenges"]["dns"]["provider"] == {"name": "duckdns", "api_token": "a-token"}
    finally:
        stack.write_env(TODOSMITH_HTTPS_DNS="")
        stack.compose("build", "caddy")
