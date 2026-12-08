#!/usr/bin/env python3
"""Umbrel setup/status UI and supervisor for openflared.

The container is intentionally boring: a browser setup form enrolls the
connector once, then this process supervises `openflared run` and
`openflared tunnel`. No inbound ports, Docker socket or privileged operations
are needed.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import platform
import re
import signal
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA = Path(os.environ.get("OPENFLARE_DATA_DIR", "/data"))
APP_VERSION = os.environ.get("OPENFLARE_VERSION", "0.5.0")
GET_BASE = os.environ.get("OPENFLARE_GET_BASE", "https://get.openflare.no").rstrip("/")
BIN = Path(os.environ.get("OPENFLARE_BIN", str(DATA / "openflared")))
STATE_DIR = DATA
CONFIG = DATA / "openflared.json"
META = DATA / "umbrel.json"
LOG = DATA / "connector.log"
PORT = int(os.environ.get("PORT", "3000"))
VERSION_TIMEOUT = 10
ENROLL_TIMEOUT = 90
EDGE_RE = re.compile(r"^[A-Za-z0-9._-]+:\d{1,5}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_.-]{4,200}$")


def clean(value: str, limit: int = 200) -> str:
    return str(value or "").strip()[:limit]


def valid_panel(value: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(value)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def binary_arch() -> str:
    machine = platform.machine().lower()
    return {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine, machine)


def ensure_binary() -> None:
    """Download the pinned connector binary into the persistent data volume."""
    if os.environ.get("OPENFLARE_BIN"):
        return
    marker = DATA / ".openflared-version"
    try:
        if BIN.is_file() and os.access(BIN, os.X_OK) and marker.read_text().strip() == APP_VERSION:
            return
    except OSError:
        pass
    arch = binary_arch()
    name = f"openflared-linux-{arch}-{APP_VERSION}"
    base = f"{GET_BASE}/downloads"
    target = DATA / "openflared.new"
    try:
        with urllib.request.urlopen(f"{base}/{name}", timeout=60) as response:
            data = response.read()
        sums = urllib.request.urlopen(f"{base}/SHA256SUMS-{APP_VERSION}", timeout=30).read().decode()
        expected = None
        for line in sums.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == name:
                expected = parts[0]
                break
        if not expected:
            raise RuntimeError(f"no checksum for {name}")
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected:
            raise RuntimeError("connector checksum did not match")
        target.write_bytes(data)
        target.chmod(0o755)
        target.replace(BIN)
        marker.write_text(APP_VERSION)
        marker.chmod(0o600)
        print(f"downloaded {name}", flush=True)
    except Exception as error:
        print(f"connector binary unavailable: {error}", flush=True)
        if not BIN.is_file():
            raise


class Manager:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.processes: dict[str, subprocess.Popen] = {}
        self.stop_event = threading.Event()
        self.supervisor: threading.Thread | None = None
        self.version = ""

    def configured(self) -> bool:
        return CONFIG.is_file() and META.is_file()

    def metadata(self) -> dict:
        try:
            return json.loads(META.read_text())
        except Exception:
            return {}

    def config(self) -> dict:
        try:
            return json.loads(CONFIG.read_text())
        except Exception:
            return {}

    def ensure_dir(self) -> None:
        DATA.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(DATA, 0o700)
        except OSError:
            pass

    def start(self) -> None:
        with self.lock:
            if not self.configured():
                return
            if self.supervisor and self.supervisor.is_alive():
                return
            self.stop_event.clear()
            self.supervisor = threading.Thread(target=self._supervise, daemon=True)
            self.supervisor.start()

    def _supervise(self) -> None:
        while not self.stop_event.is_set():
            try:
                if self.configured():
                    meta = self.metadata()
                    edge = clean(meta.get("edge", ""))
                    if edge:
                        self._ensure("run", [BIN, "run", "--state-dir", str(STATE_DIR)])
                        self._ensure("tunnel", [BIN, "tunnel", "--edge", edge, "--state-dir", str(STATE_DIR)])
            except Exception as error:
                print(f"supervisor: {error}", flush=True)
            self.stop_event.wait(2)

    def _ensure(self, name: str, argv: list[str]) -> None:
        process = self.processes.get(name)
        if process and process.poll() is None:
            return
        LOG.touch(mode=0o600, exist_ok=True)
        log = open(LOG, "ab", buffering=0)
        env = os.environ.copy()
        env.setdefault("RUST_LOG", "info")
        try:
            self.processes[name] = subprocess.Popen(
                argv,
                stdout=log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                env=env,
                start_new_session=True,
            )
            print(f"supervisor: started {name} pid={self.processes[name].pid}", flush=True)
        except OSError as error:
            log.write(f"{name} failed to start: {error}\n".encode())
            log.close()

    def stop(self) -> None:
        with self.lock:
            self.stop_event.set()
            for name, process in list(self.processes.items()):
                if process.poll() is None:
                    try:
                        process.terminate()
                    except ProcessLookupError:
                        pass
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                print(f"supervisor: stopped {name}", flush=True)
            self.processes.clear()
            self.supervisor = None

    def reset(self) -> None:
        self.stop()
        for path in (CONFIG, META, LOG):
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def enroll(self, panel: str, edge: str, token: str, name: str) -> None:
        panel = clean(panel, 300).rstrip("/")
        edge = clean(edge, 300)
        token = clean(token, 300)
        name = clean(name, 100) or "umbrel"
        if not valid_panel(panel):
            raise ValueError("Enter a valid http:// or https:// panel URL.")
        if not EDGE_RE.fullmatch(edge):
            raise ValueError("Enter the edge endpoint as host:port, for example edge.example.com:8444.")
        if not TOKEN_RE.fullmatch(token):
            raise ValueError("Enter the one-time enrollment token from the panel.")
        if not name:
            raise ValueError("Enter a server name.")
        self.ensure_dir()
        args = [BIN, "enroll", "--panel", panel, "--token", token, "--name", name, "--state-dir", str(STATE_DIR)]
        try:
            result = subprocess.run(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=ENROLL_TIMEOUT,
                env={**os.environ, "RUST_LOG": "info"},
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError("Enrollment timed out. Check the panel URL and network access.") from error
        if result.returncode != 0 or not CONFIG.is_file():
            raise ValueError("Enrollment failed. Check the panel URL, edge endpoint and enrollment token.")
        config = self.config()
        META.write_text(
            json.dumps(
                {
                    "panel_url": panel,
                    "edge": edge,
                    "server_id": config.get("server_id", ""),
                    "server_name": config.get("server_name", name),
                    "enrolled_at": int(time.time()),
                }
            )
        )
        try:
            os.chmod(META, 0o600)
            os.chmod(CONFIG, 0o600)
        except OSError:
            pass
        self.start()

    def status(self) -> dict:
        config = self.config()
        meta = self.metadata()
        with self.lock:
            run = self.processes.get("run")
            tunnel = self.processes.get("tunnel")
            status = {
                "configured": self.configured(),
                "panel_url": meta.get("panel_url", config.get("panel_url", "")),
                "edge": meta.get("edge", ""),
                "server_id": config.get("server_id", ""),
                "server_name": config.get("server_name", ""),
                "run_running": bool(run and run.poll() is None),
                "tunnel_running": bool(tunnel and tunnel.poll() is None),
                "version": self.version,
                "logs": self.logs(),
            }
        return status

    def logs(self, limit: int = 12) -> list[str]:
        try:
            lines = LOG.read_text(errors="replace").splitlines()
        except OSError:
            return []
        return [line[-300:] for line in lines[-limit:]]

    def read_version(self) -> str:
        if self.version:
            return self.version
        try:
            result = subprocess.run([BIN, "--version"], capture_output=True, text=True, timeout=VERSION_TIMEOUT)
            if result.returncode == 0:
                self.version = result.stdout.strip()
        except Exception:
            pass
        return self.version


MANAGER = Manager()


def page() -> str:
    status = MANAGER.status()
    configured = status["configured"]
    version = html.escape(status.get("version") or "openflared")
    body = ""
    if configured:
        body = f"""
        <div class="ok"><span class="dot"></span> Enrolled</div>
        <dl>
          <dt>Panel</dt><dd>{html.escape(status.get('panel_url') or '—')}</dd>
          <dt>Edge</dt><dd>{html.escape(status.get('edge') or '—')}</dd>
          <dt>Server</dt><dd>{html.escape(status.get('server_name') or '—')}</dd>
          <dt>Heartbeat</dt><dd>{'running' if status.get('run_running') else 'stopped'}</dd>
          <dt>Tunnel</dt><dd>{'running' if status.get('tunnel_running') else 'stopped'}</dd>
          <dt>Version</dt><dd>{version}</dd>
        </dl>
        <div class="actions">
          <button id="restart" type="button">Restart connector</button>
          <button id="reconfigure" type="button" class="secondary">Reconfigure</button>
        </div>
        <h2>Recent connector log</h2>
        <pre>{html.escape(chr(10).join(status.get('logs') or ['No log output yet.']))}</pre>
        """
    else:
        body = f"""
        <p class="lead">Connect this Umbrel to your Openflare panel. In the panel open <strong>Servers → Add server</strong>, then paste the panel URL, edge endpoint and one-time enrollment token here.</p>
        <form id="enroll">
          <label>Panel URL<input name="panel" type="url" placeholder="https://panel.example.com" required autocomplete="off"></label>
          <label>Edge endpoint<input name="edge" type="text" placeholder="edge.example.com:8444" required autocomplete="off"></label>
          <label>Enrollment token<input name="token" type="password" placeholder="ofe_..." required autocomplete="off"></label>
          <label>Server name<input name="name" type="text" placeholder="umbrel" autocomplete="off"></label>
          <button type="submit">Connect Umbrel</button>
          <p id="error" class="error" role="alert"></p>
        </form>
        """
    script = r"""
    async function refresh(){
      const r=await fetch('/api/status'); const s=await r.json();
      if(s.configured){/* setup done; reload once */}
    }
    const enroll=document.getElementById('enroll');
    if(enroll){enroll.addEventListener('submit',async e=>{
      e.preventDefault(); const f=new FormData(enroll); const err=document.getElementById('error');
      err.textContent='Connecting…'; const button=enroll.querySelector('button[type=submit]'); button.disabled=true;
      try{
        const r=await fetch('/api/enroll',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(Object.fromEntries(f))});
        const j=await r.json(); if(!r.ok) throw new Error(j.error||'Enrollment failed'); location.reload();
      }catch(error){err.textContent=error.message;}finally{button.disabled=false;}
    });}
    const reconfigure=document.getElementById('reconfigure');
    if(reconfigure){reconfigure.addEventListener('click',async()=>{if(!confirm('Clear this enrollment and show the setup form again?'))return; await fetch('/api/reset',{method:'POST'}); location.reload();});}
    const restart=document.getElementById('restart');
    if(restart){restart.addEventListener('click',async()=>{await fetch('/api/restart',{method:'POST'}); location.reload();});}
    """
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Openflare Connector</title>
<style>
:root{{color-scheme:dark;--bg:#080b10;--panel:#0e131b;--line:#27303c;--text:#f5f7fb;--muted:#a4afbf;--accent:#f59e0b;--ok:#54d18a;--error:#ff7b7b}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:720px;margin:0 auto;padding:42px 22px}}h1{{font-size:clamp(2rem,7vw,3.2rem);line-height:1;letter-spacing:-.04em;margin:0 0 10px}}.lead{{color:var(--muted);font-size:1.02rem}}
.card{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:22px;margin-top:22px}}
label{{display:grid;gap:7px;margin:0 0 15px;color:var(--muted);font-size:.82rem;font-weight:600}}input{{width:100%;border:1px solid var(--line);background:#070a0f;color:var(--text);border-radius:8px;padding:11px 12px;font:inherit}}input:focus{{outline:2px solid var(--accent);outline-offset:1px}}button{{border:0;border-radius:8px;padding:10px 15px;background:var(--accent);color:#1a1205;font:inherit;font-weight:700;cursor:pointer}}button.secondary{{background:#1b2330;color:var(--text)}}button:disabled{{opacity:.5;cursor:wait}}.error{{color:var(--error);min-height:1.4em}}.ok{{display:flex;align-items:center;gap:9px;color:var(--ok);font-weight:700}}.dot{{width:9px;height:9px;border-radius:50%;background:var(--ok)}}dl{{display:grid;grid-template-columns:130px 1fr;gap:8px 12px;margin:18px 0 0}}dt{{color:var(--muted)}}dd{{margin:0;overflow-wrap:anywhere}}h2{{font-size:.9rem;color:var(--muted);text-transform:uppercase;letter-spacing:.08em;margin:26px 0 8px}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#070a0f;border:1px solid var(--line);border-radius:9px;padding:12px;color:#dce5f0;font-size:.76rem;max-height:280px;overflow:auto}}.actions{{display:flex;gap:8px;flex-wrap:wrap;margin-top:18px}}footer{{color:var(--muted);font-size:.75rem;margin-top:28px}}
</style></head><body><main><p class="eyebrow" style="color:var(--accent);text-transform:uppercase;letter-spacing:.12em;font-size:.72rem">Openflare · Umbrel</p>
<h1>Connector</h1>
<div class="card">{body}</div>
<footer>Outbound-only. No inbound ports, Docker socket or privileged access.</footer>
</main><script>{script}</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "openflare-umbrel/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        print(f"http: {format % args}", flush=True)

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, content: str) -> None:
        body = content.encode()
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            self.send_html(page())
        elif path == "/api/status":
            self.send_json(200, MANAGER.status())
        elif path == "/healthz":
            body = b"ok\n"
            self.send_response(200)
            self.send_header("content-type", "text/plain")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.send_header("content-length", "0")
            self.end_headers()

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/reset":
            MANAGER.reset()
            self.send_json(200, {"ok": True})
            return
        if path == "/api/restart":
            MANAGER.stop()
            MANAGER.start()
            self.send_json(200, {"ok": True})
            return
        if path != "/api/enroll":
            self.send_json(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("content-length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > 64 * 1024:
            self.send_json(400, {"error": "invalid request"})
            return
        try:
            body = json.loads(self.rfile.read(length))
            MANAGER.enroll(
                str(body.get("panel", "")),
                str(body.get("edge", "")),
                str(body.get("token", "")),
                str(body.get("name", "")),
            )
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
            return
        except Exception as error:
            print(f"enroll failed: {error}", flush=True)
            self.send_json(500, {"error": "enrollment failed"})
            return
        self.send_json(200, {"ok": True, "status": MANAGER.status()})


def main() -> None:
    MANAGER.ensure_dir()
    try:
        ensure_binary()
    except Exception as error:
        print(f"startup binary setup failed: {error}", flush=True)
    MANAGER.read_version()
    MANAGER.start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True

    def shutdown(*_):
        MANAGER.stop()
        server.shutdown()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    print(f"openflare-umbrel listening on :{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
