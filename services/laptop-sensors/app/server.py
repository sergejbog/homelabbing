"""Shows the sensor readings of my laptop, which sends them here itself.

The tailnet lets the laptop reach the Pi, not the other way round, so a program
on the laptop posts to /push every 10 seconds. Everything stays in memory:
after a restart the laptop sends the last month again. Standard library only.
README.md explains the parts.
"""

import collections
import datetime
import gzip
import json
import os
import pathlib
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = pathlib.Path(__file__).with_name("dashboard.html")
GLANCE = os.environ.get("GLANCE_ORIGIN", "https://glance.pi.sniperoo.app")
PORT = int(os.environ.get("PORT", "8080"))
MAX_ROWS = 31 * 1440  # one a minute
MAX_BODY = 4 * 1024 * 1024
MAX_TEXT = 20_000

HEADER = re.compile(r"time(,[a-z0-9_]+){1,80}")
ROW = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,[^\r\n]{0,2000}")
# What the laptop sends besides readings: health checks (JSON), the last
# warnings and the last daily summary.
TEXTS = ("checks", "alerts", "summary")


class Refused(Exception):
    """The message is not what the laptop sends."""


def is_json_object(text):
    try:
        return isinstance(json.loads(text), dict)
    except ValueError:
        return False


class Store:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.header = ""
        self.rows = collections.deque(maxlen=MAX_ROWS)
        self.live = {}
        self.seen = None
        self.texts = {}

    def push(self, message):
        if not isinstance(message, dict):
            raise Refused("not an object")
        header, rows, live = message.get("header", ""), message.get("rows", []), message.get("live")
        texts = {name: message[name] for name in TEXTS if message.get(name) is not None}
        if live is not None and not isinstance(live, dict):
            raise Refused("live is not an object")
        if not isinstance(rows, list) or not all(isinstance(r, str) and ROW.fullmatch(r) for r in rows):
            raise Refused("a row has the wrong form")
        if rows and not (isinstance(header, str) and HEADER.fullmatch(header)):
            raise Refused("the header has the wrong form")
        if not all(isinstance(t, str) and len(t) <= MAX_TEXT for t in texts.values()):
            raise Refused("a text is too long")
        if "checks" in texts and not is_json_object(texts["checks"]):
            raise Refused("checks is not JSON")
        with self.lock:
            if rows and header != self.header:
                # The laptop only ever adds columns at the end.
                if not header.startswith(self.header + ","):
                    self.rows.clear()
                self.header = header
            for row in rows:
                if not self.rows or row[:19] > self.rows[-1][:19]:
                    self.rows.append(row)
            if live:
                self.live, self.seen = live, self.clock()
            self.texts.update(texts)
            return {
                "last": self.rows[-1][:19] if self.rows else "",
                "need": [name for name in TEXTS if name not in self.texts],
            }

    def latest(self):
        with self.lock:
            return {**self.live, "age_s": round(self.clock() - self.seen)} if self.live else {}

    def csv(self, hours=0.0):
        with self.lock:
            header, rows = self.header, list(self.rows)
        if 0 < hours < 100_000:
            cut = (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
            rows = [row for row in rows if row[:19] >= cut]
        return "\n".join([header, *rows]) + "\n"

    def text(self, name, default=""):
        with self.lock:
            return self.texts.get(name, default)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30
    store = Store()

    def log_message(self, *_):
        pass

    def answer(self, status, body="", kind="text/plain", shared=False):
        data = body.encode()
        self.send_response(status)
        if len(data) > 2000 and "gzip" in self.headers.get("Accept-Encoding", ""):
            data = gzip.compress(data, 5)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        # Only Glance may show the page in a frame.
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; connect-src 'self'; img-src data:; style-src 'unsafe-inline'; "
            f"script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors {GLANCE}",
        )
        if shared:
            # Glance's widget reads these two from the browser.
            self.send_header("Access-Control-Allow-Origin", GLANCE)
            self.send_header("Vary", "Origin, Accept-Encoding")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/":
            self.answer(200, PAGE.read_text(encoding="utf-8"), "text/html")
        elif url.path == "/live":
            self.answer(200, json.dumps(self.store.latest()), "application/json", shared=True)
        elif url.path == "/checks":
            self.answer(200, self.store.text("checks", "{}"), "application/json", shared=True)
        elif url.path == "/log.csv":
            try:
                hours = float(urllib.parse.parse_qs(url.query).get("hours", ["0"])[0])
            except ValueError:
                hours = 0.0
            self.answer(200, self.store.csv(hours), "text/csv")
        elif url.path in ("/alerts", "/summary"):
            self.answer(200, self.store.text(url.path[1:]))
        elif url.path == "/health":
            # This service, not the laptop: a sleeping laptop is no alarm.
            self.answer(200, "ok")
        else:
            self.answer(404, "not found")

    do_HEAD = do_GET

    def do_POST(self):
        # Traefik lets only the laptop's tailnet address through to /push.
        size = self.headers.get("Content-Length", "")
        if not size.isdecimal() or int(size) > MAX_BODY:
            self.close_connection = True  # the body stays unread
            self.answer(413, "refused")
            return
        body = self.rfile.read(int(size))
        if self.path != "/push":
            self.answer(404, "not found")
            return
        try:
            reply = self.store.push(json.loads(body))
        except (Refused, ValueError) as error:
            self.answer(400, f"refused: {error}")
            return
        self.answer(200, json.dumps(reply), "application/json")


if __name__ == "__main__":
    server = ThreadingHTTPServer(("", PORT), Handler)
    server.daemon_threads = True
    print(f"listening on {PORT}", flush=True)
    server.serve_forever()
