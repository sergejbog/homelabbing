# site-stats: search and visitor numbers of my websites

Collects what Google, Bing and Cloudflare know about each website and keeps
it, for the **Websites** dashboards in Grafana (`services/grafana`). It does
the same for short video clips, for the dashboard **Clips**. Komodo stack
`site-stats` deploys this folder. It has no web page of its own, only a
[copy of its data](#a-copy-of-the-data) to download.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `site-stats` | `python:3.13-alpine`, pinned by digest | 65503 | `proxy`, `egress` (10.91.5.0/24) | `/srv/site-stats/site-stats.db` |

- **No website is named in this repository**, because it is public. The
  program finds the websites through the accounts.
- **Why a file and not live queries:** Google keeps 16 months, Cloudflare
  one to six months, and Mimir here 30 days. The file keeps everything, so a
  new website can be compared with an old one at the same age.
- It runs at start and at 00:20, 06:20, 12:20 and 18:20, and asks again for
  the last days, because the sources correct them. Standard library only,
  about 16 MB of memory when idle.

## What it collects

| From | What |
|---|---|
| Google Search Console | Clicks, impressions and position by day, page, phrase, country and device; impressions in AI answers; whether each page is in the index |
| PageSpeed Insights | Speed, SEO and accessibility scores of each page, about once a week |
| Bing Webmaster Tools | Clicks and impressions, phrases, pages in the index, crawling |
| Cloudflare Web Analytics | Visits by page, source, country and device; Core Web Vitals |
| Cloudflare | Requests of verified crawlers (search engines, AI) and the errors they got |
| Cloudflare Analytics Engine | Clicks on offers and uses of tools, which the websites write to the dataset `site_events` |
| Google's status page | Ranking updates, shown as grey bands in the charts |
| A JSON file in a private GitHub repository | Every video clip with its channel, style and paid campaign, and the views that were counted there |
| YouTube Data API | Views, likes and comments of those clips on YouTube, and the subscribers of the channels |

Good to know when reading the numbers:

- Google and Bing are two to three days behind. Days they haven't counted yet
  are empty, not zero.
- Cloudflare counts every visit and crawler request of a small website, but
  only if it is asked for a week or less at a time, so the program does that.
  For a busy website it counts a sample.
- Cloudflare's own "unique visitors" of a zone aren't used: most of those
  requests are bots looking for holes. Visits come from Web Analytics, which
  runs in the browser.

## Video clips

`app/clips.py` reads one file that the program that posts the clips writes
once a day. The top of `clips.py` shows its form. No channel is named here:
the address of the file is a secret too.

- **YouTube is asked at every run**, because one count a day is little for a
  clip that gets most of its views on the first one. TikTok and Instagram have
  no simple way to ask, so their numbers are as old as the file.
- A count is never deleted. A clip that is no longer in the file disappears
  from the dashboard, and is back with its history if the file has it again.
- The views of a day are worked out from the counts before and after it. If
  they are days apart, the views are spread evenly between them.
- "After 3 days" is only filled for a clip that was counted around that time.
- Without `CLIPS_URL` and `CLIPS_TOKEN` the clips are skipped.

## Add a website

Nothing changes here. Once these are done, it appears at the next run:

1. Search Console: add the property (type Domain), then add the service
   account under Settings > Users and permissions, as a restricted user.
   For a new service account it can answer "email not found": a known fault at
   Google, seen since April 2026. Try again after a few hours.
2. Bing Webmaster Tools: add the website, or import it from Search Console.
3. Cloudflare: the zone in the same account, with Web Analytics on. The token
   must cover all zones.

The website also needs a sitemap, named in its `robots.txt`: that is the list
of pages to check.

## Keys

Infisical, Homelab > prod > folder `/site-stats`. The deploy needs all six.

- **`CLOUDFLARE_API_TOKEN`**: My Profile > API Tokens > Create Custom Token.
  Permissions: Account > Account Analytics > Read, Zone > Analytics > Read,
  Zone > Zone > Read. Zone resources: all zones of the account.
- **`BING_API_KEY`**: Bing Webmaster Tools > Settings > API access. Bing has no
  read-only key: this one can also change the websites in Bing. It is part of
  the address of each request, so error messages here never show addresses.
- **`GOOGLE_SERVICE_ACCOUNT`**: the whole JSON key file of a service account.
  In a Google Cloud project, enable the **Google Search Console API** and the
  **PageSpeed Insights API**, create a service account without any role, and
  add a JSON key. It can only see the properties it was added to. If the index
  checks fail with 403, make it a full user of the property.
- **`CLIPS_URL`**: `https://api.github.com/repos/<owner>/<repository>/contents/<path of the file>`.
- **`CLIPS_TOKEN`**: a fine-grained GitHub token for only that repository, with
  Contents > Read-only. **The owner of the repository has to make it**: such a
  token can't reach a repository that somebody else shared with you. It ends
  after the chosen time, and then the source `clips` fails with 401.
- **`YOUTUBE_API_KEY`**: in the same Google Cloud project, enable the **YouTube
  Data API v3**, then Credentials > Create credentials > API key, restricted to
  that API. It only reads public numbers. A run needs two or three requests of
  the 10,000 a day.

After changing a key: deploy, then restart the stack.

## First deploy

1. On the Pi, **before** Grafana is deployed. Otherwise Docker makes the
   folder for root and the collector can't write to it:

   ```sh
   sudo install -d -o 65503 -g 65503 -m 0755 /srv/site-stats
   ```

   Grafana runs as another user and only reads it, so others may read it.
2. The six keys in Infisical.
3. In Komodo, run the resource sync, then deploy `site-stats`, `traefik`,
   `grafana`, `uptime-kuma` and `glance`.
4. `docker logs site-stats` shows each source with `ok` or its error. The same
   list is at the bottom of the dashboard **All websites**.

## A copy of the data

`https://stats.pi.sniperoo.app/site-stats.db`, tailnet only, behind the Pi's
Traefik (`services/traefik/dynamic/site-stats.yaml`), gives the whole SQLite
file as it is at that moment, for work on another computer:

```sh
curl --fail --compressed --etag-save stats.etag --etag-compare stats.etag \
  -o site-stats.db https://stats.pi.sniperoo.app/site-stats.db
```

- It is zipped on the way if the client accepts gzip. With the `ETag` of the
  last download, an unchanged file is answered with 304 and not sent again.
- There is no login: every device on the tailnet that may use the Pi's
  websites can read it, and so can the containers on the `proxy` network.
- SQLite makes the copy (`serialize()`). The program must never open the file
  itself: closing it would drop the collector's locks in the middle of a change.
- The copy is made in memory, about twice the size of the file. If the file
  grows past 40 MB, raise `mem_limit` or copy to a disk with `backup()`.

## Backups

The nightly copy of `/srv` includes the file. The program doesn't write between
03:00 and 05:00, so the copy is whole and needs no dump job.

## Alerts

`/health` answers 503 when a source hasn't worked for two days. Uptime Kuma
checks it.

## Tests

```sh
python -m unittest discover -s services/site-stats/tests
```
