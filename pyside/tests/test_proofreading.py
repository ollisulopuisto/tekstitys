import threading
import time
from types import SimpleNamespace

import pytest

from app.services import proofreading as p
from app.services.proofreading_worker import Proofreader


def finding(
    start, end, category="grammar", severity="error", replacements=("correct",)
):
    return SimpleNamespace(
        start=start,
        end=end,
        category=category,
        severity=severity,
        replacements=replacements,
        message="Test explanation",
    )


def test_joined_context_preserves_current_offset():
    cues = (p.Cue("Tämä on"), p.Cue("testi"), p.Cue("joka jatkuu."))
    text, a, b = p.context(cues, 1)
    assert text == "Tämä on testi joka jatkuu."
    assert text[a:b] == "testi"


def test_split_word_is_joined_without_whitespace():
    cues = (p.Cue("kaup-"), p.Cue("pa", True), p.Cue("aukeaa."))
    text, a, b = p.context(cues, 1)
    assert text == "kauppa aukeaa."
    assert text[a:b] == "pa"


def test_neighbour_context_and_cross_cue_suppression(monkeypatch):
    seen = []

    def check(text, style):
        seen.append(text)
        return (finding(0, len(text)), finding(6, 8))

    monkeypatch.setattr(p, "_check", check)
    rows = p.check_snapshot((p.Cue("Tämä"), p.Cue("on se")), "errors")
    assert seen == ["Tämä on se", "Tämä on se"]
    assert rows[0] == ()
    assert rows[1][0].start == 1
    assert rows[1][0].end == 3


def test_styles_are_opt_in(monkeypatch):
    monkeypatch.setattr(
        p,
        "_check",
        lambda text, style: (finding(0, 2), finding(3, 5, "grammar", "style")),
    )
    cues = (p.Cue("He ei"),)
    assert len(p.check_snapshot(cues, "errors")[0]) == 1
    assert [i.category for i in p.check_snapshot(cues, "style")[0]] == [
        "grammar",
        "style",
    ]


def test_off_never_loads_native_engine(monkeypatch):
    monkeypatch.setattr(p, "configure_bundle", lambda: pytest.fail("engine loaded"))
    assert p.check_snapshot((p.Cue("x"),), "off") == ((),)


def test_deliberately_split_edge_is_not_flagged(monkeypatch):
    monkeypatch.setattr(p, "_check", lambda *args: (finding(0, 2),))
    assert p.check_snapshot((p.Cue("pa", True),), "errors") == ((),)


def test_a_word_left_open_by_a_hyphen_is_not_flagged_but_the_rest_is(monkeypatch):
    # "kaup-" goes on in the next caption; "tama" before it is a plain mistake.
    monkeypatch.setattr(p, "_check", lambda *args: (finding(0, 4), finding(5, 9)))
    rows = p.check_snapshot((p.Cue("tama kaup-"),), "errors")
    assert [(i.start, i.end) for i in rows[0]] == [(0, 4)]


def test_missing_frozen_library_is_an_error(monkeypatch, tmp_path):
    monkeypatch.setattr(p.sys, "frozen", True, raising=False)
    monkeypatch.setattr(p.sys, "_MEIPASS", str(tmp_path), raising=False)
    with pytest.raises(RuntimeError, match="missing"):
        p.configure_bundle()


def test_worker_reports_failure_without_text_in_status(qtbot, monkeypatch):
    import app.services.proofreading_worker as w

    monkeypatch.setattr(
        w,
        "check_snapshot",
        lambda *args: (_ for _ in ()).throw(RuntimeError("private text")),
    )
    reader = Proofreader()
    reader.request((p.Cue("private text"),), "errors")
    qtbot.waitUntil(lambda: bool(reader.error))
    assert "private text" not in reader.error


def test_stale_worker_result_is_discarded(qtbot):
    reader = Proofreader()
    reader.generation = 2
    reader.busy = True
    reader._done(1, (("stale",),), "")
    assert reader.rows == ()


def test_worker_starts_only_latest_pending_request(qtbot, monkeypatch):
    import app.services.proofreading_worker as w

    seen = []
    monkeypatch.setattr(
        w, "check_snapshot", lambda cues, mode, stopped: seen.append(cues) or ((),)
    )
    reader = Proofreader()
    reader.request((p.Cue("old"),), "errors")
    reader.request((p.Cue("new"),), "off")
    qtbot.waitUntil(lambda: bool(seen))
    assert seen == [(p.Cue("new"),)]


def test_native_engine_when_available():
    try:
        p._check("Tämä on teksti.", False)
    except Exception:
        pytest.skip("Native Voikko not installed")
    from app.services.proofreading_smoke import smoke

    smoke()


@pytest.mark.parametrize(
    "text, expected",
    [
        ("He ei", "eivät"),
        ("Minä eivät", "en"),
        ("Sinä eivät", "et"),
        ("Hän eivät", "ei"),
    ],
)
def test_negation_replacements_preserve_finnish_letters(text, expected):
    rows = p.check_snapshot((p.Cue(f"{text} tiedä sitä."),), "errors")
    found = [i.replacements for i in rows[0] if text[i.start : i.end] in text.split()]
    assert (expected,) in found


def test_correct_accented_negation_is_not_an_error():
    assert p.check_snapshot((p.Cue("He eivät tiedä sitä."),), "errors") == ((),)


