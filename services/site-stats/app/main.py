"""Collects search and visitor numbers of all sites, and the views of short video
clips, into one SQLite file.

Runs every six hours and at the start. Grafana reads the file; this program
answers /health and gives out a copy of the file at /site-stats.db. Standard
library only. README.md explains the setup.
"""

import datetime
import gzip
import hashlib
import os
import pathlib
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import bing
import clips
import cloudflare
import google
import sitemap
from net import Problem, secret
from store import Store

DATABASE = pathlib.Path(os.environ.get("DATA_DIR", "/data")) / "site-stats.db"
PORT = int(os.environ.get("PORT", "8080"))
HOURS = (0, 6, 12, 18)  # local time, away from the backup at 04:00
QUIET = range(3, 5)  # the backup copies the file then, so nothing may write
STALE_AFTER = 2 * 86400
COPYING = threading.Lock()  # one copy at a time, because each is in memory as a whole


def log(*parts):
    print(datetime.datetime.now().strftime("%H:%M:%S"), *parts, flush=True)


class Run:
    def __init__(self, store):
        self.store = store

    def step(self, source, site, job, *arguments):
        """One source for one site. A failure is written down and the rest goes on."""
        started = time.monotonic()
        try:
            answer = job(*arguments)
        except Problem as problem:
            error = str(problem)
        except Exception as problem:  # a changed answer must not stop the other sources
            error = f"unexpected {problem.__class__.__name__}: {problem}"[:300]
        else:
            self.store.report(source, site)
            log(source, site, f"ok, {time.monotonic() - started:.0f} s")
            return answer
        self.store.report(source, site, error)
        log(source, site, "failed:", error)
        return None

    def everything(self):
        self.clips()  # first, because it takes seconds and the sites take minutes
        self.websites()

    def clips(self):
        address, token, key = secret("CLIPS_URL"), secret("CLIPS_TOKEN"), secret("YOUTUBE_API_KEY")
        if not address or not token:
            log("Clips have no address or token, skipped")
            return
        self.step("clips", "", clips.collect, self.store, address, token)
        if key:
            self.step("clips on youtube", "", clips.youtube, self.store, key)
        self.step("clip days", "", clips.fill, self.store)

    def websites(self):
        store = self.store
        login = secret("GOOGLE_SERVICE_ACCOUNT")
        key, token = secret("BING_API_KEY"), secret("CLOUDFLARE_API_TOKEN")
        for name, value in (("Google", login), ("Bing", key), ("Cloudflare", token)):
            if not value:
                log(name, "has no secret, skipped")
        account = self.step("google login", "", google.connect, login) if login else None
        in_google = self.step("google sites", "", google.properties, account) if account else None
        in_bing = self.step("bing sites", "", bing.properties, key) if key else None
        for site, name in (in_google or {}).items():
            store.add_site(site, google=name)
        for site, name in (in_bing or {}).items():
            store.add_site(site, bing=name)

        cloud = cloudflare.Cloudflare(token) if token else None
        zones = (self.step("cloudflare zones", "", cloud.zones) if cloud else None) or []
        sites = [row["site"] for row in store.rows("SELECT site FROM sites ORDER BY site")]
        placed = {site: zone for site in sites if (zone := cloudflare.zone_for(site, zones))}
        for site, zone in placed.items():
            store.add_site(site, zone=zone["name"])

        # Quick ones first: the pages have to be known before Google is asked about them.
        self.step("google updates", "", google.updates, store)
        for site in sites:
            self.step("sitemap", site, sitemap.collect, store, site)
        if placed:
            accounts = sorted({zone["account"] for zone in placed.values()})
            self.step("visits", "", cloudflare.visitors, store, cloud, accounts, set(placed))
            self.step("events", "", cloudflare.events, store, cloud, accounts, set(placed))
        for site, zone in placed.items():
            self.step("crawlers", site, cloudflare.crawls, store, cloud, site, zone)
        for site, name in (in_bing or {}).items():
            self.step("bing", site, bing.collect, store, key, site, name)
        for site, name in (in_google or {}).items():
            self.step("google", site, google.collect, store, account, site, name)
        store.fill_days()
        for site, name in (in_google or {}).items():
            self.step("google index", site, google.inspect, store, account, site, name)
        for site in sites if account else ():  # the speed test needs no property
            self.step("page speed", site, google.test_pages, store, account, site)


def collect():
    store = Store(DATABASE)
    try:
        Run(store).everything()
    finally:
        store.close()


def next_run(moment):
    """The next of HOURS, twenty minutes past."""
    for days in (0, 1):
        for hour in HOURS:
            at = (moment + datetime.timedelta(days=days)).replace(hour=hour, minute=20, second=0, microsecond=0)
            if at > moment:
                return at


def late():
    """The sources that haven't worked for two days. They are named without the site,
    because this answer ends up in notifications."""
    store = Store(DATABASE)
    try:
        limit = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - STALE_AFTER))
        # A source that never worked counts from its first try. A site that was
        # taken away isn't tried any more, so it doesn't count.
        rows = store.rows(
            """SELECT DISTINCT source FROM sources
               WHERE COALESCE(worked, added) < ?1 AND tried >= ?1 AND error IS NOT NULL ORDER BY source""",
            limit,
        )
        return [row["source"] for row in rows]
    finally:
        store.close()


def takes_gzip(header):
    """Whether an Accept-Encoding header allows gzip. "gzip;q=0" forbids it."""
    for part in header.lower().split(","):
        name, _, weight = part.partition(";")
        if name.strip() == "gzip":
            return weight.replace(" ", "") not in ("q=0", "q=0.0", "q=0.00", "q=0.000")
    return False


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.health()
        elif self.path == "/site-stats.db":
            self.database()
        else:
            self.send_error(404)

    def database(self):
        zipped = takes_gzip(self.headers.get("Accept-Encoding", ""))
        asked = [tag.strip().removeprefix("W/") for tag in self.headers.get("If-None-Match", "").split(",")]
        with COPYING:
            store = Store(DATABASE)
            try:
                body = store.copy()
            finally:
                store.close()
            # The zipped answer is other bytes, so it needs a tag of its own.
            tag = f'"{hashlib.sha256(body).hexdigest()}{"-gzip" if zipped else ""}"'
            known = tag in asked or "*" in asked
            if zipped and not known:
                body = gzip.compress(body, compresslevel=6, mtime=0)
        self.send_response(304 if known else 200)
        self.send_header("ETag", tag)
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Cache-Control", "no-cache")  # may be kept, but ask first
        if not known:
            self.send_header("Content-Type", "application/vnd.sqlite3")
            self.send_header("Content-Length", str(len(body)))
            if zipped:
                self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        if not known:
            self.wfile.write(body)

    def health(self):
        behind = late()
        body = ("late: " + ", ".join(behind) if behind else "ok").encode()
        self.send_response(503 if behind else 200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *arguments):
        pass


def main():
    store = Store(DATABASE)
    store.create()  # also before the first run: Grafana needs the tables
    store.close()
    if "--once" in sys.argv:
        collect()
        return
    threading.Thread(target=ThreadingHTTPServer(("", PORT), Handler).serve_forever, daemon=True).start()
    while True:
        while datetime.datetime.now().hour in QUIET:
            time.sleep(300)
        try:
            collect()
        except Exception as problem:
            log("the run stopped:", problem.__class__.__name__, problem)
        at = next_run(datetime.datetime.now())
        log("next run at", at.strftime("%H:%M"))
        # Short naps, so a clock change or a sleeping host can't delay it by hours.
        while datetime.datetime.now() < at:
            time.sleep(60)


if __name__ == "__main__":
    main()
