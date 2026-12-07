from datetime import UTC, datetime

from app.ingest.discover import feed_links
from app.ingest.feeds import _duration, media_of, parse_entries
from app.ingest.mediathek import to_entries
from app.media.transcripts import parse_subtitles, parse_ttml, parse_vtt


def test_vtt_rolling_captions_deduplicated():
    vtt = """WEBVTT
Kind: captions
Language: de

00:00:00.000 --> 00:00:02.000
Guten Abend, meine<00:00:01.000><c> Damen</c>

00:00:02.000 --> 00:00:04.000
Guten Abend, meine Damen
und Herren

00:00:04.000 --> 00:00:06.000
und Herren
"""
    assert parse_vtt(vtt) == "Guten Abend, meine Damen und Herren"


def test_ttml():
    ttml = '<tt><body><div><p begin="1">Hier ist das Erste<br/>Deutsche Fernsehen</p><p>mit der &quot;tagesschau&quot;.</p></div></body></tt>'
    assert parse_ttml(ttml) == 'Hier ist das Erste Deutsche Fernsehen mit der "tagesschau".'
    assert parse_subtitles(ttml).startswith("Hier ist")


def test_duration():
    assert _duration("1:02:03") == 3723 and _duration("62:03") == 3723 and _duration("90") == 90 and _duration(None) is None


def test_media_of_youtube_and_podcast():
    yt = media_of({"yt_videoid": "abc", "media_thumbnail": [{"url": "https://i.ytimg.com/x.jpg"}]})
    assert yt["media_type"] == "video" and yt["media_url"].endswith("v=abc") and yt["image_url"] == "https://i.ytimg.com/x.jpg"
    pod = media_of({"enclosures": [{"href": "https://x/a.mp3", "type": "audio/mpeg"}], "itunes_duration": "45:00"}, feed_image="https://x/cover.jpg")
    assert pod == {"image_url": "https://x/cover.jpg", "media_type": "audio", "media_url": "https://x/a.mp3", "duration_s": 2700}
    art = media_of({"media_content": [{"url": "https://x/p.jpg", "medium": "image"}]}, feed_image="https://x/logo.png")
    assert art["media_type"] == "text" and art["image_url"] == "https://x/p.jpg"


def test_parse_entries_image_from_enclosure():
    rss = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>
    <item><title>Hallo Welt</title><link>https://ex.org/a?utm_source=x</link><pubDate>Sat, 06 Dec 2026 10:00:00 GMT</pubDate>
    <enclosure url="https://ex.org/bild.jpg" type="image/jpeg" length="1"/></item></channel></rss>"""
    e = parse_entries(rss, datetime(2026, 12, 6, 12, tzinfo=UTC))[0]
    assert e["url"] == "https://ex.org/a" and e["image_url"] == "https://ex.org/bild.jpg" and e["media_type"] == "text"


def test_feed_links():
    html = '<head><link rel="alternate" type="application/rss+xml" href="/feed/"><link rel="stylesheet" href="x.css"></head>'
    assert feed_links(html, "https://ex.org/start") == ["https://ex.org/feed/"]


def test_mediathek_entries_prefer_subtitles():
    res = [
        {"url_website": "https://ard/v1", "title": "20:00 Uhr", "topic": "tagesschau", "timestamp": 1796547600, "duration": 900,
         "url_subtitle": "https://ard/ut.xml", "url_video_low": "https://ard/v.mp4", "description": "Themen"},
        {"url_website": "https://ard/v2", "title": "kurz", "topic": "tagesschau", "timestamp": 1796547600, "duration": 60, "url_subtitle": ""},
    ]
    e = to_entries(res, min_duration=300)
    assert len(e) == 1 and e[0]["media_url"] == "https://ard/ut.xml" and e[0]["title"] == "tagesschau: 20:00 Uhr"


def test_pick_track_prefers_manual_then_orig():
    from app.media.transcripts import pick_track

    info = {"subtitles": {"de": [{"ext": "json3", "url": "j"}, {"ext": "vtt", "url": "m"}]},
            "automatic_captions": {"de-orig": [{"ext": "vtt", "url": "a"}], "fr": [{"ext": "vtt", "url": "x"}]}}
    assert pick_track(info, "de") == ("de", "m")
    assert pick_track({"automatic_captions": info["automatic_captions"]}, "de") == ("de-orig", "a")
    assert pick_track({"automatic_captions": {"fr": [{"ext": "vtt", "url": "x"}]}}, "de") is None


def test_next_run_and_plan():
    from datetime import UTC, datetime

    from app.media.transcripts import _plan, next_run

    now = datetime(2026, 12, 7, 1, 3, 20, tzinfo=UTC)
    assert next_run(now, 10, None) == datetime(2026, 12, 7, 1, 4, tzinfo=UTC)
    assert next_run(now, 10, datetime(2026, 12, 7, 1, 0, 5, tzinfo=UTC)) == datetime(2026, 12, 7, 1, 10, tzinfo=UTC)
    assert next_run(now, 30, datetime(2026, 12, 7, 0, 20, tzinfo=UTC)) == datetime(2026, 12, 7, 1, 4, tzinfo=UTC)
    kw = dict(yt_block=None, whisper_enabled=True, whisper_left=30.0)
    assert _plan("youtube", None, False, **kw) == ("YouTube-Untertitel", True)
    assert _plan("youtube", None, False, **{**kw, "yt_block": "Google-Anmeldung abgelaufen"}) == ("Google-Anmeldung abgelaufen", False)
    assert _plan("mediathek", "https://x/sub/ebutt/123", True, **kw)[0] == "Untertitel der Sendung"
    assert _plan("rss", "https://x/a.m3u8", False, **kw)[1] is True  # wird übersprungen, bleibt nicht hängen
    assert _plan("podcast", "https://x/a.mp3", True, **{**kw, "whisper_left": 0})[1] is False
    assert _plan("podcast", "https://x/a.mp3", True, **kw) == ("Whisper (lokal)", True)


def test_due_respects_interval():
    from datetime import UTC, datetime

    from app.db.models import LlmSettings
    from app.media.transcripts import due

    cfg = LlmSettings(transcribe_every_min=10, transcript_run={"started_at": "2026-12-07T01:00:04+00:00"})
    assert not due(cfg, datetime(2026, 12, 7, 1, 5, tzinfo=UTC))
    assert due(cfg, datetime(2026, 12, 7, 1, 10, tzinfo=UTC))  # Minutentakt: 30 s Spielraum
    assert due(LlmSettings(transcribe_every_min=10, transcript_run={}), datetime(2026, 12, 7, 1, 5, tzinfo=UTC))
