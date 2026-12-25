"""python -m unittest discover -s services/site-stats/tests"""

import base64
import contextlib
import datetime
import gzip
import json
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import bing
import cloudflare
import google
import main
import net
import sitemap
import sites
from store import Store, today

SITE = "example.com"


def day(ago):
    return (today() - datetime.timedelta(days=ago)).isoformat()


class WithStore(unittest.TestCase):
    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.store = Store(self.folder / "site-stats.db")
        self.addCleanup(self.store.close)
        self.store.create()


class Names(unittest.TestCase):
    def test_one_name_for_every_spelling(self):
        for name in ("sc-domain:example.com", "https://www.example.com/", "http://example.com", "www.Example.com",
                     "example.com:8443"):  # fmt: skip
            self.assertEqual(sites.site_of(name), SITE)
        self.assertEqual(sites.site_of("https://blog.example.com/"), "blog.example.com")

    def test_page_names_match_the_ones_in_events(self):
        self.assertEqual(sites.page_name("/"), "home")
        self.assertEqual(sites.page_name("/guides/zfs/"), "guides-zfs")
        long = sites.page_name("/guides/" + "a-very-long-title-" * 5)
        self.assertEqual(len(long), 50)
        self.assertRegex(long, r"^guides-a-very-long-.*-[0-9a-f]{8}$")

    def test_paths(self):
        self.assertEqual(sites.path_of("https://example.com/a/?b=c#d"), "/a/")
        self.assertEqual(sites.path_of("https://example.com"), "/")


@unittest.skipUnless(shutil.which("openssl"), "needs openssl")
class Signature(unittest.TestCase):
    def test_openssl_accepts_it(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)

            def openssl(*arguments):
                return subprocess.run(["openssl", *arguments], cwd=folder, check=True, capture_output=True).stdout

            for bits in ("2048", "3072"):
                openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", f"rsa_keygen_bits:{bits}", "-out", "key.pem")
                openssl("pkey", "-in", "key.pem", "-pubout", "-out", "public.pem")
                (folder / "message").write_bytes(b"header.claims")
                (folder / "signature").write_bytes(google.sign(b"header.claims", (folder / "key.pem").read_text()))
                answer = openssl("dgst", "-sha256", "-verify", "public.pem", "-signature", "signature", "message")
                self.assertIn(b"Verified OK", answer)

    def test_login_sends_a_signed_token(self):
        key = subprocess.run(
            ["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"],
            check=True, capture_output=True, text=True,
        ).stdout  # fmt: skip
        account = google.Google(json.dumps({"client_email": "me@project.example", "private_key": key}))
        with mock.patch.object(google, "fetch", return_value=b'{"access_token": "abc", "expires_in": 3600}') as fetch:
            self.assertEqual(account.headers(), {"Authorization": "Bearer abc"})
            account.headers()
        fetch.assert_called_once()
        assertion = urllib.parse.parse_qs(fetch.call_args.kwargs["data"].decode())["assertion"][0]
        claims = json.loads(base64.urlsafe_b64decode(assertion.split(".")[1] + "=="))
        self.assertEqual((claims["iss"], claims["aud"]), ("me@project.example", google.TOKEN_URL))
        self.assertIn("webmasters.readonly", claims["scope"])

    def test_other_files_are_refused(self):
        for text in ("", "[]", "{}", "AIza-an-api-key"):
            with self.assertRaises(net.Problem):
                google.Google(text)


class FakeGoogle:
    """Answers like Search Console, from (date, page, query, clicks, impressions, position) rows."""

    def __init__(self, rows=(), index=None):
        self.data, self.index, self.asked = rows, index or {}, []

    def get(self, url, **options):
        return {"siteEntry": self.data}

    def post(self, url, body, **options):
        self.asked.append(body)
        if "inspectionUrl" in body:
            answer = self.index.get(body["inspectionUrl"])
            if isinstance(answer, Exception):
                raise answer
            return {"inspectionResult": {"indexStatusResult": answer or {"verdict": "NEUTRAL"}}}
        if body.get("type") or body.get("scope"):
            return {}
        fields = {"date": 0, "page": 1, "query": 2}
        rows = []
        for row in self.data:
            if body["startDate"] <= row[0] <= body["endDate"]:
                keys = [row[fields[name]] if name in fields else "mkd" for name in body["dimensions"]]
                rows.append({"keys": keys, "clicks": row[3], "impressions": row[4], "position": row[5]})
        return {"rows": rows[body["startRow"] : body["startRow"] + body["rowLimit"]]}


