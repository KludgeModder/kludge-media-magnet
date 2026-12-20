"""Unit tests for filename sanitization, title normalization, and date formatting."""

from promptgenix_archiver.utils import (
    clean_track_title,
    format_release_date,
    normalize_title,
    sanitize_filename,
    title_similarity,
)


def test_sanitize_filename_windows_rules():
    assert sanitize_filename("Digital Delta: volume seven") == "Digital Delta - volume seven"
    assert sanitize_filename('Bad<Name>:"/\\|?*') == "Bad_Name_ - ______"
    assert sanitize_filename("CON") == "_CON"
    assert sanitize_filename("nul") == "_nul"
    assert sanitize_filename("Trailing Dots...   ") == "Trailing Dots"
    assert len(sanitize_filename("a" * 200, max_length=50)) == 50


def test_clean_track_title_strips_qualifiers():
    assert clean_track_title("EMERGENCY TONE | Music Video") == "EMERGENCY TONE"
    assert clean_track_title("Track Name (Official Lyric Video)") == "Track Name"
    assert clean_track_title("〔Nobody Told the Moon〕 promptgenix") == "Nobody Told the Moon promptgenix"
    assert (
        clean_track_title("〔The Signal Was Their Invitation〕#scifi #blues #funk #music ##newmusic")
        == "The Signal Was Their Invitation"
    )
    assert clean_track_title("Full song & lyrics - The Price of Nothing") == "The Price of Nothing"


def test_fuzzy_similarity_handles_minor_typos():
    assert normalize_title("Nobody's Keeping Score") == "nobodys keeping score"
    assert title_similarity("Experation Unknown", "Expiration Unknown") >= 0.88
    assert title_similarity("Something Wrong Upstrairs", "Something Wrong Upstairs") >= 0.90
    assert title_similarity("Completely Different Song", "Expiration Unknown") < 0.50


def test_format_release_date():
    assert format_release_date("20261013") == "2026-10-13"
    assert format_release_date("2026-10-23T07:00:00Z") == "2026-10-23"
    assert format_release_date("2026") == "2026"
    assert format_release_date(None) is None
