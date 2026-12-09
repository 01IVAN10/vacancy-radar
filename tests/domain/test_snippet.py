import pytest

from vacancy_radar.domain.snippet import (
    EXCERPT_LENGTH,
    HIGHLIGHT_START,
    HIGHLIGHT_STOP,
    excerpt,
    snippet_html,
)


def mark(text: str) -> str:
    return f"{HIGHLIGHT_START}{text}{HIGHLIGHT_STOP}"


def test_snippet_marks_the_highlighted_words() -> None:
    assert snippet_html(f"Know {mark('Python')} and {mark('SQL')}") == (
        "Know <mark>Python</mark> and <mark>SQL</mark>"
    )


def test_snippet_escapes_the_text_and_its_highlights() -> None:
    text = f"<script>alert(1)</script> & {mark('<b>Go</b>')}"

    assert snippet_html(text) == (
        "&lt;script&gt;alert(1)&lt;/script&gt; &amp; <mark>&lt;b&gt;Go&lt;/b&gt;</mark>"
    )


def test_snippet_drops_markers_without_a_pair() -> None:
    assert snippet_html(f"a{HIGHLIGHT_START}b {mark('c')} d{HIGHLIGHT_STOP}") == (
        "ab <mark>c</mark> d"
    )


def test_excerpt_keeps_a_short_text_whole() -> None:
    assert excerpt("Short text.") == "Short text."


def test_excerpt_cuts_a_long_text_at_a_word() -> None:
    text = "word, " * 100

    cut = excerpt(text)

    assert len(cut) <= EXCERPT_LENGTH
    assert cut.endswith("word…")
    assert text.startswith(cut.removesuffix("…"))


def test_excerpt_cuts_one_endless_word() -> None:
    assert excerpt("x" * 50, limit=10) == "x" * 9 + "…"


# --- found by mutation testing (mutmut): boundaries and branches no test pinned ---


def test_text_exactly_at_the_limit_is_kept_whole() -> None:
    assert excerpt("aaaa bbbb cccc", limit=14) == "aaaa bbbb cccc"


def test_excerpt_cuts_at_the_last_space() -> None:
    assert excerpt("aaa bbb ccc ddd", limit=12) == "aaa bbb…"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(" " + "a" * 20, " aaaaaaaa…", id="space-only-at-the-start"),
        pytest.param("a " + "b" * 20, "a…", id="space-after-one-letter"),
    ],
)
def test_excerpt_near_the_start(text: str, expected: str) -> None:
    assert excerpt(text, limit=10) == expected


def test_excerpt_trims_only_punctuation_at_the_cut() -> None:
    assert excerpt("SPACEX ROCKET", limit=8) == "SPACEX…"