class SearchConsole(WithStore):
    def test_domain_property_wins(self):
        fake = FakeGoogle(
            [
                {"siteUrl": "https://www.example.com/", "permissionLevel": "siteOwner"},
                {"siteUrl": "sc-domain:example.com", "permissionLevel": "siteRestrictedUser"},
                {"siteUrl": "https://other.example/", "permissionLevel": "siteUnverifiedUser"},
                {"siteUrl": "sc-creator-profile:me", "permissionLevel": "siteOwner"},
            ]
        )
        self.assertEqual(google.properties(fake), {SITE: "sc-domain:example.com"})

    def test_no_property_is_a_problem(self):
        with self.assertRaisesRegex(net.Problem, "no property"):
            google.properties(FakeGoogle())

    def test_numbers_are_joined_and_replaced(self):
        page = "https://example.com/a/"
        first = [(day(5), page, "x", 1, 10, 4.0), (day(5), page + "#part", "y", 0, 30, 8.0)]
        google.collect(self.store, FakeGoogle(first), SITE, "sc-domain:example.com")
        self.assertEqual(
            self.store.rows("SELECT path, clicks, impressions, position FROM google_pages"),
            [{"path": "/a/", "clicks": 1, "impressions": 40, "position": 7.0}],
        )
        self.assertEqual(self.store.value("SELECT country FROM google_countries"), "MKD")
        # Google corrected the day: query y is gone.
        google.collect(self.store, FakeGoogle(first[:1]), SITE, "sc-domain:example.com")
        self.assertEqual(self.store.value("SELECT GROUP_CONCAT(query) FROM google_queries"), "x")
        self.assertEqual(self.store.value("SELECT impressions FROM google_days"), 10)

    def test_later_runs_ask_for_recent_days_only(self):
        fake = FakeGoogle()
        google.collect(self.store, fake, SITE, "sc-domain:example.com")
        self.assertEqual(fake.asked[0]["startDate"], day(480))
        self.store.report("google", SITE)
        google.collect(self.store, fake, SITE, "sc-domain:example.com")
        self.assertEqual(fake.asked[-1]["startDate"], day(10))

    def test_long_answers_come_in_parts(self):
        rows = [(day(5), "https://example.com/", f"q{n}", 0, 1, 1.0) for n in range(5)]
        with mock.patch.object(google, "ROW_LIMIT", 2):
            google.collect(self.store, FakeGoogle(rows), SITE, "sc-domain:example.com")
        self.assertEqual(self.store.value("SELECT COUNT(*) FROM google_queries"), 5)


