"""The list of a site's pages, from its own sitemap."""

import urllib.parse
import xml.etree.ElementTree

from net import Problem, fetch
from sites import page_name, path_of, site_of
from store import today

MAX_FILES = 50


def read(url):
    """The entries of one sitemap file: (is it an index, [(address, lastmod)])."""
    try:
        root = xml.etree.ElementTree.fromstring(fetch(url, what="Sitemap"))
    except xml.etree.ElementTree.ParseError:
        raise Problem("Sitemap: not valid XML") from None
    entries = []
    for item in root:
        fields = {child.tag.rpartition("}")[2]: (child.text or "").strip() for child in item}
        if fields.get("loc"):
            entries.append((fields["loc"], fields.get("lastmod", "")[:10] or None))
    return root.tag.endswith("sitemapindex"), entries


def pages_of(site):
    """{address: lastmod} for every page. robots.txt says where the sitemap is."""
    robots = fetch(f"https://{site}/robots.txt", what="robots.txt").decode("utf-8", "replace")
    waiting = [
        line.split(":", 1)[1].strip() for line in robots.splitlines() if line.lower().startswith("sitemap:")
    ] or [f"https://{site}/sitemap.xml"]
    pages, seen = {}, set()
    while waiting:
        url = waiting.pop()
        # Only the site's own files: a sitemap could name any address.
        if url in seen or urllib.parse.urlsplit(url).scheme != "https" or site_of(url) != site:
            continue
        seen.add(url)
        if len(seen) > MAX_FILES:
            raise Problem(f"Sitemap: more than {MAX_FILES} files")
        is_index, entries = read(url)
        if is_index:
            waiting += [address for address, _ in entries]
        else:
            pages |= {address: lastmod for address, lastmod in entries if site_of(address) == site}
    return pages


def collect(store, site):
    pages, day = pages_of(site), today().isoformat()
    if not pages:
        raise Problem("Sitemap: no pages")
    with store.change() as db:
        db.execute("UPDATE pages SET gone = COALESCE(gone, ?) WHERE site = ?", (day, site))
        db.executemany(
            """INSERT INTO pages (site, path, url, name, first_seen, lastmod) VALUES (?1, ?2, ?3, ?4, ?5, ?6)
               ON CONFLICT DO UPDATE SET url = ?3, name = ?4, lastmod = ?6, gone = NULL""",
            [(site, path_of(url), url, page_name(path_of(url)), day, lastmod) for url, lastmod in pages.items()],
        )
