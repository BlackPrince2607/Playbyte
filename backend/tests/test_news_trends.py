from datetime import UTC, datetime
from pathlib import Path

from scripts.content_gen.news_trends import (
    clean_headline,
    parse_rss_items,
    refresh_live_trends,
    trailer_polls,
    trailer_title,
    trends_from_headlines,
)

RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel>
  <item>
    <title>India name squad for New Zealand T20 series - Cricbuzz</title>
    <link>https://example.com/1</link>
    <pubDate>Fri, 18 Dec 2026 10:00:00 GMT</pubDate>
  </item>
  <item>
    <title>Old leftover from last month</title>
    <pubDate>Mon, 01 Nov 2026 10:00:00 GMT</pubDate>
  </item>
</channel></rss>
"""


def test_parse_rss_items_reads_titles() -> None:
    rows = parse_rss_items(RSS)
    assert rows[0]["title"].startswith("India name squad")


def test_trends_from_headlines_drops_stale_and_sets_expiry() -> None:
    now = datetime(2026, 12, 19, tzinfo=UTC)
    rows = trends_from_headlines("cricket", parse_rss_items(RSS), now=now)
    assert len(rows) == 1
    assert rows[0]["topic"] == "India name squad for New Zealand T20 series"
    assert rows[0]["source"] == "rss"
    assert "trivia" not in rows[0]["allowedAngles"]
    # Cricket validity is 24 hours from the headline publication time.
    assert rows[0]["expiresAt"].startswith("2026-12-19T10:00:00")
    assert rows[0]["sourceReference"] == "https://example.com/1"
    # 72h window still keeps a Friday headline on Saturday.
    assert trends_from_headlines("cricket", parse_rss_items(RSS), now=now)


def test_rss_trailer_keeps_youtube_url() -> None:
    xml = """<?xml version="1.0"?><rss version="2.0"><channel>
      <item>
        <title>King official trailer drops tonight</title>
        <link>https://example.com/king</link>
        <description>Watch https://www.youtube.com/watch?v=dQw4w9WgXcQ now</description>
        <pubDate>Fri, 18 Dec 2026 10:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""
    rows = trends_from_headlines("bollywood", parse_rss_items(xml), now=datetime(2026, 12, 19, tzinfo=UTC))
    assert rows[0]["videoUrl"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert trailer_title("King official trailer drops tonight") == "King"


def test_refresh_live_trends_writes_category_files(tmp_path: Path) -> None:
    now = datetime(2026, 12, 19, tzinfo=UTC)

    def fake_fetch(url: str) -> str:
        return RSS

    counts = refresh_live_trends(folder=tmp_path, now=now, fetch=fake_fetch)
    assert counts["cricket"] >= 1
    written = (tmp_path / "cricket.json").read_text(encoding="utf-8")
    assert "India name squad" in written
    assert clean_headline("Hello world title here - ESPN") == "Hello world title here"


def test_trailer_polls_use_a_short_title_and_video(tmp_path: Path) -> None:
    now = datetime(2026, 12, 19, tzinfo=UTC)
    (tmp_path / "bollywood.json").write_text(
        """{"category":"bollywood","trends":[{
          "trendId":"rss-bollywood-king",
          "topic":"King official trailer drops tonight",
          "videoUrl":"https://www.youtube.com/watch?v=dQw4w9WgXcQ",
          "expiresAt":"2026-12-21T00:00:00Z",
          "source":"rss"
        }]}""",
        encoding="utf-8",
    )
    polls = trailer_polls(folder=tmp_path, now=now)
    assert polls[0]["prompt"] == "Did you like the 'King' trailer?"
    assert polls[0]["promptVideoUrl"].endswith("dQw4w9WgXcQ")
    assert polls[0]["options"] == ["Loved it!", "Not for me"]
    assert polls[1]["contentLang"] == "hi"
    assert "King" in polls[1]["prompt"]