class Pages(WithStore):
    def collect(self, **files):
        def fetch(url, **options):
            name = url.removeprefix("https://example.com/")
            if name not in files:
                raise net.Problem("Sitemap: 404", 404)
            return files[name].encode()

        with mock.patch.object(sitemap, "fetch", side_effect=fetch):
            sitemap.collect(self.store, SITE)

    @staticmethod
    def urlset(*paths):
        return (
            "<urlset xmlns='s'>" + "".join(f"<url><loc>https://example.com{p}</loc></url>" for p in paths) + "</urlset>"
        )

    def robots(self, *urls):
        return "User-agent: *\n" + "\n".join("Sitemap: " + url for url in urls)

    def test_index_foreign_files_and_removed_pages(self):
        index = "<sitemapindex xmlns='s'><sitemap><loc>https://example.com/s1</loc></sitemap><sitemap><loc>https://evil.example/s2</loc></sitemap></sitemapindex>"
        robots = self.robots("https://example.com/index", "http://192.168.1.1/admin")
        self.collect(**{"robots.txt": robots, "index": index, "s1": self.urlset("/", "/a/", "/b/")})
        self.collect(**{"robots.txt": robots, "index": index, "s1": self.urlset("/", "/a/")})
        rows = self.store.rows("SELECT path, name, gone FROM pages ORDER BY path")
        self.assertEqual([(r["path"], r["name"], bool(r["gone"])) for r in rows],
                         [("/", "home", False), ("/a/", "a", False), ("/b/", "b", True)])  # fmt: skip

    def test_failure_keeps_the_pages(self):
        self.collect(**{"robots.txt": self.robots("https://example.com/s"), "s": self.urlset("/")})
        for broken in ({}, {"robots.txt": ""}, {"robots.txt": self.robots("https://example.com/s"), "s": "<html"}):
            with self.assertRaises(net.Problem):
                self.collect(**broken)
        self.assertEqual(self.store.value("SELECT COUNT(*) FROM pages WHERE gone IS NULL"), 1)

    def test_index_state(self):
        self.collect(**{"robots.txt": self.robots("https://example.com/s"), "s": self.urlset("/", "/a/", "/b/")})
        fake = FakeGoogle(
            index={
                "https://example.com/": {"verdict": "PASS", "coverageState": "Submitted and indexed"},
                "https://example.com/a/": net.Problem("URL Inspection: 500", 500),
            }
        )
        with self.assertRaises(net.Problem):  # reported, but the other pages are done
            google.inspect(self.store, fake, SITE, "sc-domain:example.com")
        self.assertEqual(
            self.store.rows("SELECT pages, checked, indexed FROM index_days"),
            [{"pages": 3, "checked": 2, "indexed": 1}],
        )
        asked = len(fake.asked)
        fake.index["https://example.com/a/"] = {"verdict": "PASS"}
        google.inspect(self.store, fake, SITE, "sc-domain:example.com")
        self.assertEqual(len(fake.asked), asked + 1)  # the others were asked today
        self.assertEqual(self.store.value("SELECT indexed FROM index_days"), 2)

    def test_refused_login_stops_at_once(self):
        self.collect(**{"robots.txt": self.robots("https://example.com/s"), "s": self.urlset("/", "/a/")})
        fake = FakeGoogle(index={"https://example.com/": net.Problem("URL Inspection: 403", 403)})
        with self.assertRaises(net.Problem):
            google.inspect(self.store, fake, SITE, "sc-domain:example.com")
        self.assertEqual(len(fake.asked), 1)

    def test_page_speed(self):
        self.collect(**{"robots.txt": self.robots("https://example.com/s"), "s": self.urlset("/")})
        result = {
            "categories": {"performance": {"score": 0.98}, "seo": {"score": 1}},
            "audits": {
                "largest-contentful-paint": {"numericValue": 1234.5},
                "cumulative-layout-shift": {"numericValue": 0.01234},
            },
        }
        fake = mock.Mock(get=mock.Mock(return_value={"lighthouseResult": result}))
        google.test_pages(self.store, fake, SITE)
        google.test_pages(self.store, fake, SITE)
        fake.get.assert_called_once()  # tested this week
        row = self.store.rows("SELECT performance, seo, accessibility, lcp_ms, cls, tbt_ms FROM pages")[0]
        self.assertEqual(list(row.values()), [98, 100, None, 1234, 0.012, None])


class Bing(WithStore):
    def test_dates(self):
        self.assertEqual(bing.date_of("/Date(1316156400000-0700)/"), "2011-09-16")
        self.assertEqual(bing.date_of("/Date(1316156400000)/"), "2011-09-16")
        self.assertEqual(bing.date_of("/Date(1316120400000+0200)/"), "2011-09-15")

    def test_collect(self):
        date = "/Date(1316156400000-0700)/"
        numbers = {"Clicks": 1, "Impressions": 10, "Date": date, "AvgImpressionPosition": 4, "AvgClickPosition": 3}
        crawl = {"Date": date, "InIndex": 7, "CrawledPages": 9, "CrawlErrors": 1, "InLinks": 2}
        answers = {
            "GetRankAndTrafficStats": [{"Date": date, "Clicks": 1, "Impressions": 10}],
            "GetQueryStats": [{**numbers, "Query": "x"}, {**numbers, "Query": "x", "Impressions": 30}],
            "GetPageStats": [{**numbers, "Query": "https://example.com/a/"}],
            "GetCrawlStats": [crawl],
        }
        with mock.patch.object(bing, "call", side_effect=lambda key, method, **_: answers[method]):
            bing.collect(self.store, "key", SITE, "https://example.com/")
        self.assertEqual(
            self.store.rows("SELECT clicks, impressions FROM bing_queries"), [{"clicks": 2, "impressions": 40}]
        )
        self.assertEqual(self.store.value("SELECT path FROM bing_pages"), "/a/")
        self.assertEqual(self.store.value("SELECT indexed FROM bing_crawl"), 7)

    def test_the_key_is_never_in_an_error(self):
        error = urllib.error.HTTPError("https://bing/?apikey=SECRET", 400, "", {}, None)
        error.read = lambda *_: b'{"ErrorCode":3,"Message":"InvalidApiKey"}'
        with mock.patch.object(urllib.request, "urlopen", side_effect=error), self.assertRaises(net.Problem) as caught:
            bing.call("SECRET", "GetUserSites")
        self.assertEqual(str(caught.exception), "Bing GetUserSites: 400 InvalidApiKey")


