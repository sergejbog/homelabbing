"""Short video clips: every post with its channel, campaign and style, and how its views grow.

The posts come from one JSON file in a private GitHub repository. Whoever makes
the clips writes it, so nothing here knows how they are kept there. YouTube is
also asked directly, because the file is only written once a day.

    channels   {channel, platform, id, url}
    campaigns  {campaign, rate, status, result, url}      rate: dollars for 1,000 views
    posts      {platform, id, channel, title, url, posted, style, campaign, creator, approval, paid_out}
    counts     [platform, id, at, views, likes, comments]
"""

import datetime
import itertools
import json
import urllib.parse

from net import Problem, fetch, fetch_json
from store import now, today

YOUTUBE = "https://www.googleapis.com/youtube/v3/"
AT_ONCE = 50  # ids that YouTube takes in one request
AGES = (1, 2, 3, 7, 14, 30)  # days after posting, to compare clips at the same age


def moment(text):
    return datetime.datetime.fromisoformat(text).astimezone(datetime.UTC)


def money(text):
    """2.5, from "$2.50" or "2.50". None if there is no number."""
    try:
        return float(str(text).strip().lstrip("$").replace(",", ""))
    except ValueError:
        return None


def collect(store, address, token):
    """Takes over the file. Counts are added, never deleted: YouTube's own ones are only here."""
    if not address.startswith("https://"):
        raise Problem("CLIPS_URL is not an https address")  # before anything puts it into an error
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github.raw+json"}
    answer = fetch(address, headers=headers, what="GitHub")
    try:
        data = json.loads(answer)
        posts = [
            {
                "platform": post["platform"],
                "post": post["id"],
                "channel": post["channel"],
                "title": post["title"],
                "url": post["url"],
                "posted": moment(post["posted"]).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "style": post["style"],
                "campaign": post["campaign"],
                "creator": post["creator"],
                "approval": post["approval"],
                "paid_out": money(post["paid_out"]),
            }
            for post in data["posts"]
        ]
        channels = [
            {"platform": entry["platform"], "channel": entry["channel"], "id": entry["id"], "url": entry["url"]}
            for entry in data["channels"]
        ]
        campaigns = [{key: entry[key] for key in ("campaign", "rate", "status", "result", "url")} for entry in data["campaigns"]]
        counts = [dict(zip(("platform", "post", "at", "views", "likes", "comments"), count, strict=True)) for count in data["counts"]]
    except (ValueError, KeyError, TypeError) as error:
        raise Problem(f"the file with the clips has another form: {error.__class__.__name__} {error}"[:300]) from None
    store.put("clip_posts", posts, clear=("1", ()))
    store.put("clip_channels", channels, clear=("1", ()))
    store.put("clip_campaigns", campaigns, clear=("1", ()))
    store.put("clip_counts", counts)


def ask(key, resource, ids, part):
    """Entries of YouTube's API. The key goes into a header, so it is in no address."""
    for start in range(0, len(ids), AT_ONCE):
        query = urllib.parse.urlencode({"part": part, "id": ",".join(ids[start : start + AT_ONCE]), "maxResults": AT_ONCE})
        answer = fetch_json(f"{YOUTUBE}{resource}?{query}", headers={"X-Goog-Api-Key": key}, what="YouTube " + resource)
        yield from answer.get("items", [])


def number(value):
    return None if value is None else int(value)


def youtube(store, key):
    """The views of every public video now, and the subscribers of each channel."""
    at = now()
    ids = [row["post"] for row in store.rows("SELECT post FROM clip_posts WHERE platform = 'youtube' ORDER BY post")]
    # A planned video is private until its time, so YouTube leaves it out of the answer.
    store.put(
        "clip_counts",
        [
            {
                "platform": "youtube",
                "post": video["id"],
                "at": at,
                "views": int(video["statistics"]["viewCount"]),
                "likes": number(video["statistics"].get("likeCount")),
                "comments": number(video["statistics"].get("commentCount")),
            }
            for video in ask(key, "videos", ids, "statistics")
            if "viewCount" in video["statistics"]
        ],
    )
    names = {row["id"]: row["channel"] for row in store.rows("SELECT id, channel FROM clip_channels WHERE platform = 'youtube'")}
    store.put(
        "clip_channel_days",
        [
            {
                "platform": "youtube",
                "channel": names[entry["id"]],
                "date": at[:10],
                "subscribers": number(entry["statistics"].get("subscriberCount")),
                "views": number(entry["statistics"].get("viewCount")),
                "videos": number(entry["statistics"].get("videoCount")),
            }
            for entry in ask(key, "channels", sorted(names), "statistics")
        ],
    )


def views_at(points, second):
    """The views at a moment, on a straight line between the counts before and after
    it. After the last count: that one."""
    for (before, low), (after, high) in itertools.pairwise(points):
        if before <= second <= after:
            return low if after == before else low + (high - low) * (second - before) / (after - before)
    return points[-1][1]


def fill(store):
    """One row per post and day, and the views of each post at the same ages."""
    counts = {}
    for row in store.rows("SELECT platform, post, at, views FROM clip_counts WHERE views IS NOT NULL ORDER BY at"):
        counts.setdefault((row["platform"], row["post"]), []).append((moment(row["at"]).timestamp(), row["views"]))
    days, ages, current = [], [], moment(now()).timestamp()
    for post in store.rows("SELECT platform, post, posted FROM clip_posts"):
        name = {"platform": post["platform"], "post": post["post"]}
        posted = moment(post["posted"]).timestamp()
        points = [(posted, 0)]
        for second, views in counts.get((post["platform"], post["post"]), []):
            if second > posted:  # a platform sometimes takes views back; that is no negative day
                points.append((second, max(views, points[-1][1])))
        if len(points) == 1:
            continue  # not public yet, or never counted
        last, date = points[-1][0], moment(post["posted"]).date()
        while date <= today():
            begin = datetime.datetime.combine(date, datetime.time(), datetime.UTC).timestamp()
            end = min(begin + 86400, current)
            days.append(
                {
                    **name,
                    "date": date.isoformat(),
                    "views": views_at(points, max(end, posted)),
                    # Nobody knows yet what happened after the last count.
                    "gained": views_at(points, max(end, posted)) - views_at(points, max(begin, posted)) if begin < last else None,
                }
            )
            date += datetime.timedelta(days=1)
        for age in AGES:
            second = posted + age * 86400
            around = next(((a[0], b[0]) for a, b in itertools.pairwise(points) if a[0] <= second <= b[0]), None)
            # A line between two counts that are far apart says nothing about the days in between.
            if around and around[1] - around[0] <= max(1.5, age / 2) * 86400:
                ages.append({**name, "age": age, "views": views_at(points, second)})
    store.put("clip_days", days, clear=("1", ()))
    store.put("clip_ages", ages, clear=("1", ()))
