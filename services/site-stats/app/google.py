"""Google: Search Console, URL Inspection, PageSpeed Insights and ranking updates.

One service account reads all of it. Search Console shows it only the
properties it was added to as a user, so its key opens nothing else.
"""

import base64
import datetime
import hashlib
import json
import time
import urllib.parse

from net import Problem, fetch, fetch_json
from sites import path_of, site_of
from store import now, today

TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://searchconsole.googleapis.com"
PAGESPEED = "https://pagespeedonline.googleapis.com/pagespeedonline/v5/runPagespeed"
UPDATES = "https://status.search.google.com/incidents.json"
SCOPES = "https://www.googleapis.com/auth/webmasters.readonly openid"

FIRST_DAYS = 480  # Search Console keeps 16 months
OVERLAP = 10
ROW_LIMIT = 25_000
INSPECTIONS = 500  # a day and site; Google allows 2,000
REFUSED = (401, 403, 429)  # the login or the quota: asking for the next page won't help
PAGE_TESTS = 10  # a day and site; each takes about 20 seconds


# ------------------------------------------------------------------- login
def der(data, at=0):
    """One element of a DER structure: its content, and where the next one starts."""
    length = data[at + 1]
    at += 2
    if length & 0x80:
        size = length & 0x7F
        length = int.from_bytes(data[at : at + size], "big")
        at += size
    return data[at : at + length], at + length


def private_numbers(pem):
    """The modulus and private exponent of a PKCS#8 RSA key."""
    lines = [line for line in pem.strip().splitlines() if not line.startswith("-----")]
    outer, _ = der(base64.b64decode("".join(lines)))
    _, at = der(outer)  # version
    _, at = der(outer, at)  # algorithm
    wrapped, _ = der(outer, at)
    key, _ = der(wrapped)
    numbers, at = [], 0
    for _ in range(4):  # version, modulus, public exponent, private exponent
        number, at = der(key, at)
        numbers.append(int.from_bytes(number, "big"))
    return numbers[1], numbers[3]


def sign(message, pem):
    """RS256 (RSASSA-PKCS1-v1_5 with SHA-256). Python's standard library can't do
    it, and the login needs nothing else from a crypto package."""
    modulus, exponent = private_numbers(pem)
    size = (modulus.bit_length() + 7) // 8
    digest = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(message).digest()
    padded = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    return pow(int.from_bytes(padded, "big"), exponent, modulus).to_bytes(size, "big")


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


class Google:
    def __init__(self, account):
        try:
            account = json.loads(account)
            self.email, self.key = account["client_email"], account["private_key"]
        except (ValueError, KeyError, TypeError):
            raise Problem("GOOGLE_SERVICE_ACCOUNT is not a service account's JSON key") from None
        self.token, self.expires = None, 0

    def headers(self):
        if time.time() > self.expires - 300:
            issued = int(time.time())
            claims = {"iss": self.email, "scope": SCOPES, "aud": TOKEN_URL, "iat": issued, "exp": issued + 3600}
            unsigned = b64(b'{"alg":"RS256","typ":"JWT"}') + b"." + b64(json.dumps(claims).encode())
            form = {
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": (unsigned + b"." + b64(sign(unsigned, self.key))).decode(),
            }
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            data = urllib.parse.urlencode(form).encode()
            answer = json.loads(fetch(TOKEN_URL, data=data, headers=headers, what="Google login"))
            self.token, self.expires = answer["access_token"], issued + answer.get("expires_in", 3600)
        return {"Authorization": "Bearer " + self.token}

    def get(self, url, **options):
        return fetch_json(url, headers=self.headers(), **options)

    def post(self, url, body, **options):
        return fetch_json(url, body=body, headers=self.headers(), **options)


def connect(account):
    google = Google(account)
    google.headers()
    return google


# ----------------------------------------------------------- Search Console
def properties(google):
    """{site: property}. A domain property wins over an address one of the same site."""
    found = {}
    for entry in google.get(f"{API}/webmasters/v3/sites", what="Search Console").get("siteEntry", []):
        name = entry["siteUrl"]
        if entry.get("permissionLevel", "").lower().replace("_", "") == "siteunverifieduser":
            continue
        if not name.startswith(("sc-domain:", "http")):
            continue  # a social profile, not a site
        site = site_of(name)
        if site not in found or name.startswith("sc-domain:"):
            found[site] = name
    if not found:
        raise Problem("Search Console: no property has the service account as a user yet")
    return found


def ask(google, name, start, end, dimensions, **options):
    """All rows of a performance report, as (keys, clicks, impressions, position)."""
    url = f"{API}/webmasters/v3/sites/{urllib.parse.quote(name, safe='')}/searchAnalytics/query"
    body = {
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "dimensions": dimensions,
        "rowLimit": ROW_LIMIT,
        "dataState": "all",
        **options,
    }
    first = 0
    while True:
        rows = google.post(url, {**body, "startRow": first}, what="Search Console").get("rows", [])
        for row in rows:
            yield row["keys"], int(row["clicks"]), int(row["impressions"]), row.get("position")
        if len(rows) < ROW_LIMIT:
            return
        first += ROW_LIMIT


SURFACES = {
    "web": {},
    "ai": {"scope": "GENERATIVE_AI"},
    "image": {"type": "image"},
    "discover": {"type": "discover"},
}


def add_up(rows, key):
    """Joins rows that ended up with the same key, weighing the position by impressions."""
    joined = {}
    for keys, clicks, impressions, position in rows:
        total = joined.setdefault(key(keys), [0, 0, 0.0, 0])
        total[0] += clicks
        total[1] += impressions
        if position is not None:
            total[2] += position * impressions
            total[3] += impressions
    for name, (clicks, impressions, weighted, counted) in joined.items():
        yield (
            name,
            {
                "clicks": clicks,
                "impressions": impressions,
                "position": round(weighted / counted, 2) if counted else None,
            },
        )


