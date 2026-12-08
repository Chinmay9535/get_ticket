#!/usr/bin/env python3
"""Watch the public Bengaluru Jatre listing for the two Grand Finale performances."""

from datetime import datetime
import json
import re
from urllib.parse import urlsplit

LISTING = "https://bengalurujatre.in/events?q=Grand+Finale+Jatre+Concert"
EVENTS = {
    "sanjit-hedge-live-1796615722944": "Sanjith Hegde",
    "sunidhi-chauhan-live-1796616231116": "Sunidhi Chauhan",
}
EVENT_PATHS = {artist: slug for slug, artist in EVENTS.items()}
EVENT_TITLES = {"Sanjith Hegde": "Sanjith Hedge Live!", "Sunidhi Chauhan": "Sunidhi Chauhan Live!"}
TICKETS = 4
END = datetime.fromisoformat("2026-12-13T21:00:00+05:30")
INTERVAL = 30 * 60
JSON = json.JSONDecoder()
BOOKING = re.compile(r"^(?:rsvp(?: now)?|(?:book|buy)(?: tickets?| now){1,2}|(?:register|registration)(?: now| here| open| for .+)?|get (?:tickets?|passes?)(?: now)?)$", re.I)
CLOSED = re.compile(r"sold out|closed|coming soon|fully booked|waitlist|not open", re.I)


def read_listings(html):
    found = {}
    for match in re.finditer(r"self\.__next_f\.push\((\[.*?)\)</script>", html, re.S):
        chunk = json.loads(match[1])
        if len(chunk) < 2 or not isinstance(chunk[1], str):
            continue
        for event_id, artist in EVENTS.items():
            marker = '{"id":"' + event_id + '"'
            offset = chunk[1].find(marker)
            if offset < 0:
                continue
            data, _ = JSON.raw_decode(chunk[1][offset:])
            label = data.get("ctaLabel") or ""
            rsvp_enabled = data.get("rsvpEnabled")
            if not isinstance(rsvp_enabled, bool):
                continue
            closed = CLOSED.search(label)
            booking_link = BOOKING.fullmatch(label.strip()) and data.get("ctaHref")
            status = "open" if not closed and (rsvp_enabled or booking_link) else "waiting"
            found[artist] = {"status": status, "action": label,
                             "officialFreeRsvp": status == "open" and rsvp_enabled and data.get("isFree") is True}
    return {
        artist: found.get(artist, {"status": "unknown", "action": ""})
        for artist in EVENTS.values()
    }


class Booking:
    def __init__(self, name, email, phone, journal, open_page, navigate, observe_response, party_size=TICKETS):
        self.name = name
        self.email = email
        self.phone = phone
        self.party_size = party_size
        self.open_page = open_page
        self.navigate = navigate
        self.observe_response = observe_response
        self.journal = journal
        journal.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.statuses = {}

    def status(self):
        statuses = self.statuses.copy()
        for artist, slug in EVENT_PATHS.items():
            try:
                statuses[artist] = (self.journal / slug).read_text().strip()
            except FileNotFoundError:
                pass
        return statuses

    def check(self, events, may_book):
        if not may_book():
            return
        for artist, details in events.items():
            if not may_book() or details["status"] != "open":
                continue
            slug = EVENT_PATHS[artist]
            if (self.journal / slug).exists():
                continue
            if not details.get("officialFreeRsvp"):
                self.statuses[artist] = "A different booking flow needs your attention."
                continue
            self.statuses[artist] = "Checking the official four-person RSVP form…"
            self.book(artist, slug, may_book)

    def book(self, artist, slug, may_book):
        from playwright.sync_api import Error, TimeoutError

        attempt = self.journal / slug
        reviewing = "Submission started. Check your email or the official site for confirmation."
        form_path = "/events/" + slug
        url = "https://bengalurujatre.in" + form_path
        receipt_path = "/api/public/events/" + slug + "/rsvps"

        def official_url(address, path):
            parsed = urlsplit(address)
            return (parsed.scheme == "https" and parsed.netloc in ("bengalurujatre.in", "www.bengalurujatre.in")
                    and parsed.path == path)

        def booking_response(response):
            return official_url(response.url, receipt_path) and response.request.method == "POST"

        def record_result(message):
            updated = attempt.with_suffix(".tmp")
            updated.write_text(message)
            updated.replace(attempt)

        try:
            with self.open_page() as page:
                page.set_default_timeout(6500)
                response = self.navigate(page, url)
                titles = re.compile("^(" + "|".join(map(re.escape, (EVENT_TITLES[artist], artist + " Live!"))) + ")$", re.I)
                if (not response or not response.ok or not may_book() or not official_url(page.url, form_path)
                        or not page.get_by_role("heading", name=titles).count()):
                    self.statuses[artist] = "The concert’s native RSVP page is unavailable. Open the official listing."
                    return
                form = page.locator("form.event-rsvp-form")
                if form.count() != 1:
                    self.statuses[artist] = "The concert’s RSVP form is unavailable. Open the official listing."
                    return
                name = form.get_by_placeholder("Enter your name", exact=True)
                email = form.get_by_placeholder("Enter your email", exact=True)
                phone = form.get_by_placeholder("Enter your phone number", exact=True)
                quantity = form.get_by_role("combobox")
                submit = form.get_by_role("button", name=re.compile(r"^confirm rsvp$", re.I))
                if form.locator("[required]").count() != 3 or any(
                    locator.count() != 1 for locator in (name, email, phone, quantity, submit)
                ):
                    self.statuses[artist] = "The RSVP form changed. Open the official listing to finish."
                    return
                requested = str(self.party_size)
                if not quantity.locator("option").filter(has_text=re.compile(f"^{requested}$")).count():
                    self.statuses[artist] = f"The form does not offer {requested} attendees. No RSVP was submitted."
                    return
                name.fill(self.name)
                email.fill(self.email)
                if self.phone:
                    phone.fill(self.phone)
                quantity.select_option(label=requested)
                if quantity.locator("option:checked").inner_text().strip() != requested or not form.evaluate("(form) => form.checkValidity()"):
                    self.statuses[artist] = "The form did not accept the RSVP details. Open the official listing."
                    return
                submit.click(trial=True)
                if not may_book():
                    return
                with attempt.open("x") as journal:
                    journal.write(reviewing)
                try:
                    with page.expect_response(booking_response, timeout=15000) as receipt:
                        submit.click()
                    response = receipt.value
                except TimeoutError:
                    response = None
                self.observe_response(response)
                if response is not None and 400 <= response.status < 500:
                    record_result("The official site declined the submission. Check the event listing.")
                    return
                if response is None or response.status != 201:
                    confirmation = page.locator(".event-rsvp-confirmation").get_by_text(
                        "Your RSVP has been confirmed for this event.", exact=True
                    )
                    confirmation.wait_for(state="visible", timeout=5000)
                record_result(f"RSVP confirmed on the official site for {requested} attendee(s).")
        except (Error, OSError):
            if not attempt.exists():
                self.statuses[artist] = "Could not safely complete the official form. Open the official listing."
