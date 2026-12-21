"""Unit tests for filename sanitization, title normalization, and date formatting."""

from media_magnet.utils import (
    clean_track_title,
    format_release_date,
    normalize_title,
    sanitize_filename,
    title_similarity,
)


def test_sanitize_filename_windows_rules():
    assert sanitize_filename("Night Sessions: Volume One") == "Night Sessions - Volume One"
    assert sanitize_filename('Bad<Name>:"/\\|?*') == "Bad_Name_ - ______"
    assert sanitize_filename("CON") == "_CON"
    assert sanitize_filename("nul") == "_nul"
    assert sanitize_filename("Trailing Dots...   ") == "Trailing Dots"
    assert len(sanitize_filename("a" * 200, max_length=50)) == 50


def test_clean_track_title_strips_qualifiers():
    assert clean_track_title("SOLAR ECHO | Music Video") == "SOLAR ECHO"
    assert clean_track_title("Track Name (Official Lyric Video)") == "Track Name"
    assert clean_track_title("〔Moonlight Jam〕 sample artist") == "Moonlight Jam sample artist"
    assert (
        clean_track_title("〔Signal in the Dark〕#scifi #blues #funk #music ##newmusic")
        == "Signal in the Dark"
    )
    assert clean_track_title("Full song & lyrics - Midnight Signal") == "Midnight Signal"


def test_fuzzy_similarity_handles_minor_typos():
    assert normalize_title("Nobody's Keeping Score") == "nobodys keeping score"
    assert title_similarity("Midnite Signal", "Midnight Signal") >= 0.85
    assert title_similarity("Something Wrong Upstrairs", "Something Wrong Upstairs") >= 0.90
    assert title_similarity("Completely Different Song", "Midnight Signal") < 0.50


def test_format_release_date():
    assert format_release_date("20261013") == "2026-10-13"
    assert format_release_date("2026-10-23T07:00:00Z") == "2026-10-23"
    assert format_release_date("2026") == "2026"
    assert format_release_date(None) is None
