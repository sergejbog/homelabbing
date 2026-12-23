"""python -m unittest discover -s services/koreader-updates/tests"""
import hashlib, io, json, os, pathlib, stat, sys, tempfile, threading, time, unittest, urllib.error, urllib.request, zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import updates as u

META = b'local _ = require("gettext")\nreturn { fullname = _("My Game"), version = "1.2.0" }\n'


def make_zip(files, link=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, body in files.items():
            info = zipfile.ZipInfo(name)
            if name == link:
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, body)
    return out.getvalue()


class FakeGitHub(BaseHTTPRequestHandler):
    routes, seen, other = {}, [], None

    def do_GET(self):
        FakeGitHub.seen.append((self.server.server_port, self.path, self.headers.get("Authorization")))
        code, body = FakeGitHub.routes.get(self.path, (404, b"{}"))
        self.send_response(code)
        if code == 302:
            self.send_header("Location", body.decode())
            body = b""
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        u.CONFIG, u.DATA = root / "config", root / "data"
        (u.CONFIG / "patches").mkdir(parents=True)
        u.DATA.mkdir()
        self.hub = HTTPServer(("127.0.0.1", 0), FakeGitHub)
        self.cdn = HTTPServer(("127.0.0.1", 0), FakeGitHub)
        for s in (self.hub, self.cdn):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        u.API, u.TOKEN = f"http://127.0.0.1:{self.hub.server_port}", "secret-token"
        FakeGitHub.routes, FakeGitHub.seen = {}, []

    def tearDown(self):
        for s in (self.hub, self.cdn):
            s.shutdown(); s.server_close()
        self.tmp.cleanup()

    def config(self, text):
        (u.CONFIG / "plugins.toml").write_text(text, "utf-8")

    def release(self, tag, blob, repo="me/game", asset_id=1, digest=None):
        r = FakeGitHub.routes
        r[f"/repos/{repo}/releases/latest"] = (200, json.dumps({"tag_name": tag, "body": "New things", "assets": [
            {"id": asset_id, "name": "game.koplugin.zip", "updated_at": tag, "digest": digest}]}).encode())
        r[f"/repos/{repo}/releases/assets/{asset_id}"] = (302, f"http://localhost:{self.cdn.server_port}/file{asset_id}".encode())
        r[f"/file{asset_id}"] = (200, blob)


