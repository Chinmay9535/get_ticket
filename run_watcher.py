"""Serve the dashboard and watch RSVPs in a normal local Chromium session."""

from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from getpass import getpass
import hmac
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Empty, Full, Queue
import re
import secrets
import shutil
from threading import Thread
import time
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

from booking import Booking, END, INTERVAL, LISTING, read_listings

FOLDER = Path(__file__).resolve().parent


def valid_profile(name, email):
    return 2 <= len(name) <= 120 and len(email) <= 254 and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)


def festival_url(url, path):
    address = urlsplit(url)
    return (address.scheme == "https" and address.netloc in ("bengalurujatre.in", "www.bengalurujatre.in")
            and address.path == path)


class Watch:
    def __init__(self, context, name, email, phone, folder):
        self.context = context
        self.page = context.new_page() if context else None
        self.dashboard = None
        self.verification = None
        self.actions = Queue(maxsize=8)
        self.paused = False
        self.next_check = time.monotonic()
        self.retry_until = 0
        self.state = {"events": {}, "checked": None, "error": None, "finished": False,
                      "verified": False, "bookingArmed": False, "verificationOpen": False,
                      "profileReady": bool(valid_profile(name, email)), "browserOpen": bool(context)}
        self.booking = Booking(name, email, phone, folder / ".rsvp-attempts", self.booking_page,
                               self.navigate, self.observe_response)

    def attach_browser(self, context):
        self.context = context
        context.on("close", lambda _: self.browser_closed())
        self.dashboard = context.pages[0] if context.pages else context.new_page()
        self.page = context.new_page()

    def browser_closed(self):
        self.context = self.page = self.dashboard = self.verification = None
        self.state.update(verificationOpen=False, bookingArmed=False, browserOpen=False)
        self.pause("The browser closed. Use Verify festival access to reopen it.")

    @contextmanager
    def booking_page(self):
        page = self.context.new_page()
        try:
            yield page
        finally:
            if page != self.verification and not page.is_closed():
                page.close()

    def pause(self, message):
        self.paused = True
        self.state.update(verified=False, error=message)

    def navigate(self, page, url):
        response = page.goto(url, wait_until="domcontentloaded", timeout=18000)
        self.observe_response(response)
        return response

    def show_verification(self, page):
        self.verification = page
        self.state["verificationOpen"] = True
        self.pause("Complete the festival check in the open tab. The watch will resume automatically.")
        page.bring_to_front()

    def check_verification(self):
        page = self.verification
        if page.is_closed():
            self.verification = None
            self.state["verificationOpen"] = False
            self.pause("The verification tab closed. Use Verify festival access to reopen it.")
            return
        if festival_url(page.url, "/events"):
            listings = read_listings(page.content())
            if any(item["status"] == "unknown" for item in listings.values()):
                return
        else:
            path = urlsplit(page.url).path
            if not path.startswith("/events/") or not festival_url(page.url, path):
                return
            if not page.locator("form.event-rsvp-form").is_visible():
                return
            listings = None
        self.verification = None
        self.state["verificationOpen"] = False
        if self.dashboard and not self.dashboard.is_closed():
            self.dashboard.bring_to_front()
        page.close()
        self.next_check = time.monotonic() + INTERVAL
        self.paused = False
        if listings is None:
            self.check(refresh=True)
        else:
            self.accept_listings(listings)

    def observe_response(self, response):
        if response and (response.status in (401, 403) or response.headers.get("cf-mitigated") == "challenge"):
            self.pause("Festival access needs attention. Use Verify festival access.")
            if response.request.is_navigation_request():
                self.show_verification(response.frame.page)
        elif response and response.status == 429:
            raw = response.headers.get("retry-after", "")
            try:
                wait = int(raw)
            except ValueError:
                try:
                    wait = (parsedate_to_datetime(raw) - datetime.now(timezone.utc)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    wait = 120
            self.retry_until = time.monotonic() + max(INTERVAL, wait)
            self.next_check = max(self.next_check, self.retry_until)
            self.state.update(verified=False, error="The festival asked the watcher to wait before checking again.")

    def can_book(self):
        return (not self.paused and self.state["verified"] and self.state["bookingArmed"]
                and time.monotonic() >= self.retry_until and datetime.now(timezone.utc) < END)

    def check(self, refresh):
        if time.monotonic() < self.retry_until:
            return
        if self.page.is_closed():
            self.page = self.context.new_page()
            refresh = True
        if refresh:
            response = self.navigate(self.page, LISTING)
            if response is None or not response.ok or self.paused:
                if not self.state["error"]:
                    self.state.update(verified=False, error="The official page is unavailable. Checking again shortly.")
                return
        if not festival_url(self.page.url, "/events"):
            self.pause("Return to the official concert listings, then resume the watch.")
            return
        listings = read_listings(self.page.content())
        if any(item["status"] == "unknown" for item in listings.values()):
            self.pause("Both listings must load in the festival tab. Check the page, then resume.")
            return
        if os.environ.get("RENDER"):
            self.page.close()
        self.accept_listings(listings)

    def accept_listings(self, listings):
        self.paused = False
        self.state.update(events=listings, checked=datetime.now(timezone.utc).isoformat(), verified=True, error=None)
        self.booking.check(listings, self.can_book)

    def run(self, launch_browser=None):
        while datetime.now(timezone.utc) < END:
            if self.paused or self.context is None:
                delay = 1.0
            else:
                delay = max(0.0, min(1.0, self.next_check - time.monotonic()))
            try:
                action = self.actions.get(timeout=delay)
            except Empty:
                action = None
            try:
                if action == "verify":
                    if self.context is None and launch_browser:
                        self.state["error"] = "Starting the verification browser…"
                        try:
                            launch_browser()
                        except (Error, OSError) as error:
                            self.pause("Chromium could not start. Try opening the verification browser again.")
                            print(f"Verification browser startup failed: {type(error).__name__}", flush=True)
                            continue
                    if self.context is None:
                        continue
                    if self.verification is not None and not self.verification.is_closed():
                        self.verification.bring_to_front()
                        continue
                    if self.page.is_closed():
                        self.page = self.context.new_page()
                    if not festival_url(self.page.url, "/events") and time.monotonic() >= self.retry_until:
                        self.navigate(self.page, LISTING)
                    self.show_verification(self.page)
                elif action == "resume":
                    if self.verification is not None:
                        self.check_verification()
                    elif self.context is not None:
                        self.check(refresh=False)
                elif isinstance(action, tuple) and action[0] == "profile":
                    _, self.booking.name, self.booking.email = action
                    self.state.update(profileReady=True, bookingArmed=False)
                elif action == "arm":
                    if self.state["verified"] and self.state["profileReady"] and not self.paused:
                        self.state["bookingArmed"] = True
                        self.booking.check(self.state["events"], self.can_book)
                elif action == "disarm":
                    self.state["bookingArmed"] = False
                elif self.verification is not None:
                    self.check_verification()
                elif self.context is not None and not self.paused and time.monotonic() >= self.next_check:
                    self.next_check = time.monotonic() + INTERVAL
                    self.check(refresh=True)
            except (Error, OSError, ValueError) as error:
                self.state.update(verified=False, error="The browser check failed. Look at the festival tab.")
                print(type(error).__name__ + " during a browser check", flush=True)
        self.state.update(finished=True, bookingArmed=False)


def serve(watch):
    token = secrets.token_urlsafe(24)
    desktop_key = secrets.token_bytes(32)
    desktop_path = "/novnc/websockify"
    desktop_page = Path("/usr/share/novnc/vnc.html")
    preview_origin = os.environ.get("JATRE_DASHBOARD_ORIGIN")
    dashboard = (FOLDER / "Jatre-Ticket-Watch.html").read_text(encoding="utf-8")

    def desktop_signature(expiry):
        return hmac.digest(desktop_key, expiry.encode("ascii"), "sha256").hex()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/healthz":
                self.reply(200, b"ok", "text/plain")
                return
            if self.headers.get("Host") not in self.server.allowed_hosts:
                self.send_error(403)
                return
            if self.path == "/":
                body = dashboard.replace("__LOCAL_ACTION_TOKEN__", token).encode()
                self.reply(200, body, "text/html; charset=utf-8")
            elif self.path == "/public":
                body = (FOLDER / "public_dashboard.html").read_bytes()
                self.reply(200, body, "text/html; charset=utf-8")
            elif self.path == "/desktop-session" and os.environ.get("RENDER"):
                self.send_response(303)
                self.send_header("Location", "/novnc/vnc.html?autoconnect=1&resize=scale&path=novnc/websockify")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif urlsplit(self.path).path == "/desktop-view" and os.environ.get("RENDER"):
                body = desktop_page.read_bytes()
                expiry = str(int(time.time()) + 600)
                session = expiry + "." + desktop_signature(expiry)
                self.reply(200, body, "text/html; charset=utf-8", {
                    "Set-Cookie": f"jatre_desktop={session}; Secure; HttpOnly; SameSite=Strict; Path={desktop_path}; Max-Age=600",
                })
            elif self.path == "/desktop-auth" and os.environ.get("RENDER"):
                try:
                    entry = SimpleCookie(self.headers.get("Cookie", ""))["jatre_desktop"].value
                    expiry, signature = entry.split(".", 1)
                    authorized = bool(re.fullmatch(r"[0-9]{1,12}", expiry) and re.fullmatch(r"[0-9a-f]{64}", signature)
                                      and int(expiry) >= time.time()
                                      and hmac.compare_digest(signature, desktop_signature(expiry)))
                except (CookieError, KeyError, ValueError):
                    authorized = False
                self.reply(204 if authorized else 403, b"", "text/plain")
            elif self.path == "/status":
                self.reply(200, json.dumps({**watch.state, "bookings": watch.booking.status(),
                           "intervalSeconds": INTERVAL, "remoteDesktop": bool(os.environ.get("RENDER"))}).encode(),
                           "application/json")
            elif self.path == "/public-status":
                public = {key: watch.state[key] for key in ("checked", "finished")}
                public["events"] = {name: event["status"] for name, event in watch.state["events"].items()}
                public["error"] = "Check the official festival listing for current status." if watch.state["error"] else None
                public["ownerControls"] = bool(os.environ.get("RENDER"))
                self.reply(200, json.dumps(public).encode(), "application/json")
            else:
                self.send_error(404)

        def do_POST(self):
            if self.headers.get("Origin") not in self.server.allowed_origins or not secrets.compare_digest(
                    self.headers.get("X-Jatre-Action", ""), token):
                self.send_error(403)
                return
            action = {"/verify": "verify", "/resume": "resume", "/arm": "arm", "/disarm": "disarm"}.get(self.path)
            if self.path == "/profile":
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 1024:
                        raise ValueError
                    profile = json.loads(self.rfile.read(size))
                    name, email = profile["name"].strip(), profile["email"].strip()
                    if not valid_profile(name, email):
                        raise ValueError
                    action = ("profile", name, email)
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.send_error(400)
                    return
            if action is None:
                self.send_error(404)
                return
            try:
                watch.actions.put_nowait(action)
            except Full:
                self.send_error(429)
                return
            self.reply(202, b"", "text/plain")

        def reply(self, code, data, content_type, headers=None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    port = int(os.environ.get("JATRE_DASHBOARD_PORT", "0"))
    bind = "0.0.0.0" if preview_origin and not os.environ.get("RENDER") else "127.0.0.1"
    server = ThreadingHTTPServer((bind, port), Handler)
    server.origin = f"http://127.0.0.1:{server.server_port}"
    server.allowed_origins = {server.origin}
    if preview_origin:
        server.allowed_origins.add(preview_origin)
    server.allowed_hosts = {urlsplit(origin).netloc for origin in server.allowed_origins}
    Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    if os.environ.get("RENDER"):
        name = os.environ.get("JATRE_RSVP_NAME", "").strip()
        email = os.environ.get("JATRE_RSVP_EMAIL", "").strip()
        phone = ""
    else:
        name = getpass("RSVP full name: ").strip()
        email = getpass("RSVP email address: ").strip()
        phone = getpass("RSVP phone (optional): ").strip()
    if not os.environ.get("RENDER") and (not valid_profile(name, email) or len(phone) > 40):
        raise SystemExit("Enter a valid full name and email address.")
    options = {"headless": False}
    if os.environ.get("RENDER"):
        options["args"] = ["--disable-gpu", "--renderer-process-limit=1", "--window-position=0,0", "--window-size=1024,720"]
    chromium = shutil.which("chromium") or shutil.which("google-chrome")
    if chromium:
        options["executable_path"] = chromium
    if os.environ.get("HTTPS_PROXY"):
        options["proxy"] = {"server": os.environ["HTTPS_PROXY"]}
    watch = Watch(None, name, email, phone, FOLDER)
    if os.environ.get("RENDER"):
        watch.pause("Start the festival browser from Owner controls.")
    server = serve(watch)
    print(f"Dashboard: {server.origin}  |  Press Ctrl+C to stop.", flush=True)
    try:
        with sync_playwright() as playwright:
            def launch():
                context = playwright.chromium.launch_persistent_context(str(FOLDER / ".browser-profile"), **options)
                try:
                    watch.attach_browser(context)
                    watch.dashboard.goto(server.origin, wait_until="domcontentloaded", timeout=5000)
                    watch.dashboard.bring_to_front()
                except (Error, OSError):
                    context.close()
                    raise
                watch.state["browserOpen"] = True
                print("Verification browser opened.", flush=True)

            if not os.environ.get("RENDER"):
                launch()
            try:
                watch.run(launch)
            finally:
                if watch.context is not None:
                    watch.context.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
