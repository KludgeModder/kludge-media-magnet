"""Unit tests for lyrics parsing and multi-source resolution."""

import requests

from music_magnet.lyrics import (
    parse_lrc,
    parse_vtt_or_srt,
    parse_youtube_json3,
    resolve_lyrics,
)


def test_parse_youtube_json3_builds_clean_lrc_txt_and_srt():
    payload = {
        "events": [
            {"tStartMs": 0, "dDurationMs": 10000, "id": 1},
            {"tStartMs": 1200, "dDurationMs": 2500, "segs": [{"utf8": ">> I thought that"}]},
            {"tStartMs": 3700, "dDurationMs": 300, "aAppend": 1, "segs": [{"utf8": "\n"}]},
            {"tStartMs": 4000, "dDurationMs": 2000, "segs": [{"utf8": "[music]"}]},
            {
                "tStartMs": 7720,
                "dDurationMs": 3000,
                "segs": [{"utf8": "wonder"}, {"utf8": " what they think"}],
            },
        ]
    }
    synced, lrc, plain, srt = parse_youtube_json3(payload)
    assert synced == [(1200, "I thought that"), (7720, "wonder what they think")]
    assert "[00:01.20] I thought that" in lrc
    assert "[00:07.72] wonder what they think" in lrc
    assert plain == "I thought that\nwonder what they think"
    assert "[music]" not in plain
    assert "00:00:01,200 --> " in srt


def test_parse_vtt_and_lrc():
    vtt = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.500\n"
        "First line\n\n"
        "00:00:04.000 --> 00:00:06.000\n"
        "[Music]\n\n"
        "00:00:07.250 --> 00:00:09.000\n"
        "Second line\n"
    )
    synced, lrc, plain, _ = parse_vtt_or_srt(vtt)
    assert synced == [(1000, "First line"), (7250, "Second line")]
    assert plain == "First line\nSecond line"

    lrc_parsed, lrc_plain = parse_lrc("[ar:Sample Artist]\n[00:12.34] Hello world\n[00:15.00] Line two")
    assert lrc_parsed == [(12340, "Hello world"), (15000, "Line two")]
    assert lrc_plain == "Hello world\nLine two"


def test_resolve_lyrics_priority(monkeypatch):
    class FakeResp:
        def __init__(self, status_code, json_data=None, text=""):
            self.status_code = status_code
            self._json = json_data
            self.text = text

        def json(self):
            return self._json

    class FakeSession(requests.Session):
        def get(self, url, **kwargs):
            if "manual" in url:
                return FakeResp(
                    200,
                    {"events": [{"tStartMs": 1000, "dDurationMs": 2000, "segs": [{"utf8": "Manual lyric"}]}]},
                )
            if "auto" in url:
                return FakeResp(
                    200,
                    {"events": [{"tStartMs": 1000, "dDurationMs": 2000, "segs": [{"utf8": "Auto lyric"}]}]},
                )
            if "lrclib.net" in url:
                return FakeResp(200, {"syncedLyrics": "[00:02.00] LRCLIB lyric", "plainLyrics": "LRCLIB lyric"})
            return FakeResp(404)

    sess = FakeSession()
    info_manual = {
        "subtitles": {"en": [{"ext": "json3", "url": "https://example.com/manual"}]},
        "automatic_captions": {"en": [{"ext": "json3", "url": "https://example.com/auto"}]},
    }
    res1 = resolve_lyrics(info_manual, "Sample Artist", "Song", session=sess)
    assert res1.source == "youtube_subtitles"
    assert res1.plain_text == "Manual lyric"

    info_auto_only = {
        "subtitles": {},
        "automatic_captions": {"en": [{"ext": "json3", "url": "https://example.com/auto"}]},
    }
    res2 = resolve_lyrics(info_auto_only, "Sample Artist", "Song", session=sess)
    assert res2.source == "lrclib"
    assert res2.plain_text == "LRCLIB lyric"


def test_resolve_lyrics_marks_rate_limit_on_429():
    class FakeResp:
        def __init__(self, status_code):
            self.status_code = status_code
            self.text = ""

        def json(self):
            return {}

    calls = []

    class RateLimitedSession(requests.Session):
        def get(self, url, **kwargs):
            calls.append(url)
            if "timedtext" in url:
                return FakeResp(429)
            return FakeResp(404)

    info = {
        "subtitles": {},
        "automatic_captions": {
            "en": [
                {"ext": "json3", "url": "https://www.youtube.com/api/timedtext?fmt=json3"},
                {"ext": "vtt", "url": "https://www.youtube.com/api/timedtext?fmt=vtt"},
            ]
        },
    }
    res = resolve_lyrics(info, "Sample Artist", "Unknown Track", session=RateLimitedSession())
    assert res.rate_limited is True
    assert not res.has_lyrics
    # Should stop immediately on 429 without also requesting vtt fallback
    assert len([c for c in calls if "timedtext" in c]) == 1


