"""Oikolukuputki: Voikko-oikeinkirjoitus + saannot (+ valinnainen neurotaso).

Palauttaa vain ehdotuksia alkuperaisen tekstin merkkisijainneilla;
ei koskaan normalisoi tai muuta kayttajan tekstia.
"""
from typing import List

from .voikko_compat import Token

import threading

from .backend_voikko import get_native_handle, get_voikko
from .rules import Suggestion, check_typography, run_rules
from .style import StyleProfile, check_style, excluded_text
from .voikko_gc import VoikkoGC

_GC = None
_ENGINE_LOCK = threading.Lock()
_ANALYZE_CACHE = {}
_SPELL_CACHE = {}
_SUGGEST_CACHE = {}
_CACHE_LIMITS = (4096, 8192, 1024)


def _trim_caches():
    for cache, limit in ((_ANALYZE_CACHE, _CACHE_LIMITS[0]),
                         (_SPELL_CACHE, _CACHE_LIMITS[1]),
                         (_SUGGEST_CACHE, _CACHE_LIMITS[2])):
        if len(cache) > limit:
            # Drop the oldest quarter to keep amortized cost O(1).
            drop = len(cache) // 4
            for k in list(cache.keys())[:drop]:
                del cache[k]


def _get_gc():
    global _GC
    if _GC is None:
        native = get_native_handle()
        _GC = VoikkoGC(handle=native[0], lib=native[1]) if native else VoikkoGC()
    return _GC


# kieliopintarkistimen koodit -> (kategoria, vakavuus)
# (koodit: libvoikko 4.3.3 src/grammar/error.hpp GCERR_*)
# vakavuudet ovat punakynan valintoja: koodi 6 ja rakenneheuristiikat
# 17/18 tuottavat mitatusti osumia puhtaalla Wikipedia-tekstillä
# (ks. eval/RESULTS.md), siksi style; muut selkeitä virheluokkia.
_GC_KIND = {
    1: ('grammar', 'error'), 2: ('style', 'style'), 3: ('style', 'error'),
    4: ('style', 'error'), 5: ('style', 'style'), 6: ('grammar', 'style'),
    7: ('style', 'style'), 8: ('grammar', 'error'), 9: ('style', 'style'),
    10: ('style', 'error'), 11: ('style', 'style'), 12: ('style', 'style'),
    13: ('grammar', 'error'), 14: ('grammar', 'error'),
    15: ('grammar', 'error'), 16: ('style', 'style'),
    17: ('grammar', 'style'), 18: ('grammar', 'style'),
}


def _voikko_gc_suggestions(text):
    out = []
    for e in _get_gc().check(text):
        if (e.code == 8 and e.start > 0
                and text[e.start:e.start + 1].isupper()):
            continue  # toistuva nimi ("Díaz Díaz", "Sigue Sigue Sputnik")
        cat, sev = _GC_KIND.get(e.code, ('grammar', 'info'))
        out.append(Suggestion(
            rule='VOIKKO_GC', category=cat, severity=sev,
            start=e.start, end=e.start + e.length,
            message=e.message, replacements=e.suggestions))
    return out

_ABBREV = {
    'esim', 'ts', 'ns', 'n', 'v', 'vs', 'vm', 'jne', 'etc', 'ym', 'yms',
    'tms', 'os', 's', 'lkm', 'no', 'huom', 'ks', 'emt', 'ent', 'ekr', 'jkr',
    'mm', 'ml', 'pl', 't', 'hlö', 'tai', 'toim', 'prof', 'FT', 'FM',
    'ss', 'vv',  # vanhentuneet mutta tunnetut lyhenteet; ABBR_SS_VV neuvoo
}

# Suorituskyky: nopea joukko numeromerkeille numerotarkistusta varten
_DIGITS = set('0123456789')


class _PipelineToken:
    """Kevyt oliomalli tokenille tokenisoinnissa.

    Korvaa dynaamisen type('T', (), ...) -kutsun, joka loi uuden luokan
    jokaiselle tokenille joka kutsulla ja aiheutti merkittävän CPU-kuorman.
    """
    __slots__ = ('text', 'start', 'end', 'ttype', 'is_word', 'lower')

    def __init__(self, text: str, start: int, end: int, ttype: object,
                 is_word: bool, lower: str):
        self.text = text
        self.start = start
        self.end = end
        self.ttype = ttype
        self.is_word = is_word
        self.lower = lower



