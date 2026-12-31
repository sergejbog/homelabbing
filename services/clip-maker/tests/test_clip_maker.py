"""python -m unittest discover -s services/clip-maker/tests"""

import http.client
import io
import json
import pathlib
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import server

CLIP = "2027-01-01-0700-a-clip"
DETAILS = {"clips": [{"id": CLIP}], "platforms": {"tiktok": {"ready": True}, "instagram": {"ready": True}, "youtube": {"ready": False}}}


def switch(mode="off", changed=50.0, hours=None, once=None):
    return {"mode": mode, "hours": hours, "once": once, "changed": changed}


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.now = pathlib.Path(folder.name), 100.0
        self.store = self.new_store()

    def new_store(self):
        return server.Store(self.folder, clock=lambda: self.now)

    def bring(self, **more):
        return self.store.push({"switch": switch(), "status": {"text": "Works"}, "version": "1", "details": DETAILS, **more})


class StoreTest(Case):
    def test_the_last_change_of_the_switch_wins(self):
        self.assertEqual(self.bring()["switch"]["mode"], "off")
        self.store.press({"mode": "nonstop"})
        self.assertEqual(self.bring()["switch"], switch("nonstop", 100.0))
        self.assertEqual(self.bring(switch=switch("hours", 200.0, ["05:00", "09:30"]))["switch"]["hours"], ["05:00", "09:30"])
        # The PC's clock is ahead: a press still counts.
        self.assertGreater(self.store.press({"mode": "off"})["switch"]["changed"], 200.0)

    def test_wrong_switches(self):
        for wrong in (
            {"mode": "on"},
            {"mode": "hours", "hours": ["3:00", "12:00"]},
            {"mode": "hours", "hours": ["03:00", "03:00"]},
            {"mode": "off", "once": {"start": 200, "end": 150}},
            {"mode": "off", "once": {"start": 200, "end": 200 + 8 * 86400}},
            {"mode": "off", "once": {"start": 10, "end": 20}},
            {"mode": "off", "once": {"start": None, "end": 20}},
            [],
        ):
            with self.assertRaises(server.Refused, msg=wrong):
                self.store.press(wrong)
        self.assertEqual(self.store.press({"mode": "off", "once": {"start": 90, "end": 200}})["switch"]["once"], {"start": 90, "end": 200})

    def test_only_files_it_asked_for(self):
        self.assertEqual(self.bring()["need"], [f"{CLIP}.jpg", f"{CLIP}.mp4"])
        for name in ("other.mp4", "../state.json", f"{CLIP}.exe", ""):
            with self.assertRaises(server.Refused):
                self.store.put(name, io.BytesIO(b"x"), 1)
        with self.assertRaises(server.Refused):  # Cut off on the way.
            self.store.put(f"{CLIP}.mp4", io.BytesIO(b"x"), 2)
        self.store.put(f"{CLIP}.mp4", io.BytesIO(b"xy"), 2)
        self.assertEqual(self.bring()["need"], [f"{CLIP}.jpg"])
        self.assertEqual([path.name for path in self.store.files.iterdir()], [f"{CLIP}.mp4"])
        self.store.push({"switch": switch(), "version": "2", "details": {"clips": []}})
        self.assertEqual(list(self.store.files.iterdir()), [])

    def test_a_press_waits_for_the_pc_and_survives_a_restart(self):
        self.bring()
        wish = {"posts": [{"clip": CLIP, "at": None, "text": "Hi"}], "platforms": ["tiktok", "instagram"]}
        self.assertEqual(len(self.store.publish(wish)["jobs"]), 2)
        with self.assertRaises(server.Refused):  # A double click.
            self.store.publish(wish)
        self.store = self.new_store()
        jobs = self.bring()["jobs"]
        self.assertEqual([(job["clip"], job["platform"], job["text"]) for job in jobs], [(CLIP, "tiktok", "Hi"), (CLIP, "instagram", "Hi")])
        self.assertEqual([job["platform"] for job in self.bring(done=[jobs[0]["id"]])["jobs"]], ["instagram"])

    def test_a_clip_that_goes_out_by_itself_can_be_stopped(self):
        self.bring()
        wish = {"posts": [{"clip": CLIP, "at": None, "text": None}], "platforms": ["none"]}
        self.assertEqual([(job["clip"], job["platform"]) for job in self.store.publish(wish)["jobs"]], [(CLIP, "none")])
        with self.assertRaises(server.Refused):  # Stopping is no platform beside others.
            self.store.publish({**wish, "platforms": ["none", "tiktok"]})

    def test_a_claude_session_is_stopped_by_the_pc(self):
        runs = {"status": {"helpers": [{"id": "a1", "name": "Builds"}, "x", {}]}}
        self.assertEqual(self.bring(**runs)["stop"], [])
        self.assertEqual(self.store.stop({"id": "a1"})["stopping"], ["a1"])
        self.assertEqual(self.bring(**runs)["stop"], ["a1"])  # Until the PC says it is gone.
        self.assertEqual(self.bring(status={})["stop"], [])
        self.assertEqual(self.bring(**runs)["stop"], [])  # Started again: the old press is over.
        self.store.stop({"id": "a1"})
        self.now += server.STOP_FOR
        self.assertEqual(self.bring(**runs)["stop"], [])
        for wrong in ({"id": "b2"}, {"id": None}, {"id": ["a1"]}, {}, "a1"):
            with self.subTest(wrong), self.assertRaises(server.Refused):
                self.store.stop(wrong)

    def test_wrong_presses(self):
        self.bring()
        good = {"clip": CLIP, "at": None, "text": None}
        for posts, platforms in (
            ([], ["tiktok"]),
            ([good], []),
            ([good], ["youtube"]),  # Not connected.
            ([good], ["mail"]),
            ([good | {"clip": "gone"}], ["tiktok"]),
            ([good | {"at": 99}], ["tiktok"]),
            ([good | {"at": "x"}], ["tiktok"]),
            ([good | {"text": " "}], ["tiktok"]),
            ([good, good], ["tiktok"]),
            (["x"], ["tiktok"]),
        ):
            with self.assertRaises(server.Refused, msg=(posts, platforms)):
                self.store.publish({"posts": posts, "platforms": platforms})
        self.assertEqual(self.store.jobs, [])


