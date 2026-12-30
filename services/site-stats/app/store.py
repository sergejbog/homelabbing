"""The SQLite file that Grafana reads.

Dates are text (2026-12-25), in the time zone of the source: Google counts in
Pacific time, Cloudflare in UTC. Every table starts with the site, so a new site
is only new rows.
"""

import contextlib
import datetime
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS sites (
  site TEXT PRIMARY KEY,            -- example.com
  launched TEXT,                    -- first day with a visitor, an impression or a page
  google TEXT,                      -- Search Console's name for it
  bing TEXT,                        -- Bing's
  zone TEXT,                        -- Cloudflare's
  -- The last day each source has finished counting. Later days are unknown, not 0.
  google_until TEXT, bing_until TEXT, visits_until TEXT
) WITHOUT ROWID;

-- One row per site and day since the launch, so that days without data exist.
CREATE TABLE IF NOT EXISTS days (site TEXT, date TEXT, PRIMARY KEY (site, date)) WITHOUT ROWID;

-- surface: web, image, discover, or ai (AI Overviews and AI Mode, also part of web).
CREATE TABLE IF NOT EXISTS google_days (
  site TEXT, date TEXT, surface TEXT, clicks INTEGER, impressions INTEGER, position REAL,
  PRIMARY KEY (site, date, surface)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS google_pages (
  site TEXT, date TEXT, path TEXT, surface TEXT, clicks INTEGER, impressions INTEGER, position REAL,
  PRIMARY KEY (site, date, path, surface)) WITHOUT ROWID;
-- Google leaves out rare queries, so these add up to less than google_days.
CREATE TABLE IF NOT EXISTS google_queries (
  site TEXT, date TEXT, query TEXT, path TEXT, clicks INTEGER, impressions INTEGER, position REAL,
  PRIMARY KEY (site, date, query, path)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS google_countries (
  site TEXT, date TEXT, country TEXT, clicks INTEGER, impressions INTEGER, position REAL,
  PRIMARY KEY (site, date, country)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS google_devices (
  site TEXT, date TEXT, device TEXT, clicks INTEGER, impressions INTEGER, position REAL,
  PRIMARY KEY (site, date, device)) WITHOUT ROWID;

-- The pages in the site's own sitemap, and what Google says about each.
CREATE TABLE IF NOT EXISTS pages (
  site TEXT, path TEXT, url TEXT, name TEXT, first_seen TEXT, gone TEXT, lastmod TEXT,
  checked TEXT, indexed INTEGER, state TEXT, last_crawl TEXT, canonical TEXT,
  tested TEXT, performance INTEGER, seo INTEGER, accessibility INTEGER, best_practices INTEGER,
  lcp_ms INTEGER, cls REAL, tbt_ms INTEGER,
  PRIMARY KEY (site, path)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS index_days (
  site TEXT, date TEXT, pages INTEGER, checked INTEGER, indexed INTEGER,
  PRIMARY KEY (site, date)) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS bing_days (
  site TEXT, date TEXT, clicks INTEGER, impressions INTEGER,
  PRIMARY KEY (site, date)) WITHOUT ROWID;
-- Weekly numbers, dated by Bing.
CREATE TABLE IF NOT EXISTS bing_queries (
  site TEXT, date TEXT, query TEXT, clicks INTEGER, impressions INTEGER, position REAL,
  PRIMARY KEY (site, date, query)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS bing_pages (
  site TEXT, date TEXT, path TEXT, clicks INTEGER, impressions INTEGER, position REAL,
  PRIMARY KEY (site, date, path)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS bing_crawl (
  site TEXT, date TEXT, indexed INTEGER, crawled INTEGER, errors INTEGER, links INTEGER,
  PRIMARY KEY (site, date)) WITHOUT ROWID;

-- People, counted by Cloudflare Web Analytics in the browser.
CREATE TABLE IF NOT EXISTS visits (
  site TEXT, date TEXT, path TEXT, channel TEXT, referrer TEXT, country TEXT, device TEXT,
  views INTEGER, visits INTEGER,
  PRIMARY KEY (site, date, path, referrer, country, device)) WITHOUT ROWID;
-- Page views with a good value, out of all measured ones.
CREATE TABLE IF NOT EXISTS vitals (
  site TEXT, date TEXT, path TEXT,
  lcp_good INTEGER, lcp_total INTEGER, inp_good INTEGER, inp_total INTEGER,
  cls_good INTEGER, cls_total INTEGER,
  PRIMARY KEY (site, date, path)) WITHOUT ROWID;
-- Crawlers that Cloudflare verified. purpose: Search, AI, SEO tools or Other.
CREATE TABLE IF NOT EXISTS crawlers (
  site TEXT, date TEXT, crawler TEXT, purpose TEXT, hits INTEGER,
  PRIMARY KEY (site, date, crawler)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS crawl_errors (
  site TEXT, date TEXT, path TEXT, status INTEGER, hits INTEGER,
  PRIMARY KEY (site, date, path, status)) WITHOUT ROWID;
-- What the sites report themselves. kind: click (an offer) or tool.
CREATE TABLE IF NOT EXISTS events (
  site TEXT, date TEXT, kind TEXT, page TEXT, offer TEXT, country TEXT, from_page INTEGER, count INTEGER,
  PRIMARY KEY (site, date, kind, page, offer, country, from_page)) WITHOUT ROWID;

-- Google's ranking updates, to mark on the charts.
CREATE TABLE IF NOT EXISTS google_updates (
  id TEXT PRIMARY KEY, title TEXT, started TEXT, ended TEXT) WITHOUT ROWID;

-- Short video clips. Times are UTC. A clip on two platforms is two posts.
CREATE TABLE IF NOT EXISTS clip_channels (
  platform TEXT, channel TEXT, id TEXT, url TEXT, PRIMARY KEY (platform, channel)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS clip_posts (
  platform TEXT, post TEXT, channel TEXT, title TEXT, url TEXT, posted TEXT, style TEXT, campaign TEXT,
  creator TEXT, approval TEXT, paid_out REAL,
  PRIMARY KEY (platform, post)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS clip_campaigns (
  campaign TEXT PRIMARY KEY, rate REAL, status TEXT, result TEXT, url TEXT) WITHOUT ROWID;
-- Every count, as it was read.
CREATE TABLE IF NOT EXISTS clip_counts (
  platform TEXT, post TEXT, at TEXT, views INTEGER, likes INTEGER, comments INTEGER,
  PRIMARY KEY (platform, post, at)) WITHOUT ROWID;
-- Made from the counts: views at the end of each day, and those gained on it. gained is
-- empty after the last count. Between two counts the views are spread evenly.
CREATE TABLE IF NOT EXISTS clip_days (
  platform TEXT, post TEXT, date TEXT, views REAL, gained REAL,
  PRIMARY KEY (platform, post, date)) WITHOUT ROWID;
-- The views a number of days after posting, only where it was counted around that time.
CREATE TABLE IF NOT EXISTS clip_ages (
  platform TEXT, post TEXT, age INTEGER, views REAL,
  PRIMARY KEY (platform, post, age)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS clip_channel_days (
  platform TEXT, channel TEXT, date TEXT, subscribers INTEGER, views INTEGER, videos INTEGER,
  PRIMARY KEY (platform, channel, date)) WITHOUT ROWID;
-- One row per post with its latest numbers, for the dashboard. liked_by: likes for each
-- 1,000 views, from the last count that had likes.
DROP VIEW IF EXISTS clip_list;
CREATE VIEW clip_list AS
WITH last AS (
  SELECT platform, post, MAX(at) AS counted, MAX(CASE WHEN likes IS NOT NULL THEN at END) AS liked
  FROM clip_counts WHERE views IS NOT NULL GROUP BY platform, post)
SELECT p.platform, p.post, p.channel, p.title, p.url, p.posted, p.style,
  CASE p.campaign WHEN '' THEN 'None' ELSE p.campaign END AS campaign, p.creator, p.approval, p.paid_out,
  k.rate, last.counted, n.views, l.likes, l.comments, 1000.0 * l.likes / NULLIF(l.views, 0) AS liked_by
FROM clip_posts p
LEFT JOIN last ON last.platform = p.platform AND last.post = p.post
LEFT JOIN clip_counts n ON n.platform = p.platform AND n.post = p.post AND n.at = last.counted
LEFT JOIN clip_counts l ON l.platform = p.platform AND l.post = p.post AND l.at = last.liked
LEFT JOIN clip_campaigns k ON k.campaign = p.campaign;

-- How each source did. site is empty for what covers all sites.
CREATE TABLE IF NOT EXISTS sources (
  source TEXT, site TEXT, added TEXT, tried TEXT, worked TEXT, error TEXT,
  PRIMARY KEY (source, site)) WITHOUT ROWID;

DROP VIEW IF EXISTS site_days;
CREATE VIEW site_days AS
SELECT d.site, d.date,
  CAST(julianday(d.date) - julianday(s.launched) AS INTEGER) AS day,
  CASE WHEN d.date <= s.google_until THEN COALESCE(g.clicks, 0) END AS google_clicks,
  CASE WHEN d.date <= s.google_until THEN COALESCE(g.impressions, 0) END AS google_impressions,
  g.position AS google_position,
  CASE WHEN d.date <= s.google_until THEN COALESCE(a.impressions, 0) END AS ai_impressions,
  CASE WHEN d.date <= s.google_until THEN COALESCE(a.clicks, 0) END AS ai_clicks,
  CASE WHEN d.date <= s.bing_until THEN COALESCE(b.clicks, 0) END AS bing_clicks,
  CASE WHEN d.date <= s.bing_until THEN COALESCE(b.impressions, 0) END AS bing_impressions,
  CASE WHEN d.date <= s.visits_until THEN COALESCE(v.visits, 0) END AS visits,
  CASE WHEN d.date <= s.visits_until THEN COALESCE(v.search_visits, 0) END AS search_visits,
  CASE WHEN d.date <= s.visits_until THEN COALESCE(v.views, 0) END AS views,
  CASE WHEN d.date <= s.visits_until THEN COALESCE(e.clicks, 0) END AS offer_clicks,
  i.pages, i.indexed
FROM days d
JOIN sites s ON s.site = d.site
LEFT JOIN google_days g ON g.site = d.site AND g.date = d.date AND g.surface = 'web'
LEFT JOIN google_days a ON a.site = d.site AND a.date = d.date AND a.surface = 'ai'
LEFT JOIN bing_days b ON b.site = d.site AND b.date = d.date
LEFT JOIN (SELECT site, date, SUM(visits) AS visits, SUM(views) AS views,
             SUM(CASE WHEN channel = 'Search' THEN visits ELSE 0 END) AS search_visits
           FROM visits GROUP BY site, date) v ON v.site = d.site AND v.date = d.date
LEFT JOIN (SELECT site, date, SUM(count) AS clicks FROM events
           WHERE kind = 'click' AND from_page GROUP BY site, date) e ON e.site = d.site AND e.date = d.date
LEFT JOIN index_days i ON i.site = d.site AND i.date = d.date;
"""


def now():
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def today():
    return datetime.datetime.now(datetime.UTC).date()


class Store:
    def __init__(self, path):
        # No WAL: Grafana mounts the folder read-only, and reading a WAL
        # database means writing next to it.
        self.db = sqlite3.connect(path, timeout=60, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = DELETE")
        self.db.execute("PRAGMA synchronous = NORMAL")

    def create(self):
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def copy(self):
        """The whole file as bytes, as it was between two changes.

        Only SQLite may read the file. If this program opened it itself, closing it
        again would drop every lock the program has on it, also the collector's in
        the middle of a change: that is how POSIX locks work."""
        return self.db.serialize()

    def rows(self, sql, *values):
        return [dict(row) for row in self.db.execute(sql, values)]

    def value(self, sql, *values):
        row = self.db.execute(sql, values).fetchone()
        return row[0] if row else None

    @contextlib.contextmanager
    def change(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def put(self, table, rows, *, clear=None):
        """Adds or replaces rows. `clear` is a (condition, values) pair for old rows
        to delete first, so that what a source no longer reports disappears."""
        rows = list(rows)
        with self.change() as db:
            if clear:
                db.execute(f"DELETE FROM {table} WHERE {clear[0]}", clear[1])
            if rows:
                columns = list(rows[0])
                db.executemany(
                    f"INSERT OR REPLACE INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                    [[row[column] for column in columns] for row in rows],
                )

    # ------------------------------------------------------------- sources
    def since(self, source, site, first, overlap):
        """The first day to ask for: `first` days ago the first time, later the last
        success minus `overlap` days, because sources correct recent days."""
        worked = self.value("SELECT worked FROM sources WHERE source = ? AND site = ?", source, site)
        start = today() - datetime.timedelta(days=first)
        if not worked:
            return start
        return max(start, datetime.date.fromisoformat(worked[:10]) - datetime.timedelta(days=overlap))

    def report(self, source, site, error=None):
        with self.change() as db:
            db.execute(
                """INSERT INTO sources (source, site, added, tried, worked, error) VALUES (?1, ?2, ?3, ?3, ?4, ?5)
                   ON CONFLICT DO UPDATE SET tried = ?3, worked = COALESCE(?4, worked), error = ?5""",
                (source, site, now(), None if error else now(), error),
            )

    # --------------------------------------------------------------- sites
    def add_site(self, site, **names):
        with self.change() as db:
            db.execute("INSERT OR IGNORE INTO sites (site) VALUES (?)", (site,))
            for column, name in names.items():
                db.execute(f"UPDATE sites SET {column} = ? WHERE site = ?", (name, site))

    def fill_days(self):
        """Finds each site's first day and how far each source has counted."""
        with self.change() as db:
            db.execute(
                """UPDATE sites SET launched = (SELECT MIN(date) FROM (
                     SELECT MIN(date) AS date FROM google_days WHERE site = sites.site AND impressions > 0
                     UNION ALL SELECT MIN(date) FROM visits WHERE site = sites.site
                     UNION ALL SELECT MIN(first_seen) FROM pages WHERE site = sites.site))"""
            )
            # Search engines need two to three days to count, so a day without a row
            # is a zero only once it is three days older than the last good answer.
            for column, source, table in (("google", "google", "google_days"), ("bing", "bing", "bing_days")):
                db.execute(
                    f"""UPDATE sites SET {column}_until = (
                          SELECT MAX(date) FROM (
                            SELECT date(worked, '-3 days') AS date FROM sources WHERE source = ? AND site = sites.site
                            UNION ALL SELECT MAX(date) FROM {table} WHERE site = sites.site))""",
                    (source,),
                )
            db.execute(
                """UPDATE sites SET visits_until = CASE WHEN zone IS NOT NULL THEN
                     (SELECT date(worked) FROM sources WHERE source = 'visits' AND site = '') END"""
            )
            db.execute(
                """INSERT OR IGNORE INTO days
                   WITH RECURSIVE every(site, date) AS (
                     SELECT site, launched FROM sites WHERE launched IS NOT NULL
                     UNION ALL SELECT site, date(date, '+1 day') FROM every WHERE date < ?)
                   SELECT site, date FROM every""",
                (today().isoformat(),),
            )
