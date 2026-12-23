"""Offers KOReader plugins and patches to the Kindle.

Reads /config/plugins.toml, fetches each plugin from GitHub (public or
private), repacks it into one clean zip and serves it with a checksum. The
Kindle's "Pi Updates" plugin reads /manifest.json and installs what its owner
taps. Standard library only. README.md explains the list and the first deploy.
"""

import datetime
import hashlib
import html
import io
import json
import os
import pathlib
import re
import stat
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONFIG = pathlib.Path(os.environ.get("CONFIG_DIR", "/config"))
DATA = pathlib.Path(os.environ.get("DATA_DIR", "/data"))
API = os.environ.get("GITHUB_API", "https://api.github.com")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
PORT = int(os.environ.get("PORT", "8080"))
CHECK_EVERY = 6 * 3600
# GitHub allows 60 requests an hour without a token.
FRESH_AFTER = 60 if TOKEN else 600
STALE_AFTER = 3 * 86400
MAX_DOWNLOAD = 60 * 1024 * 1024
MAX_UNPACKED = 150 * 1024 * 1024
MAX_FILES = 5000

NAME = re.compile(r"^[a-z0-9_]+$")
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
PATCH = re.compile(r"^\d+-[A-Za-z0-9_.-]+\.lua$")
VERSION = re.compile(r"""\bversion\s*=\s*(?:_\()?\s*["']([^"']+)["']""")
FULLNAME = re.compile(r"""\bfullname\s*=\s*(?:_\()?\s*["']([^"']+)["']""")
SERVED = re.compile(r"^/files/([a-z0-9_]+-[0-9a-f]{16}\.(?:zip|lua))$")


class Problem(Exception):
    """Something the owner can fix; its text is shown on the Kindle."""


def log(*parts):
    print(*parts, flush=True)


# ------------------------------------------------------------------- GitHub
def github(path, accept="application/vnd.github+json", limit=MAX_DOWNLOAD):
    url = path if path.startswith(API + "/") else API + path
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "koreader-updates"})
    if TOKEN:
        # "Unredirected": GitHub sends downloads to another host, which must
        # not get the token.
        request.add_unredirected_header("Authorization", "Bearer " + TOKEN)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read(limit + 1)
    except urllib.error.HTTPError as error:
        if error.code in (403, 429) and error.headers.get("x-ratelimit-remaining") == "0":
            raise Problem("GitHub's hourly limit is used up, try again later") from None
        if error.code == 401:
            raise Problem("GitHub refused the token (expired?)") from None
        if error.code == 404:
            raise Problem("not found on GitHub (private repository without access?)") from None
        raise Problem(f"GitHub answered {error.code}") from None
    except OSError as error:
        raise Problem(f"could not reach GitHub ({error.__class__.__name__})") from None
    if len(body) > limit:
        raise Problem("the download is too large")
    return body


def github_json(path):
    return json.loads(github(path))


def pick_asset(assets, wanted):
    zips = [a for a in assets if a["name"].lower().endswith(".zip")]
    if wanted:
        for asset in assets:
            if asset["name"] == wanted:
                return asset
        raise Problem(f"the release has no file {wanted}")
    named = [a for a in zips if "plugin" in a["name"].lower()]
    if len(named or zips) > 1:
        raise Problem("the release has several zips: set asset in plugins.toml")
    return (named or zips or [None])[0]


# --------------------------------------------------------------- repacking
def is_hidden(parts):
    return any(p.startswith(".") or p == "__MACOSX" for p in parts)


