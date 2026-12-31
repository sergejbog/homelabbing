"""Shows the short clips that a program on my PC makes, and passes on what I press.

The tailnet lets the PC reach the Pi, not the other way round. So the program on
the PC talks to /push every 10 seconds: it brings its status and the list of its
clips, and takes back the switch, the posts I asked for and the Claude sessions I stopped.
The PC does all the work and holds every key; this service can't post anything itself.
Standard library only. README.md explains the parts.
"""

import json
import os
import pathlib
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = pathlib.Path(__file__).with_name("page.html")
GLANCE = os.environ.get("GLANCE_ORIGIN", "https://glance.pi.sniperoo.app")
OWN = os.environ.get("OWN_ORIGIN", "https://clip-maker.pi.sniperoo.app")
DATA = pathlib.Path(os.environ.get("DATA_DIR", "/data"))
PORT = int(os.environ.get("PORT", "8080"))

MAX_BODY = 2 * 1024 * 1024
MAX_FILE = 60 * 1024 * 1024
MAX_CLIPS = 100
MAX_JOBS = 200
CHUNK = 64 * 1024

MODES = ("off", "hours", "nonstop")
FROM_GLANCE = ("/switch", "/stop")  # What Glance's widget may press.
PLATFORMS = ("tiktok", "instagram", "youtube")
NOWHERE = ["none"]  # "Don't post": the PC leaves out a clip that it would post by itself.
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
CLIP = re.compile(r"[a-z0-9][a-z0-9-]{0,99}")
FILE = re.compile(r"([a-z0-9][a-z0-9-]{0,99})\.(mp4|jpg)")
KINDS = {"mp4": "video/mp4", "jpg": "image/jpeg"}
LONGEST_TIMER = 7 * 86400
FARTHEST = 60 * 86400
STOP_FOR = 15 * 60  # Seconds a stop waits for the PC. Later it could hit a session that I started again.


class Refused(Exception):
    """The message has the wrong form, or asks for something that can't be."""


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def checked_switch(switch, now):
    """The switch, without anything in it that doesn't belong there."""
    if not isinstance(switch, dict) or switch.get("mode") not in MODES or not number(switch.get("changed")):
        raise Refused("the switch has the wrong form")
    hours, once = switch.get("hours"), switch.get("once")
    if hours is not None and not (
        isinstance(hours, list)
        and len(hours) == 2
        and hours[0] != hours[1]
        and all(isinstance(clock, str) and CLOCK.fullmatch(clock) for clock in hours)
    ):
        raise Refused("the hours have the wrong form")
    if once is not None:
        if not isinstance(once, dict) or not number(once.get("start")) or not number(once.get("end")):
            raise Refused("the timer has the wrong form")
        if not 0 < once["end"] - once["start"] <= LONGEST_TIMER or once["start"] > now + FARTHEST:
            raise Refused("a timer ends after it starts, runs 7 days at most and begins in the next 60 days")
        once = {"start": once["start"], "end": once["end"]}
    return {"mode": switch["mode"], "hours": hours, "once": once, "changed": switch["changed"]}