class Cloudflare(WithStore):
    def test_who_crawls(self):
        for agent, category, expected in (
            ("Mozilla/5.0 (Linux; Android 6.0.1) (compatible; GoogleOther)", "AI Crawler", ("GoogleOther", "Other")),
            ("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "Search Engine Crawler", ("Googlebot", "Search")),
            ("Mozilla/5.0 (compatible; GPTBot/1.2; +https://openai.com/gptbot)", "AI Crawler", ("GPTBot", "AI")),
            ("Mozilla/5.0 (compatible; NewThingBot/1.0)", "AI Assistant", ("NewThingBot", "AI")),
            ("Mozilla/5.0", "Page Preview", ("Page Preview", "Other")),
        ):  # fmt: skip
            self.assertEqual(cloudflare.crawler_of(agent, category), expected)

    def test_where_visitors_come_from(self):
        for referrer, channel in (
            ("", "Direct"), ("www.google.com", "Search"), ("google.com.mk", "Search"), ("duckduckgo.com", "Search"),
            ("chatgpt.com", "AI"), ("gemini.google.com", "AI"), ("copilot.microsoft.com", "AI"), ("www.perplexity.ai", "AI"),
            ("t.co", "Social"), ("out.reddit.com", "Social"), ("news.ycombinator.com", "Social"),
            ("www.example.com", "Same site"), ("blog.other.example", "Other sites"), ("reddit-clone.example", "Other sites"),
        ):  # fmt: skip
            self.assertEqual(cloudflare.channel_of(referrer, SITE), channel, referrer)

    def test_zone_of_a_subdomain(self):
        zones = [{"name": "example.com"}, {"name": "ample.com"}]
        self.assertEqual(cloudflare.zone_for("blog.example.com", zones), zones[0])
        self.assertIsNone(cloudflare.zone_for("other.example", zones))

    def test_long_periods_and_cut_off_answers_are_split(self):
        cloud, asked = cloudflare.Cloudflare("token"), []

        def graphql(query, start, end):
            days = (datetime.date.fromisoformat(end) - datetime.date.fromisoformat(start)).days + 1
            asked.append(days)
            return {"zones": [{"rows": [(start, n) for n in range(min(days * 10, 100))]}]}

        end = today()
        with mock.patch.object(cloud, "graphql", graphql), mock.patch.object(cloudflare, "LIMIT", 100):
            rows = cloud.by_day("", "zones", "rows", end - datetime.timedelta(days=60), end)
        self.assertEqual(len(rows), 61 * 10)
        self.assertLessEqual(max(asked), 7)  # longer periods are only sampled

    def test_visitors_and_events(self):
        def by_day(query, *_, **__):
            of = {"date": day(0), "requestHost": "www.example.com", "requestPath": "/", "refererHost": "www.google.com",
                  "countryName": "MK", "deviceType": "mobile"}  # fmt: skip
            if query is cloudflare.VITALS:
                counted = {"lcpGood": 1, "lcpTotal": 2, "inpGood": 0, "inpTotal": 0, "clsGood": 2, "clsTotal": 2}
                return [{"sum": counted, "dimensions": of}]
            other = {**of, "requestHost": "not-ours.example"}
            return [
                {"count": 10, "sum": {"visits": 5}, "dimensions": o} for o in (of, {**of, "requestHost": SITE}, other)
            ]

        event = {
            "date": day(0),
            "kind": "click",
            "page": "home",
            "offer": "nas",
            "country": "US",
            "sender": "page",
            "count": "3",
        }
        cloud = mock.Mock(
            by_day=by_day, sql=lambda *_: [{**event, "host": SITE}, {**event, "host": "demo.workers.dev"}]
        )
        cloudflare.visitors(self.store, cloud, ["account"], {SITE})
        cloudflare.events(self.store, cloud, ["account"], {SITE})
        self.assertEqual(self.store.rows("SELECT channel, views, visits FROM visits"),
                         [{"channel": "Search", "views": 20, "visits": 10}])  # fmt: skip
        self.assertEqual(self.store.rows("SELECT site, count, from_page FROM events"),
                         [{"site": SITE, "count": 3, "from_page": 1}])  # fmt: skip


class Whole(WithStore):
    def test_unknown_days_are_not_zeros(self):
        self.store.add_site(SITE, google="sc-domain:example.com")
        self.store.put("google_days", [
            {"site": SITE, "date": day(20), "surface": "web", "clicks": 1, "impressions": 9, "position": 5.0},
        ])  # fmt: skip
        self.store.report("google", SITE)
        self.store.fill_days()
        rows = {r["date"]: r for r in self.store.rows("SELECT * FROM site_days")}
        self.assertEqual(len(rows), 21)
        self.assertEqual((rows[day(20)]["day"], rows[day(20)]["google_impressions"]), (0, 9))
        self.assertEqual(rows[day(4)]["google_impressions"], 0)
        self.assertIsNone(rows[day(1)]["google_impressions"])
        self.assertIsNone(rows[day(4)]["bing_impressions"])  # never set up
        self.assertIsNone(rows[day(4)]["visits"])

    def test_one_broken_source_does_not_stop_the_rest(self):
        run = main.Run(self.store)
        run.step("bing", SITE, lambda: 1 / 0)
        run.step("google", SITE, lambda: None)
        rows = {r["source"]: r for r in self.store.rows("SELECT * FROM sources")}
        self.assertIn("ZeroDivisionError", rows["bing"]["error"])
        self.assertIsNone(rows["bing"]["worked"])
        self.assertIsNone(rows["google"]["error"])

    def test_runs_at_twenty_past(self):
        for now, expected in (("05:00", "06:20"), ("06:20", "12:20"), ("23:00", "00:20")):
            moment = datetime.datetime.fromisoformat(f"2026-12-25T{now}")
            self.assertEqual(main.next_run(moment).strftime("%H:%M"), expected)

    def test_page_speed_without_a_property(self):
        """Search Console can refuse a new service account for days."""
        tested = []
        with (
            mock.patch.object(main, "secret", side_effect=lambda name: None if "CLOUDFLARE" in name else "x"),
            mock.patch.object(google, "connect", return_value="account"),
            mock.patch.object(google, "properties", side_effect=net.Problem("no property")),
            mock.patch.object(google, "updates"),
            mock.patch.object(google, "test_pages", side_effect=lambda store, account, site: tested.append(site)),
            mock.patch.object(main.bing, "properties", return_value={SITE: f"https://{SITE}/"}),
            mock.patch.object(main.bing, "collect"),
            mock.patch.object(main.sitemap, "collect"),
        ):
            main.Run(self.store).everything()
        self.assertEqual(tested, [SITE])

    def test_everything_without_secrets(self):
        with (
            mock.patch.object(main, "secret", return_value=None),
            mock.patch.object(google, "fetch_json", return_value=[]),
        ):
            main.Run(self.store).everything()
        self.assertEqual(
            self.store.rows("SELECT source, error FROM sources"), [{"source": "google updates", "error": None}]
        )


class Web(WithStore):
    def setUp(self):
        super().setUp()
        self.file = self.folder / "site-stats.db"
        patch = mock.patch.object(main, "DATABASE", self.file)
        patch.start()
        self.addCleanup(patch.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), main.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, **headers):
        """The status, the headers and the body. urllib never unzips by itself."""
        headers = {name.replace("_", "-"): value for name, value in headers.items()}
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                return answer.status, answer.headers, answer.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read()

    def test_health(self):
        def ask():
            code, _, body = self.ask("/health")
            return code, body.decode()

        self.assertEqual(ask(), (200, "ok"))
        self.store.report("bing", SITE, "Bing: 500")
        self.assertEqual(ask(), (200, "ok"))  # it broke just now
        with self.store.change() as db:
            db.execute("UPDATE sources SET added = '2020-01-01T00:00:00Z'")
        code, text = ask()
        self.assertEqual((code, text), (503, "late: bing"))
        self.assertNotIn(SITE, text)

    def test_other_addresses(self):
        for path in ("/", "/site-stats.db/", "/site-stats.db-journal", "/../site-stats.db"):
            self.assertEqual(self.ask(path)[0], 404, path)

    def test_copy(self):
        self.store.add_site(SITE)
        code, headers, body = self.ask("/site-stats.db")
        self.assertEqual((code, headers["Content-Type"]), (200, "application/vnd.sqlite3"))
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertIsNone(headers["Content-Encoding"])
        self.assertTrue(body == self.file.read_bytes())
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(body)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(db.execute("SELECT site FROM sites").fetchall(), [(SITE,)])

    def test_gzip(self):
        plain = self.ask("/site-stats.db")
        for accepts in ("gzip", "br, GZIP;q=0.5", "deflate, gzip"):
            code, headers, body = self.ask("/site-stats.db", Accept_Encoding=accepts)
            self.assertEqual((code, headers["Content-Encoding"]), (200, "gzip"), accepts)
            self.assertEqual(int(headers["Content-Length"]), len(body))
            self.assertLess(len(body), len(plain[2]))
            self.assertEqual(gzip.decompress(body), plain[2])
            self.assertNotEqual(headers["ETag"], plain[1]["ETag"])  # other bytes, other tag
            self.assertEqual(headers["Vary"], "Accept-Encoding")
        for accepts in ("identity", "gzip;q=0", "gzip; q=0.0", "br"):
            code, headers, body = self.ask("/site-stats.db", Accept_Encoding=accepts)
            self.assertEqual((headers["Content-Encoding"], body), (None, plain[2]), accepts)

    def test_unchanged_is_not_sent_again(self):
        for accepts in ("identity", "gzip"):
            tag = self.ask("/site-stats.db", Accept_Encoding=accepts)[1]["ETag"]
            for known in (tag, f"W/{tag}", f'"other", {tag}', "*"):
                code, headers, body = self.ask("/site-stats.db", Accept_Encoding=accepts, If_None_Match=known)
                self.assertEqual((code, body, headers["ETag"]), (304, b"", tag), known)
                self.assertEqual(headers["Vary"], "Accept-Encoding")
            self.store.report("bing", f"{accepts}.example")
            code, headers, _ = self.ask("/site-stats.db", Accept_Encoding=accepts, If_None_Match=tag)
            self.assertEqual(code, 200)
            self.assertNotEqual(headers["ETag"], tag)

    def test_a_copy_leaves_the_locks_of_a_change(self):
        """Fails on Linux if the program opens the file itself. Windows has other locks."""
        other = (
            "import sqlite3, sys\n"
            "db = sqlite3.connect(sys.argv[1], timeout=0, isolation_level=None)\n"
            "try: db.execute('BEGIN IMMEDIATE')\n"
            "except sqlite3.OperationalError as problem: print(problem)\n"
            "else: print('got in')\n"
        )

        def another_program():
            # This program knows its own locks, so only another one sees a lost lock.
            answer = subprocess.run([sys.executable, "-c", other, self.file], check=True, capture_output=True, text=True)
            return answer.stdout.strip()

        self.assertEqual(another_program(), "got in")
        with self.store.change() as db:
            db.execute("INSERT INTO sites (site) VALUES ('unfinished.example')")
            self.assertEqual(another_program(), "database is locked")
            code, _, body = self.ask("/site-stats.db")
            self.assertEqual(code, 200)
            self.assertFalse(b"unfinished.example" in body)
            self.assertEqual(another_program(), "database is locked")
        self.assertTrue(b"unfinished.example" in self.ask("/site-stats.db")[2])


if __name__ == "__main__":
    unittest.main()