def collect(store, google, site, name):
    """Search performance: by day, page, query, country and device."""
    start, end = store.since("google", site, FIRST_DAYS, OVERLAP), today()
    period = ("site = ? AND date >= ?", (site, start.isoformat()))

    days, pages = [], []
    for surface, options in SURFACES.items():
        for (date,), numbers in add_up(ask(google, name, start, end, ["date"], **options), tuple):
            days.append({"site": site, "date": date, "surface": surface, **numbers})
        if surface not in ("web", "ai"):
            continue
        rows = ask(google, name, start, end, ["date", "page"], **options)
        for (date, path), numbers in add_up(rows, lambda keys: (keys[0], path_of(keys[1]))):
            pages.append({"site": site, "date": date, "path": path, "surface": surface, **numbers})
    store.put("google_days", days, clear=period)
    store.put("google_pages", pages, clear=period)

    rows = ask(google, name, start, end, ["date", "query", "page"])
    store.put(
        "google_queries",
        (
            {"site": site, "date": date, "query": query, "path": path, **numbers}
            for (date, query, path), numbers in add_up(rows, lambda keys: (keys[0], keys[1], path_of(keys[2])))
        ),
        clear=period,
    )
    for table, column in (("google_countries", "country"), ("google_devices", "device")):
        rows = ask(google, name, start, end, ["date", column])
        store.put(
            table,
            (
                {"site": site, "date": date, column: value.upper() if column == "country" else value.title(), **numbers}
                for (date, value), numbers in add_up(rows, tuple)
            ),
            clear=period,
        )


def inspect(store, google, site, name):
    """Asks for each page whether it is in Google's index, once a day."""
    day = today().isoformat()
    due = store.rows(
        """SELECT path, url FROM pages WHERE site = ? AND gone IS NULL AND COALESCE(checked, '') < ?
           ORDER BY COALESCE(checked, ''), path LIMIT ?""",
        site,
        day,
        INSPECTIONS,
    )
    failed = None
    for page in due:
        try:
            answer = google.post(
                f"{API}/v1/urlInspection/index:inspect",
                {"inspectionUrl": page["url"], "siteUrl": name},
                what="URL Inspection",
            )
        except Problem as problem:
            if problem.status in REFUSED:
                raise
            failed = problem  # one odd page must not stop the others
            continue
        result = answer.get("inspectionResult", {}).get("indexStatusResult", {})
        with store.change() as db:
            db.execute(
                """UPDATE pages SET checked = ?, indexed = ?, state = ?, last_crawl = ?, canonical = ?
                   WHERE site = ? AND path = ?""",
                (
                    now(),
                    int(result.get("verdict") == "PASS"),
                    result.get("coverageState"),
                    result.get("lastCrawlTime"),
                    result.get("googleCanonical"),
                    site,
                    page["path"],
                ),
            )
    with store.change() as db:
        db.execute(
            """INSERT OR REPLACE INTO index_days
               SELECT site, ?, COUNT(*), COUNT(checked), COALESCE(SUM(indexed), 0)
               FROM pages WHERE site = ? AND gone IS NULL GROUP BY site HAVING COUNT(checked) > 0""",
            (day, site),
        )
    if failed:
        raise failed


# -------------------------------------------------------- PageSpeed Insights
def lighthouse(result):
    """The four scores (0 to 100) and the three measured values of a test."""
    for name in ("performance", "seo", "accessibility", "best-practices"):
        score = result.get("categories", {}).get(name, {}).get("score")
        yield None if score is None else round(score * 100)
    for name, digits in (
        ("largest-contentful-paint", None), ("cumulative-layout-shift", 3), ("total-blocking-time", None)
    ):  # fmt: skip
        value = result.get("audits", {}).get(name, {}).get("numericValue")
        yield None if value is None else round(value, digits)


def test_pages(store, google, site):
    """Lighthouse on a phone, run by Google: a few pages a day, the oldest result first."""
    week_ago = (today() - datetime.timedelta(days=6)).isoformat()
    due = store.rows(
        """SELECT path, url FROM pages WHERE site = ? AND gone IS NULL AND COALESCE(tested, '') < ?
           ORDER BY COALESCE(tested, ''), LENGTH(path), path LIMIT ?""",
        site,
        week_ago,
        PAGE_TESTS,
    )
    failed = None
    for page in due:
        query = [("url", page["url"]), ("strategy", "mobile")]
        query += [("category", name) for name in ("performance", "seo", "accessibility", "best-practices")]
        try:
            answer = google.get(PAGESPEED + "?" + urllib.parse.urlencode(query), timeout=150, what="PageSpeed")
        except Problem as problem:
            if problem.status in REFUSED:
                raise
            failed = problem
            continue
        with store.change() as db:
            db.execute(
                """UPDATE pages SET tested = ?, performance = ?, seo = ?, accessibility = ?, best_practices = ?,
                     lcp_ms = ?, cls = ?, tbt_ms = ? WHERE site = ? AND path = ?""",
                (now(), *lighthouse(answer.get("lighthouseResult", {})), site, page["path"]),
            )
    if failed:
        raise failed


# --------------------------------------------------------- ranking updates
def updates(store):
    rows = [
        {
            "id": item["id"],
            "title": item.get("external_desc", "Google update"),
            "started": item["begin"][:10],
            "ended": (item.get("end") or "")[:10] or None,
        }
        for item in fetch_json(UPDATES, what="Google's update list")
        if item.get("service_name") == "Ranking" and item.get("begin")
    ]
    store.put("google_updates", rows)
