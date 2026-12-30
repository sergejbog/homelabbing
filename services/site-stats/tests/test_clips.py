"""python -m unittest discover -s services/site-stats/tests"""

import datetime
import json
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))
import clips
import main
import net
from test_site_stats import WithStore, day

POST = {
    "platform": "youtube", "id": "abc", "row": "1", "url": "https://video.example/abc", "channel": "One", "title": "A clip",
    "posted": "2026-01-01T12:00:00Z", "style": "big", "campaign": "A game", "creator": "Somebody", "approval": "approved",
    "paid_out": "$2.50", "currency": "USD",
}  # fmt: skip
FILE = {
    "channels": [{"channel": "One", "platform": "youtube", "id": "UC1", "url": "https://video.example/one"}],
    "campaigns": [{"campaign": "A game", "rate": 1.5, "status": "joined", "result": "", "url": ""}],
    "posts": [POST],
    "counts": [["youtube", "abc", "2026-01-02T12:00:00Z", 100, 3, None]],
}


def hours_ago(hours):
    moment = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=hours)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


class Clips(WithStore):
    def collect(self, **changes):
        with mock.patch.object(clips, "fetch", return_value=json.dumps(FILE | changes).encode()) as fetch:
            clips.collect(self.store, "https://api.example/file", "SECRET")
        return fetch

    def test_the_file_is_taken_over(self):
        fetch = self.collect()
        self.assertEqual(fetch.call_args.kwargs["headers"]["Authorization"], "Bearer SECRET")
        post = self.store.rows("SELECT * FROM clip_posts")[0]
        self.assertEqual((post["post"], post["style"], post["paid_out"]), ("abc", "big", 2.5))
        self.assertEqual(self.store.value("SELECT rate FROM clip_campaigns"), 1.5)

    def test_the_address_is_never_in_an_error(self):
        with self.assertRaises(net.Problem) as caught:
            clips.collect(self.store, "private.example/file", "SECRET")
        self.assertEqual(str(caught.exception), "CLIPS_URL is not an https address")

    def test_posts_that_are_gone_disappear_but_counts_stay(self):
        self.collect()
        self.collect(posts=[], counts=[])
        self.assertIsNone(self.store.value("SELECT post FROM clip_posts"))
        self.assertEqual(self.store.value("SELECT views FROM clip_counts"), 100)

    def test_another_form_is_a_problem_and_changes_nothing(self):
        self.collect()
        for changes in ({"posts": [{"id": "x"}]}, {"counts": [["youtube", "abc"]]}, {"campaigns": None}):
            with self.assertRaisesRegex(net.Problem, "another form"):
                self.collect(**changes)
        self.assertEqual(self.store.value("SELECT title FROM clip_posts"), "A clip")

    def test_youtube(self):
        self.collect(posts=[POST, POST | {"id": "planned"}, POST | {"id": "elsewhere", "platform": "tiktok"}])
        answers = {
            # A planned video is missing, and likes can be hidden.
            "videos": {"items": [{"id": "abc", "statistics": {"viewCount": "120", "commentCount": "2"}}]},
            "channels": {"items": [{"id": "UC1", "statistics": {"subscriberCount": "7", "viewCount": "900", "videoCount": "3"}}]},
        }
        asked = []

        def answer(url, headers, what):
            asked.append(url)
            self.assertEqual(headers, {"X-Goog-Api-Key": "SECRET"})
            return answers[what.split()[1]]

        with mock.patch.object(clips, "fetch_json", side_effect=answer):
            clips.youtube(self.store, "SECRET")
        self.assertIn("id=abc%2Cplanned&", asked[0])
        self.assertNotIn("SECRET", "".join(asked))
        latest = self.store.rows("SELECT views, likes, comments FROM clip_counts ORDER BY at DESC LIMIT 1")
        self.assertEqual(latest, [{"views": 120, "likes": None, "comments": 2}])
        self.assertEqual(self.store.rows("SELECT channel, date, subscribers FROM clip_channel_days"),
                         [{"channel": "One", "date": day(0), "subscribers": 7}])  # fmt: skip

    def test_many_videos_are_asked_in_parts(self):
        with mock.patch.object(clips, "fetch_json", return_value={"items": [1]}) as fetch:
            self.assertEqual(list(clips.ask("key", "videos", [str(n) for n in range(101)], "statistics")), [1, 1, 1])
        self.assertEqual(fetch.call_count, 3)

    def test_money(self):
        self.assertEqual([clips.money(text) for text in ("", None, "2", "$1,200.50", "later")], [None, None, 2.0, 1200.5, None])

    def days(self, posted, *counts):
        self.collect(posts=[POST | {"posted": posted}], counts=[["youtube", "abc", at, views, None, None] for at, views in counts])
        clips.fill(self.store)
        return {row["date"]: (row["views"], row["gained"]) for row in self.store.rows("SELECT * FROM clip_days")}

    def test_views_between_two_counts_are_spread_evenly(self):
        noon = f"{day(4)}T12:00:00Z"
        days = self.days(noon, (f"{day(2)}T12:00:00Z", 480))
        self.assertEqual([days[day(ago)] for ago in (4, 3, 2)], [(120, 120), (360, 240), (480, 120)])
        self.assertEqual([days[day(ago)] for ago in (1, 0)], [(480, None), (480, None)])  # nobody has counted since

    def test_views_that_are_taken_back_are_no_negative_day(self):
        midnight = f"{day(3)}T00:00:00Z"
        days = self.days(midnight, (f"{day(2)}T00:00:00Z", 50), (f"{day(1)}T00:00:00Z", 40))
        self.assertEqual([days[day(ago)] for ago in (3, 2)], [(50, 50), (50, 0)])

    def test_a_planned_or_uncounted_post_has_no_days(self):
        self.assertEqual(self.days(hours_ago(48)), {})
        self.assertEqual(self.days(hours_ago(-48), (hours_ago(1), 0)), {})

    def test_the_same_age(self):
        self.days("2026-01-01T00:00:00Z", ("2026-01-02T00:00:00Z", 10), ("2026-01-03T00:00:00Z", 30), ("2026-01-20T00:00:00Z", 200))
        ages = {row["age"]: row["views"] for row in self.store.rows("SELECT age, views FROM clip_ages")}
        self.assertEqual(ages, {1: 10, 2: 30})  # 17 days without a count say nothing about day 3, 7 and 14

    def test_the_list_has_the_latest_numbers(self):
        counts = [["youtube", "abc", f"2026-01-0{n}T12:00:00Z", *numbers] for n, numbers in ((2, (100, 3, 1)), (3, (200, None, None)))]
        self.collect(posts=[POST, POST | {"id": "new", "campaign": ""}], counts=counts)
        first, second = self.store.rows("SELECT * FROM clip_list ORDER BY post")
        # Not every count has likes: they are compared with the views of their own moment.
        self.assertEqual((first["views"], first["likes"], first["liked_by"], first["rate"]), (200, 3, 30, 1.5))
        self.assertEqual((second["views"], second["campaign"], second["rate"]), (None, "None", None))

    def test_only_with_an_address_and_a_token(self):
        with mock.patch.object(main, "secret", side_effect=lambda name: None if name == "CLIPS_TOKEN" else "x"):
            main.Run(self.store).clips()
        self.assertEqual(self.store.rows("SELECT * FROM sources"), [])


if __name__ == "__main__":
    unittest.main()