def test_hardened_typography_patterns_keep_matches():
    from punakyna.rules import _RE_CURRENCY, _RE_ORD_BEFORE, _RE_PERCENT, _RE_UNIT_SP
    from punakyna.style import excluded_text

    assert _RE_ORD_BEFORE.search("34.  ")
    assert not _RE_ORD_BEFORE.search("0" * 100000)
    assert _RE_PERCENT.search("10%").group(1) == "10"
    assert _RE_PERCENT.search("10,50%").group(1) == "10,50"
    assert not _RE_PERCENT.search("0" * 100000)
    assert _RE_CURRENCY.search("10,50€").group(1) == "10,50"
    assert not _RE_CURRENCY.search("0" * 100000)
    assert _RE_UNIT_SP.search("10,5kg").group(1, 2) == ("10,5", "kg")
    assert not _RE_UNIT_SP.search("0" * 100000)
    assert excluded_text("hello\n   > quoted")
    assert not excluded_text("\n" * 100000)


@pytest.mark.parametrize(
    "text",
    ["Sinä ja minä emme tiedä.", "Se olin minä, ei hän.", "Sekä hän että me emme."],
)
def test_a_negation_of_another_subject_is_not_an_error(text):
    assert p.check_snapshot((p.Cue(text),), "errors") == ((),)


@pytest.mark.parametrize(
    "text, rule",
    [
        ("Tule tänne  !", "TYPO_SPACE_BEFORE_PUNCT"),
        ("Se loppui .", "TYPO_SPACE_BEFORE_PUNCT"),
        ("Talo (  punainen) paloi", "TYPO_PAREN_SPACE"),
        ("Talo (punainen  ) paloi", "TYPO_PAREN_SPACE"),
        ("Se oli 1980  luvulla", "TYPO_NUM_HYPHEN"),
        ("Hän on 15 vuotias", "TYPO_NUM_HYPHEN"),
        ("Hinta oli 40719", "TYPO_NUMBER_GROUP"),
    ],
)
def test_hardened_spacing_patterns_keep_matches(text, rule):
    from punakyna.rules import check_typography

    found = check_typography(text, 0, clock=True) + check_typography(text, 0)
    assert [f.rule for f in found] == [rule]


def test_long_runs_of_one_character_are_checked_quickly():
    from punakyna.rules import check_typography

    start = time.monotonic()
    for run in (" ", "\t", "0", "1"):
        for text in (f"a{run * 50000}b?)", f"12345{run * 50000}b vuot luvu ?)"):
            check_typography(text, 0, clock=True)
            check_typography(text, 0)
    assert time.monotonic() - start < 5


def test_the_bundled_library_is_set_up_before_the_first_check(monkeypatch):
    order = []
    monkeypatch.setattr(p, "configure_bundle", lambda: order.append("set up"))
    monkeypatch.setattr(p, "_check", lambda *args: order.append("check") or ())
    p.check_snapshot((p.Cue("x"),), "errors")
    assert order == ["set up", "check"]


def test_new_findings_are_counted_under_the_table(qtbot):
    from app.views.caption_panel import CaptionPanelWidget

    panel = CaptionPanelWidget()
    qtbot.addWidget(panel)
    found = p.Issue(0, 1, "why", (), "grammar")
    panel.proofreader.rows = ((found, found),)
    panel.proofreader.changed.emit()
    assert "2 grammar" in panel.strip_label.text()


def test_an_outdated_check_stops(monkeypatch):
    seen = []
    monkeypatch.setattr(p, "_check", lambda text, style: seen.append(text) or ())
    cues = tuple(p.Cue(f"sana {i}") for i in range(50))
    assert p.check_snapshot(cues, "errors", stopped=lambda: len(seen) >= 3) is None
    assert len(seen) == 3


def test_a_new_request_stops_the_check_before_it(qtbot, monkeypatch):
    """The next one waited until all of the old one was done."""
    first = threading.Event()

    def check(text, style):
        first.set()
        time.sleep(0.02)
        return ()

    monkeypatch.setattr(p, "_check", check)
    proofreader = Proofreader()
    proofreader.request(tuple(p.Cue(f"old {i}") for i in range(500)), "errors")
    qtbot.waitUntil(first.is_set)
    proofreader.request((p.Cue("new"),), "errors")
    with qtbot.waitSignal(
        proofreader.changed,
        timeout=3000,
        check_params_cb=lambda: len(proofreader.rows) == 1,
    ):
        pass


def test_the_voikko_of_this_computer_is_used(monkeypatch):
    """From source on a Mac with Homebrew's Voikko: the library was found for the
    first check, but the dictionary was then opened by its bare name, which macOS
    does not look for in Homebrew's folder. Proofreading said it was unavailable."""
    from punakyna import backend_voikko

    monkeypatch.delenv("PUNAKYNA_LIBVOIKKO_PATH", raising=False)
    monkeypatch.setattr(backend_voikko, "_VOIKKO", None)
    p.dictionary.cache_clear()
    p._check.cache_clear()
    rows = p.check_snapshot((p.Cue("Tämä on kisssa."),), "errors")
    p.dictionary.cache_clear()
    assert "kissa" in rows[0][0].replacements


def test_a_word_is_looked_up_once(monkeypatch):
    """Suggestions for a word Voikko does not know take 15 ms each time, which in
    a one-hour English video added up to 23 s."""
    voikko = p.dictionary()._voikko
    asked = []
    real = voikko.suggest
    monkeypatch.setattr(voikko, "suggest", lambda w: asked.append(w) or real(w))
    p.dictionary.cache_clear()
    p._check.cache_clear()
    p.check_snapshot(tuple(p.Cue(f"qwertyx {i}") for i in range(5)), "errors")
    p.dictionary.cache_clear()
    assert asked == ["qwertyx"]
