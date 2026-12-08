# Jatre Ticket Watch

Watch the December 13 Bengaluru Jatre finale listings and request four free RSVPs per performance when the official form opens. Checks run every 30 minutes.

## Run the watcher

Install Python 3.10 or newer. Open the launcher for Windows or macOS, or run `python3 Start.py` from this folder. The launcher installs Playwright and Chromium when needed. Enter the RSVP details when prompted. The dashboard starts in alerts-only mode.

When the festival requests verification, its tab comes forward. Complete the check on the festival page. The watcher resumes when the listings load and returns to the dashboard. Use **Arm four-person RSVP** to enable booking. Keep a single booking instance armed.

The dashboard binds to loopback by default. For private remote operation, use an authenticated host and a desktop session where you can interact with the watcher’s browser. Keep the browser and launcher running while monitoring.

## Render Free

Use the Blueprint in `render.yaml`. Set the three prompted values in Render. Choose a unique dashboard password of 20 to 64 characters and use the username `watch` when signing in.

The dashboard and its verification browser are password protected. If verification is requested, open the verification browser from the dashboard and complete the check yourself. The control page and live browser are served by the same service.

Render can suspend the free service after 15 minutes without inbound activity. Its browser profile and booking records are temporary and can be lost on restart. Automatic RSVP starts disarmed after a restart. Check your confirmation emails before arming it again. The free service is suited to an interactive session where you can keep an eye on the dashboard.

## Public dashboard on Render Free

Run `python -u public_watcher.py` as a Python web service. It uses the standard library and reads only the festival's public listings. The public service exposes current registration status and a link to the official listing. Use the separate owner-authenticated watcher for verification and RSVP controls.
