"""
Host / port configuration (standard library only - read before the server starts).

Priority: command line (--host/--port)  >  QS_HOST / QS_PORT env vars
          >  Settings page (data/settings.json)  >  defaults.

With the default port the app moves to the next free port if 7860 is taken.
A port chosen by the user is strict: if it is busy the app reports an error
instead of silently using another one (production firewalls allow one port).
"""

import ipaddress
import json
import os
import socket
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_FILE = ROOT / "data" / "settings.json"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 7860


def load_settings():
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_settings(data):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def validate(host, port):
    """Return (host, port) cleaned up, or raise ValueError with a readable message."""
    host = (host or "").strip()
    if host.lower() == "localhost":
        host = "127.0.0.1"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        raise ValueError(f"'{host}' is not a valid IP address (e.g. 127.0.0.1, 0.0.0.0 or 192.168.1.20)")
    if ip.version != 4:
        raise ValueError("Only IPv4 addresses are supported")
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise ValueError(f"'{port}' is not a valid port number")
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535")
    return host, port


def port_free(host, port):
    """True if we can bind host:port right now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def next_free_port(host, start):
    for port in range(start, start + 50):
        if port_free(host, port):
            return port
    return start


def resolve(cli_host=None, cli_port=None):
    """Work out where to listen. Returns (host, port, strict, source)."""
    saved = load_settings()
    for source, host, port in (
        ("command line", cli_host, cli_port),
        ("environment", os.environ.get("QS_HOST"), os.environ.get("QS_PORT")),
        ("settings", saved.get("host"), saved.get("port")),
    ):
        if host or port:
            h, p = validate(host or DEFAULT_HOST, port or DEFAULT_PORT)
            return h, p, bool(port), source
    return DEFAULT_HOST, DEFAULT_PORT, False, "default"


def browse_url(host, port):
    """URL a browser on this machine should open (0.0.0.0 is not connectable)."""
    return f"http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}"


def interfaces():
    """IPv4 addresses this machine can listen on, for the Settings dropdown."""
    found = [("127.0.0.1", "This computer only (localhost)"),
             ("0.0.0.0", "All network interfaces (LAN / server)")]
    try:
        import psutil
        for name, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254.")):
                    found.append((a.address, name))
    except ImportError:
        try:
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                if not ip.startswith("127."):
                    found.append((ip, "network"))
        except OSError:
            pass
    seen, out = set(), []
    for ip, label in found:
        if ip not in seen:
            seen.add(ip)
            out.append({"ip": ip, "label": label})
    return out


def lan_urls(host, port):
    """Addresses other machines can use to reach the app."""
    if host == "127.0.0.1":
        return []
    if host != "0.0.0.0":
        return [f"http://{host}:{port}"]
    return [f"http://{i['ip']}:{port}" for i in interfaces() if i["ip"] not in ("127.0.0.1", "0.0.0.0")]
