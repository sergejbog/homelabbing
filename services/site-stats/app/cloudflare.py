"""Cloudflare: visitors, page speed, crawlers and the sites' own events.

Visitors come from Web Analytics, which counts in the browser. The zone's own
"page views" and "unique visitors" are left out on purpose: on a new site they
are mostly bots looking for passwords in files that don't exist.
"""

import datetime
import json
import os
import re

from net import Problem, fetch, fetch_json
from sites import site_of
from store import today

API = "https://api.cloudflare.com/client/v4"
DATASET = os.environ.get("EVENTS_DATASET", "site_events")
LIMIT = 10_000
OVERLAP = 2
# What the free plan keeps, minus a day or two to stay clear of the edge.
VISIT_DAYS, CRAWLER_DAYS, EVENT_DAYS = 182, 29, 89
# In one question. Up to a week Cloudflare counts every visit of a small website;
# for longer periods it answers from one in ten (tried on 2026-12-25).
MOST_DAYS = 7

# The first match wins, so the longer names of a family come first.
CRAWLERS = [
    ("Google-InspectionTool", "Search"), ("GoogleOther", "Other"), ("AdsBot-Google", "Other"),
    ("Mediapartners-Google", "Other"), ("Googlebot", "Search"), ("bingbot", "Search"),
    ("DuckDuckBot", "Search"), ("DuckAssistBot", "AI"), ("YandexBot", "Search"), ("Baiduspider", "Search"),
    ("SeznamBot", "Search"), ("Yeti", "Search"), ("PetalBot", "Search"), ("Applebot", "Search"),
    ("GPTBot", "AI"), ("OAI-SearchBot", "AI"), ("ChatGPT-User", "AI"),
    ("ClaudeBot", "AI"), ("Claude-SearchBot", "AI"), ("Claude-User", "AI"),
    ("PerplexityBot", "AI"), ("Perplexity-User", "AI"), ("ExaSearchBot", "AI"),
    ("meta-externalagent", "AI"), ("Bytespider", "AI"), ("Amazonbot", "AI"), ("CCBot", "AI"),
    ("MistralAI-User", "AI"), ("AhrefsBot", "SEO tools"), ("AhrefsSiteAudit", "SEO tools"),
    ("SemrushBot", "SEO tools"), ("DataForSeoBot", "SEO tools"), ("MJ12bot", "SEO tools"),
    ("DotBot", "SEO tools"), ("facebookexternalhit", "Other"),
]  # fmt: skip
ANY_CRAWLER = re.compile(r"([A-Za-z][A-Za-z0-9_-]*(?:bot|crawler|spider|agent)[A-Za-z0-9_-]*)", re.I)

CHANNELS = [
    ("AI", r"(^|\.)(chatgpt|openai|perplexity|claude|mistral|copilot|gemini\.google|you\.com$)"),
    (
        "Search",
        r"(^|\.)(google|bing|duckduckgo|ecosia|yahoo|yandex|baidu|startpage|qwant|kagi|seznam|naver)\.|^search\.",
    ),
    (
        "Social",
        r"(^|\.)(reddit|facebook|instagram|threads|twitter|x|t|linkedin|lnkd|pinterest|youtube|tiktok|bsky|"
        r"mastodon|lemmy|discord|telegram|news\.ycombinator|producthunt|lobste)\.",
    ),
]


def crawler_of(agent, category):
    for name, purpose in CRAWLERS:
        if name.lower() in agent.lower():
            return name, purpose
    purpose = "AI" if "AI" in category else "Search" if category == "Search Engine Crawler" else "Other"
    if category == "Search Engine Optimization":
        purpose = "SEO tools"
    match = ANY_CRAWLER.search(agent)
    return (match[1] if match else category), purpose


def channel_of(referrer, site):
    referrer = referrer.lower()
    if not referrer:
        return "Direct"
    if site_of(referrer) == site:
        return "Same site"
    for channel, pattern in CHANNELS:
        if re.search(pattern, referrer):
            return channel
    return "Other sites"