def files_in_zip(blob):
    try:
        archive = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile:
        raise Problem("the download is not a zip file") from None
    infos = [i for i in archive.infolist() if not i.is_dir()]
    if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_UNPACKED:
        raise Problem("the zip is too large")
    out = {}
    for info in infos:
        path = pathlib.PurePosixPath(info.filename.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts or ":" in info.filename:
            raise Problem("the zip has an unsafe path")
        if is_hidden(path.parts):
            continue
        if stat.S_ISLNK(info.external_attr >> 16):
            # A Kindle's storage has no links, and GitHub's own zips turn a
            # link into a tiny text file, which breaks the plugin.
            raise Problem(f"{path.name} is a link: publish a release with the real files")
        out[path] = archive.read(info)
    return out


def files_in_folder(folder):
    return {
        pathlib.PurePosixPath(p.relative_to(folder.parent).as_posix()): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and not is_hidden(p.relative_to(folder).parts)
    }


def plugin_files(files, name):
    """The plugin's own files, relative to its folder."""
    roots = {p.parent for p in files if p.name == "main.lua" and p.parent / "_meta.lua" in files}
    exact = [r for r in roots if r.name == f"{name}.koplugin"]
    chosen = exact if len(exact) == 1 else list(roots)
    if len(chosen) != 1:
        raise Problem("no KOReader plugin found in it" if not chosen else "several plugins found in it")
    return {p.relative_to(chosen[0]): body for p, body in files.items() if p.is_relative_to(chosen[0])}


def pack(files, name):
    """The same files always give the same zip, so its checksum is its id."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            info = zipfile.ZipInfo(f"{name}.koplugin/{path}", (2020, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, files[path])
    return buffer.getvalue()


# ----------------------------------------------------------------- sources
def from_release(entry):
    release = github_json(f"/repos/{entry['repo']}/releases/latest")
    asset = pick_asset(release.get("assets") or [], entry.get("asset"))
    key = f"{release['tag_name']}/{asset['id']}/{asset['updated_at']}" if asset else release["tag_name"]

    def download():
        if not asset:
            return files_in_zip(github(f"/repos/{entry['repo']}/zipball/{release['tag_name']}"))
        blob = github(f"/repos/{entry['repo']}/releases/assets/{asset['id']}", "application/octet-stream")
        digest = asset.get("digest") or ""
        if digest.startswith("sha256:") and digest[7:] != hashlib.sha256(blob).hexdigest():
            raise Problem("the download does not match GitHub's checksum")
        return files_in_zip(blob)

    return key, download, {"tag": release["tag_name"], "notes": (release.get("body") or "").strip()[:3000]}


def from_branch(entry):
    commit = github_json(f"/repos/{entry['repo']}/commits/{entry['branch']}")
    sha = commit["sha"]
    return (
        sha,
        lambda: files_in_zip(github(f"/repos/{entry['repo']}/zipball/{sha}")),
        {"commit": sha[:7], "notes": commit["commit"]["message"].strip()[:3000]},
    )


def from_folder(entry):
    folder = CONFIG / entry["folder"]
    if not folder.is_dir():
        raise Problem(f"folder {entry['folder']} is missing")
    files = files_in_folder(folder)
    key = hashlib.sha256(b"".join(str(p).encode() + b"\0" + b for p, b in files.items())).hexdigest()
    return key, lambda: files, {"notes": ""}


def check_plugin(entry, old):
    name = entry["name"]
    if "folder" in entry:
        key, download, extra = from_folder(entry)
    elif "branch" in entry:
        key, download, extra = from_branch(entry)
    else:
        key, download, extra = from_release(entry)
    if old and old.get("key") == key and (DATA / old["file"]).is_file():
        item = dict(old)
    else:
        files = plugin_files(download(), name)
        meta = files[pathlib.PurePosixPath("_meta.lua")].decode("utf-8", "replace")
        found, title = VERSION.search(meta), FULLNAME.search(meta)
        blob = pack(files, name)
        digest = hashlib.sha256(blob).hexdigest()
        file = f"{name}-{digest[:16]}.zip"
        write(DATA / file, blob)
        meta_version = found[1] if found else ""
        version = meta_version or extra.get("tag") or "?"
        if "commit" in extra:
            version = f"{version} ({extra['commit']})"
        item = {
            "kind": "plugin", "name": name, "key": key, "file": file, "sha256": digest, "size": len(blob),
            "version": version, "meta_version": meta_version, "title": title[1] if title else name,
            "notes": extra["notes"],
        }
        log(f"{name}: now offering {version}")
    item["title"] = entry.get("title", item["title"])
    item["keep"] = entry.get("keep", [])
    item.pop("original", None)
    if entry.get("original"):
        latest = github_json(f"/repos/{entry['original']}/releases/latest")
        item["original"] = {"repo": entry["original"], "version": latest["tag_name"]}
    return item


def check_patch(entry):
    path = CONFIG / "patches" / entry["file"]
    if not path.is_file():
        raise Problem(f"patches/{entry['file']} is missing")
    blob = path.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(blob).hexdigest()
    name = re.sub(r"[^a-z0-9_]", "_", entry["file"][:-4].lower())
    file = f"{name}-{digest[:16]}.lua"
    write(DATA / file, blob)
    return {
        "kind": "patch", "name": entry["file"], "file": file, "sha256": digest, "size": len(blob),
        "version": digest[:7], "title": entry.get("title", entry["file"]), "notes": entry.get("notes", ""), "keep": [],
    }


def write(path, blob):
    partial = path.with_name(path.name + ".part")
    partial.write_bytes(blob)
    partial.replace(path)


# ------------------------------------------------------------------ config
def load_config():
    config = tomllib.loads((CONFIG / "plugins.toml").read_text("utf-8"))
    seen = set()
    for entry in config.get("plugin", []):
        name = entry.get("name", "")
        if not NAME.match(name) or name in seen:
            raise Problem(f"plugins.toml: bad or repeated plugin name {name!r}")
        seen.add(name)
        if "folder" in entry:
            if entry["folder"] != f"{name}.koplugin":
                raise Problem(f"plugins.toml: {name}: folder must be {name}.koplugin")
        elif not REPO.match(entry.get("repo", "")):
            raise Problem(f"plugins.toml: {name}: repo must be owner/name")
        if entry.get("original") and not REPO.match(entry["original"]):
            raise Problem(f"plugins.toml: {name}: original must be owner/name")
        if entry.get("branch") and not re.fullmatch(r"[A-Za-z0-9_./-]+", entry["branch"]):
            raise Problem(f"plugins.toml: {name}: bad branch name")
        for keep in entry.get("keep", []):
            if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", keep):
                raise Problem(f"plugins.toml: {name}: keep takes names in the plugin's own folder")
    for entry in config.get("patch", []):
        if not PATCH.match(entry.get("file", "")):
            raise Problem("plugins.toml: a patch file is named like 2-name.lua")
    return config


def fingerprint(folder):
    """Changes when a file in the folder does, for example after a git pull."""
    found = [(str(p), p.stat().st_mtime_ns, p.stat().st_size)
             for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts]
    return hashlib.sha256(repr(found).encode()).hexdigest()


class Shelf:
    def __init__(self):
        self.lock = threading.Lock()
        self.manifest = {"checked": 0, "items": []}
        try:
            self.manifest = json.loads((DATA / "manifest.json").read_text("utf-8"))
        except (OSError, ValueError):
            pass

    def check(self):
        old = {(i["kind"], i["name"]): i for i in self.manifest["items"]}
        items = []
        # Noted first, so a list with a mistake in it is not tried every minute.
        self.manifest["config"] = fingerprint(CONFIG)
        config = load_config()
        todo = [("plugin", e["name"], e) for e in config.get("plugin", [])]
        todo += [("patch", e["file"], e) for e in config.get("patch", [])]
        for kind, name, entry in todo:
            before = old.get((kind, name))
            try:
                item = check_plugin(entry, before) if kind == "plugin" else check_patch(entry)
                item.pop("error", None)
                item["checked"] = int(time.time())
            except (Problem, KeyError, TypeError, ValueError) as error:
                text = str(error) if isinstance(error, Problem) else f"unexpected answer ({error!r})"
                log(f"{name}: {text}")
                # Keep offering the last good version.
                item = dict(before) if before else {"kind": kind, "name": name, "title": entry.get("title", name)}
                item["error"] = text
            items.append(item)
        manifest = {"checked": int(time.time()), "config": self.manifest["config"], "items": items}
        write(DATA / "manifest.json", json.dumps(manifest).encode())
        self.manifest = manifest
        wanted = {i.get("file") for i in items}
        for path in DATA.iterdir():
            if path.suffix in (".zip", ".lua", ".part") and path.name not in wanted:
                path.unlink(missing_ok=True)

    def refresh(self, older_than):
        """Checks when the last check is too old, or the list has changed."""
        with self.lock:
            if (time.time() - self.manifest["checked"] >= older_than
                    or self.manifest.get("config") != fingerprint(CONFIG)):
                self.check()

    def healthy(self):
        good = [i.get("checked", 0) for i in self.manifest["items"]]
        return bool(good) and time.time() - min(good) < STALE_AFTER

    def loop(self):
        program = pathlib.Path(__file__).parent
        started = fingerprint(program)
        while True:
            if fingerprint(program) != started:
                # A deploy leaves the container running when only this file
                # changed. Docker starts it again with the new one.
                log("the program changed, starting again")
                os._exit(0)
            try:
                self.refresh(CHECK_EVERY)
            except Exception as error:  # the next round may work
                log("check failed:", error)
            time.sleep(60)


# -------------------------------------------------------------------- http
def page(manifest):
    rows = "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            html.escape(i["title"]), html.escape(i.get("version", "-")),
            html.escape(i.get("error") or (f"original is at {i['original']['version']}" if i.get("original") else "")))
        for i in manifest["items"])
    when = datetime.datetime.fromtimestamp(manifest["checked"]).strftime("%d.%m.%Y %H:%M") if manifest["checked"] else "never"
    return (
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        "<title>Kindle updates</title><style>:root{color-scheme:light dark}body{font:16px system-ui;margin:2rem auto;"
        "max-width:44rem;padding:0 1rem}td,th{text-align:left;padding:.4rem 1rem .4rem 0}</style><h1>Kindle updates</h1>"
        f"<p>Last check: {when}. Install them on the Kindle: Tools, More tools, Pi Updates.</p>"
        f"<table><tr><th>Name</th><th>Version</th><th>Note</th></tr>{rows}</table>")


def handler(shelf):
    class Handler(BaseHTTPRequestHandler):
        server_version = "koreader-updates"
        sys_version = ""

        def reply(self, code, kind, body):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            path, _, query = self.path.partition("?")
            served = SERVED.match(path)
            if path == "/health":
                ok = shelf.healthy()
                self.reply(200 if ok else 503, "text/plain", b"ok" if ok else b"no good check for 3 days")
            elif path == "/manifest.json":
                if query == "fresh=1":
                    try:
                        shelf.refresh(FRESH_AFTER)
                    except Exception as error:
                        log("check failed:", error)
                self.reply(200, "application/json", json.dumps(shelf.manifest).encode())
            elif path == "/":
                try:
                    shelf.refresh(CHECK_EVERY)
                except Exception as error:
                    log("check failed:", error)
                self.reply(200, "text/html; charset=utf-8", page(shelf.manifest).encode())
            elif served and (DATA / served[1]).is_file():
                self.reply(200, "application/octet-stream", (DATA / served[1]).read_bytes())
            else:
                self.reply(404, "text/plain", b"not found")

        do_HEAD = do_GET

        def log_message(self, *args):
            if self.path != "/health":
                log(*args[1:3])

    return Handler


def main():
    try:
        load_config()
    except (Problem, tomllib.TOMLDecodeError) as error:
        sys.exit(str(error))
    shelf = Shelf()
    log("GitHub token:", "set" if TOKEN else "not set, public repositories only")
    threading.Thread(target=shelf.loop, daemon=True).start()
    ThreadingHTTPServer(("", PORT), handler(shelf)).serve_forever()


if __name__ == "__main__":
    main()
