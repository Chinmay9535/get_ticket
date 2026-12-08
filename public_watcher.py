"""Public, read-only dashboard for the festival's official listings."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Thread
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from booking import END, EVENTS, INTERVAL, LISTING, read_listings

PAGE = Path(__file__).with_name("public_dashboard.html")
state = {"checked": None, "events": dict.fromkeys(EVENTS.values(), "unknown"), "error": None, "finished": False}
redirect = os.environ.get("JATRE_PUBLIC_REDIRECT", "")
if redirect:
    target = urlsplit(redirect)
    if (target.scheme != "https" or not target.netloc.endswith(".onrender.com")
            or target.username or target.password or target.path not in ("", "/")
            or target.query or target.fragment or "\r" in redirect or "\n" in redirect):
        raise ValueError("JATRE_PUBLIC_REDIRECT must be an HTTPS Render service URL")


def retry_after(error):
    header = error.headers.get("Retry-After", "")
    try:
        seconds = int(header)
    except ValueError:
        try:
            seconds = (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            seconds = 0
    return max(INTERVAL, seconds)


def check_listings():
    with urlopen(Request(LISTING, headers={"Accept": "text/html", "User-Agent": "JatreTicketWatch/1.0"}), timeout=15) as response:
        source = response.read(2_000_001)
    if len(source) > 2_000_000:
        raise ValueError("Listing too large")
    return {artist: event["status"] for artist, event in read_listings(source.decode("utf-8")).items()}


def poll():
    while datetime.now(timezone.utc) < END:
        delay = INTERVAL
        try:
            events = check_listings()
        except HTTPError as error:
            state["error"] = "Festival verification is required." if error.code in (401, 403) else "Official listings temporarily unavailable."
            if error.code in (401, 403):
                return
            delay = retry_after(error)
        except (OSError, ValueError):
            state["error"] = "Official listings temporarily unavailable."
        else:
            missing = all(status == "unknown" for status in events.values())
            state.update(events=events, checked=datetime.now(timezone.utc).isoformat(),
                         error="Official entries could not be verified." if missing else None)
        time.sleep(max(0, min(delay, (END - datetime.now(timezone.utc)).total_seconds())))
    state["finished"] = True


class Dashboard(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            if redirect:
                self.send_response(307)
                self.send_header("Location", redirect)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body, kind = PAGE.read_bytes(), "text/html; charset=utf-8"
        elif self.path == "/status":
            body, kind = json.dumps(state.copy()).encode(), "application/json"
        elif self.path == "/healthz":
            body, kind = b"ok", "text/plain"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Dashboard) as server:
        if not redirect:
            Thread(target=poll, daemon=True).start()
        server.serve_forever()