class Cloudflare:
    def __init__(self, token):
        self.headers = {"Authorization": "Bearer " + token}

    def zones(self):
        """[{name, id, account}] for every zone the token may read."""
        found, page = [], 1
        while True:
            answer = fetch_json(f"{API}/zones?per_page=50&page={page}", headers=self.headers, what="Cloudflare zones")
            found += [{"name": z["name"], "id": z["id"], "account": z["account"]["id"]} for z in answer["result"]]
            if page >= answer.get("result_info", {}).get("total_pages", 1):
                return found
            page += 1

    def graphql(self, query, **variables):
        body = {"query": query, "variables": variables}
        answer = fetch_json(f"{API}/graphql", body=body, headers=self.headers, what="Cloudflare analytics")
        if answer.get("errors"):
            raise Problem("Cloudflare analytics: " + str(answer["errors"][0].get("message", ""))[:300])
        return answer["data"]["viewer"]

    def by_day(self, query, scope, group, start, end, **variables):
        """All groups between two days, both included. Asks for shorter periods when
        the period is too long or an answer is cut off at the limit."""
        if (end - start).days < MOST_DAYS:  # both days count, so this is a week at most
            period = {"start": start.isoformat(), "end": end.isoformat()}
            rows = self.graphql(query, **variables, **period)[scope][0][group]
            if len(rows) < LIMIT or start == end:
                return rows
        middle = start + (end - start) // 2
        later = middle + datetime.timedelta(days=1)
        return [
            row
            for a, b in ((start, middle), (later, end))
            for row in self.by_day(query, scope, group, a, b, **variables)
        ]

    def sql(self, account, query):
        url = f"{API}/accounts/{account}/analytics_engine/sql"
        answer = fetch(url, data=query.encode(), headers=self.headers, what="Cloudflare events")
        return json.loads(answer)["data"]


def zone_for(site, zones):
    """The zone that holds a site: its own, or the domain it is a part of."""
    fitting = [zone for zone in zones if site == zone["name"] or site.endswith("." + zone["name"])]
    return max(fitting, key=lambda zone: len(zone["name"]), default=None)


VISITS = f"""query($account: string, $start: Date, $end: Date) {{ viewer {{
  accounts(filter: {{accountTag: $account}}) {{
    rows: rumPageloadEventsAdaptiveGroups(
      limit: {LIMIT}, orderBy: [count_DESC], filter: {{date_geq: $start, date_leq: $end, bot: 0}}
    ) {{
      count sum {{ visits }}
      dimensions {{ date requestHost requestPath refererHost countryName deviceType }}
    }} }} }} }}"""

VITALS = f"""query($account: string, $start: Date, $end: Date) {{ viewer {{
  accounts(filter: {{accountTag: $account}}) {{
    rows: rumWebVitalsEventsAdaptiveGroups(
      limit: {LIMIT}, orderBy: [count_DESC], filter: {{date_geq: $start, date_leq: $end, bot: 0}}
    ) {{
      sum {{ lcpGood lcpTotal inpGood inpTotal clsGood clsTotal }}
      dimensions {{ date requestHost requestPath }}
    }} }} }} }}"""

CRAWLS = f"""query($zone: string, $hosts: [string!], $start: Date, $end: Date) {{ viewer {{
  zones(filter: {{zoneTag: $zone}}) {{
    rows: httpRequestsAdaptiveGroups(
      limit: {LIMIT}, orderBy: [count_DESC],
      filter: {{date_geq: $start, date_leq: $end, clientRequestHTTPHost_in: $hosts,
        requestSource: "eyeball", verifiedBotCategory_neq: ""}}
    ) {{
      count dimensions {{ date verifiedBotCategory userAgent }}
    }} }} }} }}"""

CRAWL_ERRORS = CRAWLS.replace('_neq: ""', '_neq: "", edgeResponseStatus_geq: 400').replace(
    "date verifiedBotCategory userAgent", "date clientRequestPath edgeResponseStatus"
)


def add_up(rows, fields):
    """Joins rows with the same keys. `rows` holds (keys, numbers) pairs of dicts."""
    joined = {}
    for keys, numbers in rows:
        total = joined.setdefault(tuple(keys.values()), {**keys, **dict.fromkeys(fields, 0)})
        for field in fields:
            total[field] += numbers[field]
    return list(joined.values())


