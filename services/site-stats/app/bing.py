"""Bing Webmaster Tools. Its index also feeds ChatGPT search and Copilot."""

import datetime
import re
import urllib.parse

from net import fetch_json
from sites import path_of, site_of

API = "https://ssl.bing.com/webmaster/api.svc/json/"
DATE = re.compile(r"^/Date\((-?\d+)([+-]\d{4})?\)/$")


def date_of(text):
    """2011-09-16, from /Date(1316156400000-0700)/."""
    millis, offset = DATE.match(text).groups()
    moment = datetime.datetime.fromtimestamp(int(millis) / 1000, datetime.UTC)
    if offset:
        minutes = int(offset[1:3]) * 60 + int(offset[3:])
        moment += datetime.timedelta(minutes=minutes if offset[0] == "+" else -minutes)
    return moment.date().isoformat()


def call(key, method, **parameters):
    query = urllib.parse.urlencode({**parameters, "apikey": key})
    return fetch_json(f"{API}{method}?{query}", what="Bing " + method).get("d")


def properties(key):
    return {site_of(entry["Url"]): entry["Url"] for entry in call(key, "GetUserSites") or [] if entry.get("IsVerified")}


def add_up(entries):
    """Joins entries with the same key. The unit of Bing's positions isn't documented."""
    joined = {}
    for key, entry in entries:
        clicks, impressions = entry["Clicks"], entry["Impressions"]
        total = joined.setdefault(key, [0, 0, 0])
        total[0] += clicks
        total[1] += impressions
        total[2] += entry.get("AvgImpressionPosition", 0) * impressions
    for name, (clicks, impressions, weighted) in joined.items():
        position = round(weighted / impressions, 2) if impressions else None
        yield name, {"clicks": clicks, "impressions": impressions, "position": position}


def collect(store, key, site, name):
    """Bing always answers with all the days it still has. Older rows stay here."""
    days = {date_of(entry["Date"]): entry for entry in call(key, "GetRankAndTrafficStats", siteUrl=name) or []}
    store.put(
        "bing_days",
        [
            {"site": site, "date": date, "clicks": entry["Clicks"], "impressions": entry["Impressions"]}
            for date, entry in days.items()
        ],
    )
    # Bing calls the page's address "Query" too.
    for table, method, column, clean in (
        ("bing_queries", "GetQueryStats", "query", str),
        ("bing_pages", "GetPageStats", "path", path_of),
    ):
        entries = [
            ((date_of(entry["Date"]), clean(entry["Query"])), entry) for entry in call(key, method, siteUrl=name) or []
        ]
        store.put(
            table,
            [{"site": site, "date": date, column: value, **numbers} for (date, value), numbers in add_up(entries)],
        )
    store.put(
        "bing_crawl",
        [
            {
                "site": site,
                "date": date_of(entry["Date"]),
                "indexed": entry["InIndex"],
                "crawled": entry["CrawledPages"],
                "errors": entry["CrawlErrors"],
                "links": entry["InLinks"],
            }
            for entry in call(key, "GetCrawlStats", siteUrl=name) or []
        ],
    )
