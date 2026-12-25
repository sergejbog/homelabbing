"""One name per site, whatever each source calls it."""

import hashlib
import re
import urllib.parse


def site_of(name):
    """example.com, from sc-domain:example.com, https://www.example.com/ or www.example.com."""
    name = name.removeprefix("sc-domain:")
    if "://" in name:
        name = urllib.parse.urlsplit(name).netloc
    return name.split(":")[0].lower().strip("/").removeprefix("www.")


def path_of(url):
    """/guides/zfs/, from https://example.com/guides/zfs/?a=b#c."""
    return urllib.parse.urlsplit(url).path or "/"


def page_name(path):
    """The name a site's events use for a page: guides-zfs, or home. The sites
    shorten long ones to 50 characters in the same way."""
    name = re.sub(r"[^a-z0-9]+", "-", path, flags=re.I).strip("-") or "home"
    if len(name) <= 50:
        return name
    return f"{name[:41]}-{hashlib.sha256(path.encode()).hexdigest()[:8]}"