def visitors(store, cloudflare, accounts, sites):
    start, end = store.since("visits", "", VISIT_DAYS, OVERLAP), today()
    views, vitals = [], []
    for account in accounts:
        for row in cloudflare.by_day(VISITS, "accounts", "rows", start, end, account=account):
            of = row["dimensions"]
            site = site_of(of["requestHost"])
            if site not in sites:
                continue
            referrer = of["refererHost"] or ""
            keys = {
                "site": site,
                "date": of["date"],
                "path": of["requestPath"],
                "channel": channel_of(referrer, site),
                "referrer": referrer,
                "country": of["countryName"],
                "device": (of["deviceType"] or "unknown").title(),
            }
            views.append((keys, {"views": row["count"], "visits": row["sum"]["visits"]}))
        for row in cloudflare.by_day(VITALS, "accounts", "rows", start, end, account=account):
            of, counted = row["dimensions"], row["sum"]
            site = site_of(of["requestHost"])
            if site not in sites:
                continue
            keys = {"site": site, "date": of["date"], "path": of["requestPath"]}
            names = [(metric, part) for metric in ("lcp", "inp", "cls") for part in ("Good", "Total")]
            vitals.append((keys, {f"{m}_{part.lower()}": counted[m + part] for m, part in names}))
    period = ("date >= ?", (start.isoformat(),))
    store.put("visits", add_up(views, ["views", "visits"]), clear=period)
    fields = ["lcp_good", "lcp_total", "inp_good", "inp_total", "cls_good", "cls_total"]
    store.put("vitals", add_up(vitals, fields), clear=period)


def crawls(store, cloudflare, site, zone):
    start, end = store.since("crawlers", site, CRAWLER_DAYS, OVERLAP), today()
    options = {"zone": zone["id"], "hosts": [site, "www." + site]}
    hits, errors = [], []
    for row in cloudflare.by_day(CRAWLS, "zones", "rows", start, end, **options):
        of = row["dimensions"]
        crawler, purpose = crawler_of(of["userAgent"], of["verifiedBotCategory"])
        keys = {"site": site, "date": of["date"], "crawler": crawler, "purpose": purpose}
        hits.append((keys, {"hits": row["count"]}))
    for row in cloudflare.by_day(CRAWL_ERRORS, "zones", "rows", start, end, **options):
        of = row["dimensions"]
        path, status = of["clientRequestPath"], of["edgeResponseStatus"]
        errors.append(({"site": site, "date": of["date"], "path": path, "status": status}, {"hits": row["count"]}))
    period = ("site = ? AND date >= ?", (site, start.isoformat()))
    store.put("crawlers", add_up(hits, ["hits"]), clear=period)
    store.put("crawl_errors", add_up(errors, ["hits"]), clear=period)


def events(store, cloudflare, accounts, sites):
    """Clicks on offers and uses of tools, from Workers Analytics Engine. Cloudflare
    deletes them after three months; here they stay."""
    if not re.fullmatch(r"[A-Za-z0-9_]+", DATASET):
        raise Problem("EVENTS_DATASET is not a dataset name")
    start = store.since("events", "", EVENT_DAYS, OVERLAP)
    rows = []
    for account in accounts:
        for row in cloudflare.sql(
            account,
            f"""SELECT index1 AS host, formatDateTime(timestamp, '%Y-%m-%d') AS date, blob1 AS kind, blob2 AS page,
                  blob3 AS offer, blob4 AS country, blob5 AS sender, SUM(_sample_interval) AS count
                FROM {DATASET} WHERE timestamp >= toDateTime('{start.isoformat()} 00:00:00')
                GROUP BY host, date, kind, page, offer, country, sender""",
        ):
            site = site_of(row["host"])
            if site in sites:
                keys = {"site": site, **{name: row[name] for name in ("date", "kind", "page", "offer", "country")}}
                rows.append(({**keys, "from_page": int(row["sender"] == "page")}, {"count": int(row["count"])}))
    store.put("events", add_up(rows, ["count"]), clear=("date >= ?", (start.isoformat(),)))