class Checks(Base):
    def test_release_is_repacked_and_token_stays_home(self):
        blob = make_zip({"game.koplugin/main.lua": b"return {}", "game.koplugin/_meta.lua": META, "game.koplugin/.github/x.yml": b"x"})
        self.release("v1.2.0", blob, digest="sha256:" + hashlib.sha256(blob).hexdigest())
        self.config('[[plugin]]\nname="game"\nrepo="me/game"\nkeep=["certs"]\n')
        shelf = u.Shelf(); shelf.check()
        item = shelf.manifest["items"][0]
        self.assertEqual((item["title"], item["version"], item["keep"]), ("My Game", "1.2.0", ["certs"]))
        body = (u.DATA / item["file"]).read_bytes()
        self.assertEqual(hashlib.sha256(body).hexdigest(), item["sha256"])
        self.assertEqual(sorted(zipfile.ZipFile(io.BytesIO(body)).namelist()), ["game.koplugin/_meta.lua", "game.koplugin/main.lua"])
        auth = {(port == self.hub.server_port): a for port, _, a in FakeGitHub.seen}
        self.assertEqual(auth, {True: "Bearer secret-token", False: None})
        # unchanged: no second download, same id
        FakeGitHub.seen.clear(); shelf.check()
        self.assertEqual(len(FakeGitHub.seen), 1)
        self.assertEqual(shelf.manifest["items"][0]["sha256"], item["sha256"])

    def test_failure_keeps_the_last_good_version_and_new_one_replaces_it(self):
        files = {"game.koplugin/main.lua": b"return {}", "game.koplugin/_meta.lua": META}
        self.release("v1.2.0", make_zip(files))
        self.config('[[plugin]]\nname="game"\nrepo="me/game"\n')
        shelf = u.Shelf(); shelf.check()
        first = shelf.manifest["items"][0]
        self.release("v1.3.0", b"broken", asset_id=2); shelf.check()
        item = shelf.manifest["items"][0]
        self.assertEqual((item["file"], item["error"]), (first["file"], "the download is not a zip file"))
        self.assertTrue((u.DATA / first["file"]).is_file())
        self.release("v1.3.0", make_zip({**files, "game.koplugin/_meta.lua": META.replace(b"1.2.0", b"1.3.0")}), asset_id=3)
        shelf.check(); item = shelf.manifest["items"][0]
        self.assertEqual(item["version"], "1.3.0"); self.assertNotIn("error", item)
        self.assertFalse((u.DATA / first["file"]).exists())

    def test_a_changed_list_is_checked_at_once(self):
        files = {"game.koplugin/main.lua": b"return {}", "game.koplugin/_meta.lua": META}
        self.release("v1.2.0", make_zip(files))
        self.config('[[plugin]]\nname="game"\nrepo="me/game"\n')
        shelf = u.Shelf(); shelf.refresh(3600)
        FakeGitHub.seen.clear(); shelf.refresh(3600)
        self.assertEqual(FakeGitHub.seen, [])
        self.release("v2", make_zip({k.replace("game", "chess"): v for k, v in files.items()}), repo="me/chess", asset_id=9)
        self.config('[[plugin]]\nname="game"\nrepo="me/game"\n[[plugin]]\nname="chess"\nrepo="me/chess"\n')
        u.Shelf().refresh(3600)  # also after a restart
        shelf.refresh(3600)
        self.assertEqual([i["name"] for i in shelf.manifest["items"]], ["game", "chess"])
        # a mistake in the list: reported once, the old offers stay
        self.config("[[plugin]]\nname='../x'\n")
        with self.assertRaises(u.Problem):
            shelf.refresh(3600)
        FakeGitHub.seen.clear(); shelf.refresh(3600)
        self.assertEqual((len(shelf.manifest["items"]), FakeGitHub.seen), (2, []))

    def test_wrong_checksum_is_refused(self):
        self.release("v1", make_zip({"game.koplugin/main.lua": b"", "game.koplugin/_meta.lua": META}), digest="sha256:" + "0" * 64)
        self.config('[[plugin]]\nname="game"\nrepo="me/game"\n')
        shelf = u.Shelf(); shelf.check()
        self.assertIn("checksum", shelf.manifest["items"][0]["error"]); self.assertNotIn("file", shelf.manifest["items"][0])

    def test_private_branch_with_original(self):
        sha = "abcdef1234567890"
        FakeGitHub.routes["/repos/me/game/commits/main"] = (200, json.dumps({"sha": sha, "commit": {"message": "Sync"}}).encode())
        FakeGitHub.routes[f"/repos/me/game/zipball/{sha}"] = (200, make_zip({"me-game-abc/main.lua": b"return {}", "me-game-abc/_meta.lua": META, "me-game-abc/nyt.lua": b"x"}))
        FakeGitHub.routes["/repos/them/game/releases/latest"] = (200, b'{"tag_name": "v1.8.4", "assets": []}')
        self.config('[[plugin]]\nname="game"\nrepo="me/game"\nbranch="main"\noriginal="them/game"\n')
        shelf = u.Shelf(); shelf.check(); item = shelf.manifest["items"][0]
        self.assertEqual((item["version"], item["original"]["version"]), ("1.2.0 (abcdef1)", "v1.8.4"))
        self.assertIn("game.koplugin/nyt.lua", zipfile.ZipFile(u.DATA / item["file"]).namelist())

    def test_bad_zips(self):
        good = {"game.koplugin/main.lua": b"", "game.koplugin/_meta.lua": META}
        for files, link, text in (({**good, "../evil.lua": b""}, None, "unsafe"), ({**good, "game.koplugin/common": b"../x"}, "game.koplugin/common", "is a link"), ({"a.txt": b""}, None, "no KOReader plugin")):
            with self.assertRaisesRegex(u.Problem, text):
                u.plugin_files(u.files_in_zip(make_zip(files, link)), "game")

    def test_bad_config(self):
        for text in ('[[plugin]]\nname="../x"\nrepo="a/b"', '[[plugin]]\nname="x"\nrepo="a"', '[[plugin]]\nname="x"\nrepo="a/b"\nkeep=["../y"]', '[[patch]]\nfile="../2-x.lua"', '[[plugin]]\nname="x"\nrepo="a/b"\n[[plugin]]\nname="x"\nrepo="a/b"'):
            self.config(text)
            with self.assertRaises(u.Problem):
                u.load_config()

    def test_the_real_list_and_http(self):
        u.CONFIG = ROOT / "config"
        config = u.load_config()
        folder = u.check_plugin(next(e for e in config["plugin"] if "folder" in e), None)
        patch = u.check_patch(config["patch"][0])
        shelf = u.Shelf(); shelf.manifest = {"checked": int(time.time()), "config": u.fingerprint(u.CONFIG), "items": [{**folder, "checked": int(time.time())}, {**patch, "checked": 1}]}
        server = ThreadingHTTPServer(("127.0.0.1", 0), u.handler(shelf))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        def get(path):
            try:
                with urllib.request.urlopen(base + path) as r: return r.status, r.read()
            except urllib.error.HTTPError as e: return e.code, e.read()
        self.assertEqual(json.loads(get("/manifest.json")[1])["items"][0]["name"], "piupdates")
        self.assertEqual(hashlib.sha256(get("/files/" + patch["file"])[1]).hexdigest(), patch["sha256"])
        self.assertEqual([get(p)[0] for p in ("/", "/files/../manifest.json", "/files/nope-0000000000000000.zip", "/health")], [200, 404, 404, 503])
        shelf.manifest["items"][1]["checked"] = int(time.time())
        self.assertEqual(get("/health")[0], 200)
        server.shutdown(); server.server_close()


if __name__ == "__main__":
    unittest.main()