class Store:
    def __init__(self, folder, clock=time.time):
        self.folder, self.clock, self.lock = folder, clock, threading.Lock()
        self.files = folder / "files"
        self.files.mkdir(parents=True, exist_ok=True)
        self.path = folder / "state.json"
        kept = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.switch = kept.get("switch")
        self.jobs = kept.get("jobs", [])
        self.details, self.version = kept.get("details", {}), kept.get("version", "")
        self.status, self.seen, self.stops = {}, None, {}

    def save(self):
        new = self.path.with_suffix(".tmp")
        kept = {"switch": self.switch, "jobs": self.jobs, "details": self.details, "version": self.version}
        new.write_text(json.dumps(kept), encoding="utf-8")
        new.replace(self.path)

    def clips(self):
        return {clip["id"]: clip for clip in self.details.get("clips", [])}

    def helpers(self):
        """The Claude sessions that work on this now, by their id."""
        listed = self.status.get("helpers")
        return {one["id"]: one for one in listed if isinstance(one, dict) and isinstance(one.get("id"), str)} if isinstance(listed, list) else {}

    def missing(self):
        """Files of the listed clips that the PC still has to bring."""
        return [name for clip in self.clips() for name in (f"{clip}.jpg", f"{clip}.mp4") if not (self.files / name).exists()]

    # From the PC
    def push(self, message):
        if not isinstance(message, dict) or not isinstance(message.get("status", {}), dict):
            raise Refused("not what the PC sends")
        now = self.clock()
        switch = checked_switch(message.get("switch"), now)
        details, version, done = message.get("details"), message.get("version", ""), message.get("done", [])
        if not isinstance(version, str) or not isinstance(done, list):
            raise Refused("not what the PC sends")
        if details is not None:
            clips = details.get("clips") if isinstance(details, dict) else None
            if not isinstance(clips, list) or len(clips) > MAX_CLIPS:
                raise Refused("the list of clips has the wrong form")
            if not all(isinstance(c, dict) and isinstance(c.get("id"), str) and CLIP.fullmatch(c["id"]) for c in clips):
                raise Refused("a clip has the wrong form")
        with self.lock:
            before = (self.switch, len(self.jobs), self.version)
            if not self.switch or switch["changed"] > self.switch["changed"]:
                self.switch = switch
            self.status, self.seen = message.get("status", {}), now
            self.stops = {one: asked for one, asked in self.stops.items() if one in self.helpers() and now - asked < STOP_FOR}
            self.jobs = [job for job in self.jobs if job["id"] not in done]
            if details is not None:
                self.details, self.version = details, version
                self.tidy()
            if before != (self.switch, len(self.jobs), self.version):
                self.save()
            return {"switch": self.switch, "version": self.version, "need": self.missing(), "jobs": self.jobs, "stop": list(self.stops)}

    def tidy(self):
        known = self.clips()
        for path in self.files.iterdir():
            if path.name.split(".")[0] not in known:
                path.unlink(missing_ok=True)

    def put(self, name, stream, size):
        match = FILE.fullmatch(name)
        with self.lock:
            wanted = bool(match) and name in self.missing()
        if not wanted:
            raise Refused("nobody asked for this file")
        new = self.files / f"{name}.{secrets.token_hex(4)}.part"
        try:
            with new.open("wb") as out:
                left = size
                while left:
                    piece = stream.read(min(CHUNK, left))
                    if not piece:
                        raise Refused("the file ended early")
                    out.write(piece)
                    left -= len(piece)
            new.replace(self.files / name)
        finally:
            new.unlink(missing_ok=True)

    # From my browser
    def press(self, wanted):
        """Set the switch. The last change wins, so it must be newer than the one before."""
        now = self.clock()
        if not isinstance(wanted, dict):
            raise Refused("the switch has the wrong form")
        with self.lock:
            changed = max(now, self.switch["changed"] + 0.001) if self.switch else now
            switch = checked_switch({**wanted, "changed": changed}, now)
            if switch["once"] and switch["once"]["end"] <= now:
                raise Refused("that time is over")
            self.switch = switch
            self.save()
        return self.state()

    def stop(self, wanted):
        """Note a Claude session that shall end. The PC takes the note and stops it."""
        one = wanted.get("id") if isinstance(wanted, dict) else None
        with self.lock:
            if not isinstance(one, str) or one not in self.helpers():
                raise Refused("this session does not run any more")
            self.stops[one] = self.clock()
        return self.state()

    def publish(self, wanted):
        """Note which clips go where. The PC takes the notes and posts."""
        posts = wanted.get("posts") if isinstance(wanted, dict) else None
        platforms = wanted.get("platforms") if isinstance(wanted, dict) else None
        if not isinstance(posts, list) or not 0 < len(posts) <= MAX_CLIPS:
            raise Refused("choose at least one clip")
        if platforms != NOWHERE and (not isinstance(platforms, list) or not platforms or not all(p in PLATFORMS for p in platforms)):
            raise Refused("choose at least one platform")
        now, new = self.clock(), []
        with self.lock:
            known, ready = self.clips(), self.details.get("platforms", {})
            for platform in platforms:
                if platforms != NOWHERE and not (ready.get(platform) or {}).get("ready"):
                    raise Refused(f"{platform} is not connected")
            for post in posts:
                clip, at, text = (post.get(name) for name in ("clip", "at", "text")) if isinstance(post, dict) else (None, None, None)
                if not isinstance(clip, str) or clip not in known:
                    raise Refused("this clip is not on the list any more")
                if at is not None and not (number(at) and now < at <= now + FARTHEST):
                    raise Refused("that time is over or too far away")
                if text is not None and not (isinstance(text, str) and 0 < len(text.strip()) <= 2200):
                    raise Refused("the text is empty or too long")
                for platform in dict.fromkeys(platforms):
                    if any(job["clip"] == clip and job["platform"] == platform for job in [*self.jobs, *new]):
                        raise Refused("one of these is already on its way")
                    new.append({"id": secrets.token_hex(8), "clip": clip, "platform": platform, "at": at, "text": text, "asked": now})
            if len(self.jobs) + len(new) > MAX_JOBS:
                raise Refused("too many posts are waiting")
            self.jobs += new
            self.save()
        return self.all()

    def state(self):
        """For Glance: what the program does now, and the switch."""
        with self.lock:
            age = None if self.seen is None else round(self.clock() - self.seen)
            return {"switch": self.switch, "status": self.status, "age_s": age, "waiting": len(self.jobs), "stopping": list(self.stops)}

    def all(self):
        """For the page."""
        state = self.state()
        with self.lock:
            here = [clip for clip in self.clips() if (self.files / f"{clip}.mp4").exists()]
            jobs = [{name: job[name] for name in ("clip", "platform", "at", "asked")} for job in self.jobs]
            return {**state, "details": self.details, "here": here, "jobs": jobs}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60
    store = None

    def log_message(self, *_):
        pass

    def head(self, status, kind, size, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(size))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        # Only Glance may show the page in a frame.
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; connect-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'; "
            f"script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors {GLANCE}",
        )
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()

    def answer(self, status, body="", kind="text/plain", shared=False):
        data = (body if isinstance(body, str) else json.dumps(body)).encode()
        extra = [("Cache-Control", "no-store")]
        if shared:  # Glance's widget reads and sets the switch from the browser.
            extra += [
                ("Access-Control-Allow-Origin", GLANCE),
                ("Access-Control-Allow-Headers", "Content-Type"),
                ("Access-Control-Allow-Methods", "GET, POST"),
                ("Vary", "Origin"),
            ]
        self.head(status, f"{kind}; charset=utf-8", len(data), extra)
        if self.command != "HEAD":
            self.wfile.write(data)

    def give_file(self, name):
        """A video or its picture. Browsers ask for videos in ranges."""
        path = self.store.files / name
        try:
            stream = path.open("rb")
        except OSError:
            self.answer(404, "not found")
            return
        with stream:
            size = os.fstat(stream.fileno()).st_size
            begin, end, status, extra = 0, size - 1, 200, [("Accept-Ranges", "bytes"), ("Cache-Control", "private, max-age=86400")]
            asked = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if asked and (asked[1] or asked[2]):
                if asked[1]:
                    begin, end = int(asked[1]), min(int(asked[2] or end), end)
                else:
                    begin = max(0, size - int(asked[2]))
                if begin > end:
                    self.head(416, "text/plain", 0, [("Content-Range", f"bytes */{size}")])
                    return
                status = 206
                extra.append(("Content-Range", f"bytes {begin}-{end}/{size}"))
            self.head(status, KINDS[name.rsplit(".", 1)[1]], end - begin + 1, extra)
            if self.command == "HEAD":
                return
            stream.seek(begin)
            left = end - begin + 1
            while left and (piece := stream.read(min(CHUNK, left))):
                self.wfile.write(piece)
                left -= len(piece)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/":
            self.answer(200, PAGE.read_text(encoding="utf-8"), "text/html")
        elif path == "/state":
            self.answer(200, self.store.state(), "application/json", shared=True)
        elif path == "/all":
            self.answer(200, self.store.all(), "application/json")
        elif path.startswith("/files/") and FILE.fullmatch(path[7:]):
            self.give_file(path[7:])
        elif path == "/health":
            # This service, not the PC: a PC that is off is no alarm.
            self.answer(200, "ok")
        else:
            self.answer(404, "not found")

    do_HEAD = do_GET

    def do_OPTIONS(self):
        """The browser asks this before Glance's widget may press something."""
        self.answer(200 if self.path in FROM_GLANCE else 404, shared=self.path in FROM_GLANCE)

    def length(self, most):
        size = self.headers.get("Content-Length", "")
        if not size.isdecimal() or int(size) > most:
            self.close_connection = True  # the body stays unread
            self.answer(413, "refused")
            return None
        return int(size)

    def do_PUT(self):
        # Traefik lets only the PC's tailnet address through with PUT.
        size = self.length(MAX_FILE)
        if size is None:
            return
        try:
            if not self.path.startswith("/files/"):
                raise Refused("not found")
            self.store.put(self.path[7:], self.rfile, size)
        except Refused as error:
            self.close_connection = True
            self.answer(400, f"refused: {error}")
            return
        self.answer(200, "ok")

    def do_POST(self):
        # Traefik lets only the PC's tailnet address through to /push. The other
        # ones take presses from my own pages only: another website can't fake
        # the Origin that the browser sends.
        size = self.length(MAX_BODY)
        if size is None:
            return
        body = self.rfile.read(size)
        may = {"/push": None, "/publish": (OWN,)} | dict.fromkeys(FROM_GLANCE, (OWN, GLANCE))
        shared = self.path in FROM_GLANCE
        if self.path not in may:
            self.answer(404, "not found")
            return
        origins = may[self.path]
        if origins and self.headers.get("Origin") not in origins:
            self.answer(403, "not from this page")
            return
        try:
            wanted = json.loads(body)
            press = {"/push": self.store.push, "/switch": self.store.press, "/stop": self.store.stop, "/publish": self.store.publish}
            reply = press[self.path](wanted)
        except Refused as error:
            self.answer(400, str(error), shared=shared)
            return
        except ValueError:
            self.answer(400, "not JSON", shared=shared)
            return
        self.answer(200, reply, "application/json", shared=shared)


if __name__ == "__main__":
    Handler.store = Store(DATA)
    server = ThreadingHTTPServer(("", PORT), Handler)
    server.daemon_threads = True
    print(f"listening on {PORT}", flush=True)
    server.serve_forever()