class WebTest(Case):
    def setUp(self):
        super().setUp()
        self.bring()
        self.store.put(f"{CLIP}.mp4", io.BytesIO(b"0123456789"), 10)
        server.Handler.store = self.store
        web = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        self.port = web.server_port

    def ask(self, method, path, body=None, **headers):
        line = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(line.close)
        line.request(method, path, json.dumps(body) if isinstance(body, dict) else body, headers)
        reply = line.getresponse()
        return reply.status, reply.read(), reply.headers

    def test_video_in_ranges(self):
        path = f"/files/{CLIP}.mp4"
        self.assertEqual(self.ask("GET", path)[:2], (200, b"0123456789"))
        for asked, got, where in (("bytes=2-4", b"234", "2-4"), ("bytes=7-", b"789", "7-9"), ("bytes=-3", b"789", "7-9"), ("bytes=5-99", b"56789", "5-9")):
            status, body, headers = self.ask("GET", path, Range=asked)
            self.assertEqual((status, body, headers["Content-Range"]), (206, got, f"bytes {where}/10"))
        self.assertEqual(self.ask("GET", path, Range="bytes=10-")[0], 416)
        self.assertEqual(self.ask("HEAD", path)[1:2], (b"",))
        for wrong in ("/files/../state.json", "/files/state.json", "/files/nothing.mp4", "/state.json"):
            self.assertEqual(self.ask("GET", wrong)[0], 404)

    def test_only_my_own_pages_may_press(self):
        press = {"mode": "nonstop"}
        for origin, status in ((None, 403), ("https://evil.test", 403), ("null", 403), (server.GLANCE, 200), (server.OWN, 200)):
            self.assertEqual(self.ask("POST", "/switch", press, **({"Origin": origin} if origin else {}))[0], status)
        wish = {"posts": [{"clip": CLIP, "at": None, "text": None}], "platforms": ["tiktok"]}
        self.assertEqual(self.ask("POST", "/publish", wish, Origin=server.GLANCE)[0], 403)
        self.assertEqual(self.ask("POST", "/publish", wish, Origin=server.OWN)[0], 200)
        self.bring(status={"helpers": [{"id": "a1"}]})
        for origin, status in (("https://evil.test", 403), (server.GLANCE, 200)):
            self.assertEqual(self.ask("POST", "/stop", {"id": "a1"}, Origin=origin)[0], status)
        self.assertEqual(self.ask("POST", "/stop", {"id": "b2"}, Origin=server.GLANCE)[0], 400)
        for path in ("/switch", "/stop"):
            status, _, headers = self.ask("OPTIONS", path)
            self.assertEqual((status, headers["Access-Control-Allow-Origin"]), (200, server.GLANCE))
        self.assertIsNone(self.ask("GET", "/all")[2]["Access-Control-Allow-Origin"])

    def test_pages_and_mistakes(self):
        status, body, headers = self.ask("GET", "/")
        self.assertIn(b"<title>Clip maker</title>", body)
        self.assertIn(f"frame-ancestors {server.GLANCE}", headers["Content-Security-Policy"])
        self.assertEqual(json.loads(self.ask("GET", "/state")[1])["status"], {"text": "Works"})
        self.assertEqual(json.loads(self.ask("GET", "/all")[1])["here"], [CLIP])
        self.assertEqual(self.ask("GET", "/health")[1], b"ok")
        self.assertEqual(self.ask("POST", "/push", "{")[0], 400)
        self.assertEqual(self.ask("POST", "/push", {"switch": {}})[0], 400)
        self.assertEqual(self.ask("POST", "/other", {})[0], 404)
        self.assertEqual(self.ask("PUT", f"/files/{CLIP}.jpg", b"j")[0], 200)
        self.assertEqual(self.ask("PUT", "/files/other.jpg", b"j")[0], 400)
        self.assertEqual(self.ask("PUT", f"/files/{CLIP}.jpg", b"", **{"Content-Length": str(server.MAX_FILE + 1)})[0], 413)


if __name__ == "__main__":
    unittest.main()
