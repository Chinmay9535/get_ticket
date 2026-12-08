# Jatre Ticket Watch

Watch the December 13 Bengaluru Jatre finale listings and request four free RSVPs per performance when the official form opens. Checks run every 30 minutes.

## Run the watcher

Install Python 3.10 or newer. Open the launcher for Windows or macOS, or run `python3 Start.py` from this folder. The launcher installs Playwright and Chromium when needed. Enter the RSVP details when prompted. The dashboard starts in alerts-only mode.

When the festival requests verification, its tab comes forward. Complete the check on the festival page. The watcher resumes when the listings load and returns to the dashboard. Use **Arm four-person RSVP** to enable booking. Keep a single booking instance armed.

The dashboard binds to loopback by default. For private remote operation, use an authenticated host and a desktop session where you can interact with the watcher’s browser. Keep the browser and launcher running while monitoring.