def _lev(a, b, limit=3):
    """Levenshtein-etaisyys varhaiskatkaisulla."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        best = i
        for j, cb in enumerate(b, 1):
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            cur.append(v)
            best = min(best, v)
        if best > limit:
            return limit + 1
        prev = cur
    return prev[-1]

def _is_probably_name(tok):
    return tok.text[:1].isupper()


def _spelling_suggestions(sent_text, offset, tokens, voikko, spell_cache=None,
                          suggestion_cache=None):
    out = []
    for tok in tokens:
        if not tok.is_word:
            continue
        w = tok.text
        # Suorituskyky: 'not _DIGITS.isdisjoint(w)' välttää generaattoriallokoinnin
        # ja any()-kutsujen kuorman jokaiselle sanalle.
        if len(w) < 2 or not _DIGITS.isdisjoint(w):
            continue
        if '@' in w or ':/' in w:
            continue
        # Suorituskyky: käytetään tok.lower (_PipelineToken:in laskema arvo)
        # toistuvan w.lower()-kutsun sijasta.
        if tok.lower in _ABBREV:
            continue
        if w.isupper():
            continue  # lyhenne, esim. EU
        # Suorituskyky: vältetään toistuvat C-FFI / ctypes -kutsut (voikko.spell)
        # samoille sanoille käyttämällä välimuistia.
        if spell_cache is not None:
            ok = spell_cache.get(w)
            if ok is None:
                ok = spell_cache[w] = voikko.spell(w)
            if ok:
                continue
        elif voikko.spell(w):
            continue
        if suggestion_cache is not None:
            # Keep only the displayed top-3 alternatives as a tuple. Cache empty results too.
            suggs = suggestion_cache.get(w)
            if suggs is None:
                suggs = suggestion_cache[w] = tuple((voikko.suggest(w) or ())[:3])
            repls = list(suggs)
        else:
            repls = (voikko.suggest(w) or [])[:3]
        if _is_probably_name(tok):
            out.append(Suggestion(
                rule='SPELL_UNKNOWN', category='spelling', severity='info',
                start=offset + tok.start, end=offset + tok.end,
                message=f'Tuntematon sana "{w}" (nimi tai harvinainen sana?).',
                replacements=repls))
        else:
            out.append(Suggestion(
                rule='SPELL', category='spelling', severity='error',
                start=offset + tok.start, end=offset + tok.end,
                message=f'Tuntematon tai virheellinen sana "{w}".',
                replacements=repls))
    return out


def check_text(text, voikko=None, use_rules=True, use_spelling=True,
               use_gc=True, neural_backend=None, use_parser=False, style_profile=None):
    """Palauttaa listan Suggestion-olioita tekstin merkkisijainneilla.

    Säieturvallinen: libvoikko-instanssi ei kestä rinnakkaisuutta
    (havaittu heap-korruptio), joten tarkistukset sarjallistetaan
    prosessinlaajuisella lukolla.

    use_parser: OPT-IN jäsentävä taso (punakyna.parser_tier) - raskas
    malli, vaatii stanza-asennuksen. Oletus pois: konservatiivinen
    baseline ei muutu.
    """
    with _ENGINE_LOCK:
        return _check_text_unlocked(text, voikko, use_rules, use_spelling,
                                    use_gc, neural_backend, use_parser, style_profile)


def _check_text_unlocked(text, voikko=None, use_rules=True, use_spelling=True,
                         use_gc=True, neural_backend=None, use_parser=False, style_profile=None):
    profile = StyleProfile.from_value(style_profile)
    use_shared_cache = voikko is None
    voikko = voikko or get_voikko()
    out: List[Suggestion] = []
    if use_shared_cache:
        _trim_caches()
        cache, spell_cache, suggestion_cache = _ANALYZE_CACHE, _SPELL_CACHE, _SUGGEST_CACHE
    else:
        cache, spell_cache, suggestion_cache = {}, {}, {}
    style_out = []
    style_allowed = profile.enabled and not excluded_text(text)
    pos = 0
    for s in voikko.sentences(text):
        sent_text = s.sentenceText
        slen = len(sent_text)
        s_off = pos if text.startswith(sent_text, pos) else text.find(sent_text, pos)
        if s_off < 0:
            s_off = pos
        pos = s_off + slen
        toks = []
        tpos = 0
        for t in voikko.tokens(sent_text):
            tt = t.tokenText
            tlen = len(tt)
            tidx = tpos if sent_text.startswith(tt, tpos) else sent_text.find(tt, tpos)
            if tidx < 0:
                tidx = tpos
            toks.append(_PipelineToken(tt, tidx, tidx + tlen, t.tokenType,
                                       t.tokenType == Token.WORD, tt.lower()))
            tpos = tidx + tlen
        if use_spelling:
            out += _spelling_suggestions(sent_text, s_off, toks, voikko,
                                         spell_cache, suggestion_cache)
        if use_rules:
            out += run_rules(sent_text, s_off, toks, voikko, cache,
                             before=text[max(0, s_off - 40):s_off])
        if style_allowed:
            style_out += check_style(sent_text, s_off, toks, voikko, cache, profile)
        if neural_backend is not None:
            corr = neural_backend.correct(sent_text)
            if corr is not None:
                out.append(Suggestion(
                    rule='NEURAL', category='grammar', severity='style',
                    start=s_off, end=s_off + slen,
                    message='Mallin ehdottama muokkaus (tarkista ihmisena).',
                    replacements=[corr.corrected]))
    if use_rules:
        out += check_typography(text, 0, clock=True)
    if use_parser:
        from .parser_tier import check as parser_check
        own = [(s.start, s.end) for s in out] if out else ()
        for s in parser_check(text, voikko=voikko):
            if own and any(s.start < e and s0 < s.end for s0, e in own):
                continue  # saantotaso kattaa jo saman kohteen (span-osuma)
            out.append(s)
    if use_gc and text.strip():
        own_spans = [(s.start, s.end) for s in out] if out else ()
        for s in _voikko_gc_suggestions(text):
            if own_spans and any(s.start < e and s0 < s.end for s0, e in own_spans):
                continue  # oma saanto kattaa jo saman kohteen (span-osuma)
            out.append(s)
    # Style advice must never hide or replace grammar/spelling diagnostics.
    if style_out:
        out += [s for s in style_out if not any(s.start < e.end and e.start < s.end for e in out)]
    if len(out) > 1:
        out.sort(key=lambda s: (s.start, s.rule))
    return out


def suggestions_as_dicts(suggs):
    return [{'rule': s.rule, 'category': s.category, 'severity': s.severity,
             'start': s.start, 'end': s.end, 'message': s.message,
             'replacements': s.replacements} for s in suggs]
