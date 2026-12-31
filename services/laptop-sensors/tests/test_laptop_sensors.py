"""python -m unittest discover -s services/laptop-sensors/tests"""

import datetime
import gzip
import http.client
import json
import pathlib
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import server

HEADER = "time,cpu_c_avg,top_process"


def row(minutes_ago, value="60,Code"):
    at = datetime.datetime.now() - datetime.timedelta(minutes=minutes_ago)
    return f"{at:%Y-%m-%d %H:%M:%S},{value}"


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.store = server.Store(clock=lambda: self.now)

    def test_rows_are_kept_once_and_in_order(self):
        rows = [row(3), row(2), row(1)]
        self.assertEqual(self.store.push({"live": {"cpu_c": 60}})["last"], "")
        self.assertEqual(self.store.push({"header": HEADER, "rows": rows[:2]})["last"], rows[1][:19])
        self.assertEqual(self.store.push({"header": HEADER, "rows": rows})["last"], rows[2][:19])
        self.assertEqual(self.store.csv().splitlines(), [HEADER, *rows])

    def test_hours(self):
        old, new = row(180), row(5)
        self.store.push({"header": HEADER, "rows": [old, new]})
        self.assertEqual(self.store.csv(1).splitlines(), [HEADER, new])
        self.assertEqual(self.store.csv(4).splitlines(), [HEADER, old, new])

    def test_new_column_keeps_old_rows_other_header_does_not(self):
        self.store.push({"header": HEADER, "rows": [row(3)]})
        self.store.push({"header": HEADER + ",fan_rpm", "rows": [row(2, "60,Code,3000")]})
        self.assertEqual(len(self.store.rows), 2)
        self.store.push({"header": "time,other", "rows": [row(1, "1")]})
        self.assertEqual(len(self.store.rows), 1)

    def test_oldest_rows_go_first(self):
        self.store.rows = server.collections.deque(maxlen=2)
        self.store.push({"header": HEADER, "rows": [row(3), row(2), row(1)]})
        self.assertEqual(len(self.store.rows), 2)

    def test_age_grows_while_the_laptop_sleeps(self):
        self.assertEqual(self.store.latest(), {})
        self.store.push({"live": {"cpu_c": 60}})
        self.now += 300
        self.assertEqual(self.store.latest(), {"cpu_c": 60, "age_s": 300})

    def test_need_lists_missing_texts(self):
        self.assertEqual(self.store.push({"checks": "{}"})["need"], ["alerts", "summary"])

    def test_refuses_anything_else(self):
        bad = [
            [],
            {"live": []},
            {"rows": "x"},
            {"header": HEADER, "rows": ["no time"]},
            {"header": HEADER, "rows": [row(1) + "\n2027-01-01 00:00:00,1,x"]},
            {"header": "time,<b>", "rows": [row(1)]},
            {"rows": [row(1)]},
            {"checks": "not json"},
            {"checks": "[]"},
            {"alerts": 5},
            {"summary": "x" * (server.MAX_TEXT + 1)},
        ]
        for message in bad:
            with self.subTest(str(message)[:60]), self.assertRaises(server.Refused):
                self.store.push(message)
        self.assertEqual((self.store.header, len(self.store.rows), self.store.texts), ("", 0, {}))


class HttpTest(unittest.TestCase):
    def setUp(self):
        handler = type("Fresh", (server.Handler,), {"store": server.Store()})
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def ask(self, path, data=None, **headers):
        body = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.http.server_port}{path}", body, headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as reply:
                return reply.status, reply.headers, reply.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read()

    def test_page_only_in_glance(self):
        status, headers, body = self.ask("/")
        self.assertEqual(status, 200)
        self.assertIn(b"<title>Laptop sensors</title>", body)
        self.assertIn(f"frame-ancestors {server.GLANCE}", headers["Content-Security-Policy"])
        self.assertIsNone(headers["Access-Control-Allow-Origin"])

    def test_push_then_read(self):
        rows = [row(m, "60," + "x" * 60) for m in range(50, 0, -1)]
        status, _, body = self.ask("/push", {"live": {"cpu_c": 61}, "header": HEADER, "rows": rows, "checks": '{"items": []}'})
        self.assertEqual((status, json.loads(body)), (200, {"last": rows[-1][:19], "need": ["alerts", "summary"]}))
        for path in ("/live", "/checks"):
            self.assertEqual(self.ask(path)[1]["Access-Control-Allow-Origin"], server.GLANCE)
        self.assertEqual(json.loads(self.ask("/live")[2])["cpu_c"], 61)
        status, headers, body = self.ask("/log.csv?hours=24", **{"Accept-Encoding": "gzip"})
        self.assertEqual(headers["Content-Encoding"], "gzip")
        self.assertEqual(gzip.decompress(body).decode().splitlines(), [HEADER, *rows])
        self.assertEqual(self.ask("/log.csv?hours=x")[0], 200)

    def test_refusals_and_health(self):
        self.assertEqual(self.ask("/health")[0], 200)
        self.assertEqual(self.ask("/push")[0], 404)
        self.assertEqual(self.ask("/../server.py")[0], 404)
        self.assertEqual(self.ask("/other", {})[0], 404)
        self.assertEqual(self.ask("/push", {"rows": ["x"]})[0], 400)
        # Only the headers: the service answers before it reads a body this big.
        connection = http.client.HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.putrequest("POST", "/push")
        connection.putheader("Content-Length", str(server.MAX_BODY + 1))
        connection.endheaders()
        self.assertEqual(connection.getresponse().status, 413)
        self.assertEqual(json.loads(self.ask("/live")[2]), {})


if __name__ == "__main__":
    unittest.main()
