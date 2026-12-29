"""Tarkat säännöt: virheet, joita libvoikko VFST-morfologialla ei havaita.

Tarkkuus (vähän vääriä hälytyksiä) on tärkeämpää kuin herkkyys.
"""
import re
import sys
from dataclasses import dataclass, field
from typing import List

from .voikko_compat import Token


@dataclass(slots=True)
class Suggestion:
    rule: str
    category: str           # 'spelling' | 'grammar' | 'style'
    severity: str           # 'error' | 'warning' | 'style' | 'info'
    start: int              # merkkisijainti alkuperäisessä tekstissä
    end: int
    message: str
    replacements: List[str] = field(default_factory=list)


@dataclass(slots=True)
class _Tok:
    text: str
    start: int
    end: int
    ttype: object

    @property
    def is_word(self):
        return self.ttype == Token.WORD

    @property
    def lower(self):
        return self.text.lower()


class _Ctx:
    """Lausekohtainen esilaskettu konteksti säännöille."""
    __slots__ = ('text', 'off', 'words', 'low', 'wset', 'gaps', 'empty', 'voikko', 'cache', 'before', 'out')

    def __init__(self, text, off, words, voikko, cache, before=''):
        self.text, self.off, self.words = text, off, words
        self.low = [w.lower for w in words]
        self.wset = set(self.low)
        self.gaps = [text[a.end:b.start] for a, b in zip(words, words[1:])]
        self.empty = [not g.strip() for g in self.gaps]
        self.voikko, self.cache, self.before, self.out = voikko, cache, before, []

    def an(self, idx_or_word):
        w = self.words[idx_or_word].text if type(idx_or_word) is int else idx_or_word
        res = self.cache.get(w)
        if res is None:
            res = self.cache[w] = _slim_analyses(self.voikko.analyze(w))
        return res

    def add(self, start, end, msg, repl=None, *, rule, cat='style', sev='warning'):
        self.out.append(Suggestion(rule, cat, sev, self.off + start, self.off + end, msg, list(repl) if repl else []))

    def gap_start(self, i):
        """Alku, josta ", <sana>" -korjaus korvaa (sanaa edeltävä välilyönti mukaan)."""
        return self.words[i].start - (len(self.gaps[i - 1]) - len(self.gaps[i - 1].rstrip()))


# --- Taulukot ja sanastot ---

_fs = lambda s: frozenset(s.split())  # noqa: E731
_KEEP_KEYS = _fs('BASEFORM CLASS COMPARISON FSTOUTPUT INFINITIVE MOOD NEGATIVE NUMBER PARTICIPLE PERSON POSSESSIVE SIJAMUOTO TENSE VOICE')
_PROPER = _fs('sukunimi etunimi paikannimi')
_DIGITS = frozenset('0123456789')
_FIN_MOODS = _fs('indicative conditional potential')
_POSS_END = ('ni', 'si', 'nsa', 'nsä', 'mme', 'nne')
_OLLA_3P = _fs('on ovat')
_NEG_SG = _fs('en et ei enko etko eiko älä ettei')
_NEG_PL = _fs('emme ette eivät emmekö ettekö eivätkö älkää etteivät')
_KIELTO = _fs('en et ei emme ette eivat enko etko eiko emmeko etteko eivatko ettei etteivat ala alkaa alkoon alkoot')
_NEG_ALL = _NEG_SG | _NEG_PL | _KIELTO
_NEG_CLITICS = ('kaan', 'ko', 'ka', 'han', 'pa', 's')
_NEG_3RD = _fs('ei eivät eikö eivätkö')
_PRON_KIELTO = {'minä': 'en', 'sinä': 'et', 'hän': 'ei', 'me': 'emme', 'te': 'ette', 'he': 'eivät'}
_KIELTO_PERS = frozenset(_PRON_KIELTO.values())
_PIENET_ALKUT = _fs('tammikuu helmikuu maaliskuu huhtikuu toukokuu kesakuu heinakuu elokuu syyskuu lokakuu marraskuu joulukuu maanantai tiistai keskiviikko torstai perjantai lauantai sunnuntai viikko viikonloppu kevat kesa syksy talvi')
_NON_ADJ_SKIP = _fs('ja tai sekä eli mutta vaan sillä että jotta koska kun kunnes jos vaikka jollei ellei kunhan mikäli kuin on ovat oli olivat ei en et emme ette eivät ole olla niin vain myös jo vielä nyt siis kuten kanssa ilman yli alle ennen jälkeen mukaan aikana vuonna klo kello hän he me te minä sinä se ne tämä nämä tuo nuo joka jotka mikä mitkä mitä sitä moni monet usea useat harva harvat muu muut eri eräs eräät toinen toiset kumpikin molemmat sellainen sellaiset tällainen tällaiset kaikki')
_SG_SUBJ_SKIP = _fs('kaikki moni joku jokainen kukaan mikään')
_COORD = _fs('ja sekä tai eli että vaan mutta')
_3PL_END = ('vat', 'vät', 'ivat', 'ivät', 'isivat', 'isivät')
_NUM_NOM = _fs('kaksi kolme neljä viisi seitsemän kahdeksan yhdeksän kymmenen yksitoista kaksitoista kolmetoista neljätoista viisitoista kuusitoista seitsemäntoista kahdeksantoista yhdeksäntoista')
_NUM_BIG = _fs('sata tuhat miljoona miljardi')
_NUM_CTX_SKIP = _fs('kello klo numero luku sivu kohta pykälä vuonna ja tai sekä')
_COUNT_VERBS = _fs('on oli osti ostin ostivat myi myin myivät löysi löysin löysivät tilasi tilasin tilasivat kirjoitti kirjoitin kirjoittanut')
_ARITH_WORDS = _fs('plus miinus')
_ATTR_NOUN_SKIP = _fs('itse toisaalta kyllä')
_PRON_VERB_REQ = {'minä': ('1', 'singular'), 'mä': ('1', 'singular'), 'sinä': ('2', 'singular'), 'sä': ('2', 'singular'), 'hän': ('3', 'singular'), 'me': ('1', 'plural'), 'te': ('2', 'plural'), 'he': ('3', 'plural')}
_OLLA_PARADIGM = {
    ('present_simple', '1', 'singular'): 'olen', ('present_simple', '2', 'singular'): 'olet', ('present_simple', '3', 'singular'): 'on',
    ('present_simple', '1', 'plural'): 'olemme', ('present_simple', '2', 'plural'): 'olette', ('present_simple', '3', 'plural'): 'ovat',
    ('past_imperfective', '1', 'singular'): 'olin', ('past_imperfective', '2', 'singular'): 'olit', ('past_imperfective', '3', 'singular'): 'oli',
    ('past_imperfective', '1', 'plural'): 'olimme', ('past_imperfective', '2', 'plural'): 'olitte', ('past_imperfective', '3', 'plural'): 'olivat',
}
# Intransitiiviverbin perusmuoto -> (NUT-yksikkö, NUT-monikko), VISK §1292/§530.
_INTRANSITIVE_NUT = {
    'mennä': ('mennyt', 'menneet'), 'tulla': ('tullut', 'tulleet'), 'käydä': ('käynyt', 'käyneet'), 'kävellä': ('kävellyt', 'kävelleet'),
    'juosta': ('juossut', 'juosseet'), 'istua': ('istunut', 'istuneet'), 'seistä': ('seisonut', 'seisoneet'), 'nukkua': ('nukkunut', 'nukkuneet'),
    'asua': ('asunut', 'asuneet'), 'lähteä': ('lähtenyt', 'lähteneet'), 'saapua': ('saapunut', 'saapuneet'), 'palata': ('palannut', 'palanneet'),
    'jäädä': ('jäänyt', 'jääneet'), 'nousta': ('noussut', 'nousseet'), 'uida': ('uinut', 'uineet'), 'matkustaa': ('matkustanut', 'matkustaneet'),
    'tanssia': ('tanssinut', 'tanssineet'), 'nauraa': ('nauranut', 'nauraneet'), 'itkeä': ('itkenyt', 'itkeneet'), 'kulkea': ('kulkenut', 'kulkeneet'),
    'pysähtyä': ('pysähtynyt', 'pysähtyneet'), 'ratsastaa': ('ratsastanut', 'ratsastaneet'), 'hypätä': ('hypännyt', 'hypänneet'), 'kiivetä': ('kiivennyt', 'kiivenneet'),
    'pudota': ('pudonnut', 'pudonneet'), 'kaatua': ('kaatunut', 'kaatuneet'), 'syntyä': ('syntynyt', 'syntyneet'), 'kuolla': ('kuollut', 'kuolleet'),
    'herätä': ('herännyt', 'heränneet'), 'väsyä': ('väsynyt', 'väsyneet'), 'sairastua': ('sairastunut', 'sairastuneet'), 'ehtiä': ('ehtinyt', 'ehtineet'),
    'viipyä': ('viipynyt', 'viipyneet'), 'päästä': ('päässyt', 'päässeet'), 'pysyä': ('pysynyt', 'pysyneet'),
    'kadota': ('kadonnut', 'kadonneet'), 'eksyä': ('eksynyt', 'eksyneet'), 'nukahtaa': ('nukahtanut', 'nukahtaneet'),
}
_OLLA_NON3 = {'olen': 'singular', 'olet': 'singular', 'olemme': 'plural', 'olette': 'plural', 'ovat': 'plural', 'olin': 'singular', 'olit': 'singular', 'olimme': 'plural', 'olitte': 'plural', 'olivat': 'plural'}
_NEG_FOR_OLE = _fs('en et emme ette eivät')
_PERFECT_ADV = _fs('jo vasta juuri aina myös vielä sitten koskaan kyllä')
_TU_CLITICS = ('kaan', 'kään', 'kin', 'han', 'hän', 'ko', 'kö', 'pa', 'pä')
_SUBORD = _fs('että jotta koska kun kunnes jos vaikka jollei ellei kunhan mikäli joskin')
_SUBORD_SKIP = _SUBORD | _fs('mutta vaan ja tai vai sekä eli kuin etenkin varsinkin erityisesti erityisen nimenomaan juuri vasta heti myös paitsi mitä entä')
_VAIKKA_SKIP = _fs('mitä mikä kuinka miten vaan vielä')
_REL_PLAIN = _fs('jonka jota jolle jolta jolla josta johon jossa jonne jotka joiden joita joille joilta joilla joista joihin joissa joina joiksi minkä mitä mille miltä millä mistä mihin missä minne mitkä')
_REL_QUANT = _fs('joka mikä')
_REL_ALL = _REL_PLAIN | _REL_QUANT
_REL_SKIP = _fs('ja tai vai että mutta vaan sekä eli mitä entä mikä joka')
_REL_NOM = _fs('nimisana laatusana lukusana')
_RINN = _fs('ja tai sillä')
_RINN_SKIP = _SUBORD | _RINN | _fs('vai sekä eli mutta vaan kuin')
_KUIN_ALLOW = _fs('ikään ennen toisin samoin aivan niin')
_LV_CONJ = _fs('että jos kun ja tai mutta vaan sillä koska vaikka kuin niin eli sekä vai jotta mikäli')
_LJA_CONJ = _fs('ja sekä tai')
_GEN_SKIP = _fs('tahansa hyvänsä vain')
_IQ_MATRIX = _fs('kysyä tietää tiedustella arvata veikata ennustaa kuulla miettiä pohtia ihmetellä päätellä selvittää muistaa unohtaa ymmärtää kertoa nähdä huomata arvella tuumia määritellä tutkia selvitellä arvioida katsoa päättää testata arpoa tarkistaa tarkastella harkita')
_IQ_QWORDS = _fs('kuka ken kenet kenestä kenellä kenelle kenen keneltä keneen keneksi mikä mitä minkä missä mistä mihin millä mille miltä miksi miten milloin kuinka kumpi kumman kummassa kummasta kumpaan kummalla kummalle kummalta millainen millaista minkälainen monenko')
_TITLES = _fs('toimitusjohtaja johtaja päällikkö lehtori rehtori professori dosentti dekaani ekonomi maisteri tohtori lisensiaatti insinööri arkkitehti opettaja neuvos puheenjohtaja sihteeri kapteeni valmentaja päätoimittaja yliopettaja apulaisprofessori tutkija pääjohtaja konsuli ministeri arkkienkeli piispa rovasti pastori ylilääkäri lääkäri hammaslääkäri asessori esimies varatuomari ft')
_KUTEN_BREAK = _fs('ja sillä mutta kun joka eikä tai että koska')
_PAIR_SECONDS = (('toisaalta', ('toisaalta', 'yhtäältä')), ('milloin', ('milloin',)), ('osaksi', ('osaksi',)))
_PAIR_TRIG = _fs('mitä toisaalta yhtäältä milloin osaksi')
_PAIR_SKIP = _fs('ja sekä tai eli mutta vaan')
_SANAPARI_APART = {
    'itseasiassa': 'itse asiassa', 'kokoajan': 'koko ajan', 'aikalailla': 'aika lailla', 'kokolailla': 'koko lailla',
    'paikanpäällä': 'paikan päällä', 'kaupanpäälle': 'kaupan päälle', 'samantien': 'saman tien', 'todenteolla': 'toden teolla',
    'ensikertaa': 'ensi kertaa', 'vähänväliä': 'vähän väliä', 'tottakai': 'totta kai', 'alunperin': 'alun perin',
    'suurinpiirtein': 'suurin piirtein', 'muunmuassa': 'muun muassa', 'sensijaan': 'sen sijaan', 'jokatapauksessa': 'joka tapauksessa',
    'viimekädessä': 'viime kädessä', 'niinsanottu': 'niin sanottu', 'viimeaikoina': 'viime aikoina', 'samaanaikaan': 'samaan aikaan',
    'siitähuolimatta': 'siitä huolimatta', 'sentakia': 'sen takia', 'sitäpaitsi': 'sitä paitsi', 'kaikenkaikkiaan': 'kaiken kaikkiaan',
    'ennenkaikkea': 'ennen kaikkea', 'niinikään': 'niin ikään', 'loppujenlopuksi': 'loppujen lopuksi', 'kaikenlisäksi': 'kaiken lisäksi',
    'ensiviikolla': 'ensi viikolla', 'ensiviikon': 'ensi viikon', 'ensivuonna': 'ensi vuonna', 'viimeviikolla': 'viime viikolla',
    'tänäpäivänä': 'tänä päivänä', 'tällähetkellä': 'tällä hetkellä', 'sitävastoin': 'sitä vastoin', 'yhtälailla': 'yhtä lailla',
    'ennenpitkää': 'ennen pitkää', 'näinollen': 'näin ollen', 'senverran': 'sen verran', 'kertakaikkiaan': 'kerta kaikkiaan',
    'tarkalleenottaen': 'tarkalleen ottaen',
}
_SANAPARI_JOIN = {('jälki', 'käteen'): 'jälkikäteen', ('poikki', 'päin'): 'poikkipäin', ('poikki', 'puolin'): 'poikkipuolin', ('poikki', 'teloin'): 'poikkiteloin', ('yli', 'päänsä'): 'ylipäänsä'}
_SANAPARI_TRIG = frozenset(_SANAPARI_APART) | frozenset(k[0] for k in _SANAPARI_JOIN)
_TO_KUIN = _fs('aivan ikään niin samoin sama samaa samanlainen samanarvoinen erilainen ennen')
_TO_KUN = _fs('heti silloin sitten asti jälkeen kerran')
_PLEONASM = (
    (('kuten', 'esimerkiksi'), 'Toisteinen ilmaus: käytä joko "kuten" tai "esimerkiksi".'),
    (('siksi', 'koska'), 'Toisteinen ilmaus: käytä "siksi, että" tai pelkkää "koska".'),
    (('siinä', 'tapauksessa', 'jos'), 'Toisteinen ilmaus: käytä "siinä tapauksessa, että" tai pelkkää "jos".'),
    (('siitä', 'huolimatta', 'vaikka'), 'Toisteinen ilmaus: käytä "siitä huolimatta, että" tai pelkkää "vaikka".'),
)
_PLEONASM_TRIG = _fs('kuten siksi siinä siitä')
_JOHTO_VERBS = 'sanoi|sanoo|kysyi|kysyy|vastasi|vastaa|totesi|toteaa|kertoi|kertoo|huomautti|huomauttaa|lisäsi|lisää|jatkoi|jatkaa|kommentoi|selitti|selittää|väitti|väittää|ilmoitti|ilmoittaa|tiedotti|kirjoitti|kirjoittaa|huudahti|lausahti|toisti|myönsi|myöntää|väiteli|arveli|arvioi|paalutti|pahoitteli|kiitti'
_DEC_UNITS = r'(?:[\u00a0 ]?%|[\u00a0 ]?°C|[\u00a0 ](?:kg|g|km|m|cm|mm|l|dl|cl|€|euroa|prosenttia|prosenttiyksikköä|metriä|kilometriä|kiloa|grammaa|litraa|senttiä|astetta|vuotta|kuukautta|tuntia))'
_ABBR_TRIG = ('esim', 'jne', 'tms', 'yms', 'huom', 'ks')

_RE_ORD_BEFORE = re.compile(r'(?<!\d)\d++\.\s*+$')
_RE_COORD_BEFORE = re.compile(r'(?:^|\s)(?:ja|sekä|tai|eli|että)(?:\s|$)')
_RE_PLAIN_COUNT = re.compile(r'[2-9]|[1-9][0-9]{1,2}')
_INLINE_GAP = re.compile('[ \t\u00a0\u202f]+')
_RE_RIGHT_OP = re.compile(_INLINE_GAP.pattern + '[+−-]?[0-9]')
_RE_XP = re.compile(r'\[Xp\]([^\[]+)\[X\]')
_RE_JOHTO = re.compile(r'(.)[”"](\s+)(?:(\w+)\s+)?(' + _JOHTO_VERBS + r')\b')
_RE_PERCENT = re.compile(r'(?<![\w.,/%-])(\d++(?:,\d++)?)(%)(?!\w)')
_RE_CURRENCY = re.compile(r'(?<![\w.,/-])(\d++(?:,\d++)?)([€$£])(?![\w])')
_RE_UNIT_SP = re.compile(r'(?<![\w.,/\-])(\d++(?:,\d++)?)(kg|mg|cm|mm|km|dl|cl|ml|ms|min|kW|MW|kHz|MHz|GHz|Hz|dB|°C|m²|m³|m2|m3|m|l|g|V)(?!\w)')
_RE_CLOCK_COLON = re.compile(r'\b(klo|kello) (\d{1,2}):(\d{2})(?![\d:])', re.I)
_RE_CLOCK_ZERO = re.compile(r'\b(klo|kello) (0\d)(?:\.(\d{2}))?(?![\d:,]|\.\d)', re.I)
_RE_DEC_PT = re.compile(r'(?<![\w.,/:\-])(\d{1,3})\.(\d{1,2})(?=' + _DEC_UNITS + r'(?![\w]))', re.I)
_RE_ABBR = re.compile(r'(?<![\w.-])(esim|jne|tms|yms|huom|ks)(?![\w.:-])', re.I)
_RE_ABBR_NODOT = re.compile(r'(?<![\w.])(klo|nro|hlö)\.(?=\s+\S)', re.I)
_RE_NUMG5 = re.compile(r'(?<![\w.,:;/\-=+*\^(#])([1-9]\d{4,8})(?!\d)(?![.,:;/\-]\d)')
_RE_NUMG4 = re.compile(r'(?<![\w.,:;/\-=+*\^(#])([1-9]\d{3})(?=' + _DEC_UNITS + r'(?![\w]))')
_RE_NUMG_COMP = re.compile(r'\s*+-[a-zåäö]')
_RE_SS_VV = re.compile(r'(?<![\w.])(ss|vv)(\.)(?![\w])')
_RE_QUOTE = re.compile(r'(?<!\d)"(?!\d)')
_RE_RANGE = re.compile(r'(?<![\w\u2013.%-])(\d{1,4})-(\d{1,4})(?!-\d|[\w\u2013])')
_RE_EQ_RHS = re.compile(r'[A-Za-zÅÄÖåäö]\d*(?:[+\-*/^][A-Za-zÅÄÖåäö]?\d*)*[\u00b2\u00b3\u00b9\u2070\u2074-\u2079]?')
_RE_ID_SUF = re.compile(r'-(numero|tunnus|nro|koodi)$')
_RE_DATE_ISO = re.compile(r'(?<![\w/.-])(\d{4})-(\d{2})-(\d{2})(?![\w/-]|[ T]\d{2}[:.]\d{2})')
_RE_DATE_SLASH = re.compile(r'(?<![\w/.])(\d{1,2})/(\d{1,2})/(\d{4})(?![\w/])')
_RE_COMMA_SP = re.compile(r'(?<=[A-Za-zÅÄÖåäö])(,)(?=[A-Za-zÅÄÖåäö])')
_RE_SP_BEFORE = re.compile(r'(?<=[A-Za-zÅÄÖåäö)\]”"])(?<![ \t])([ \t]++)([?!;:])(?![)DPp(\[/\\\-=])|(?<=[A-Za-zÅÄÖåäö)\]”"])(?<![ \t])([ \t]++)(\.)(?![\w.])')
_RE_PUNCT_SP = re.compile(r'(?<=[A-Za-zÅÄÖåäö0-9])([?!])(?=[A-Za-zÅÄÖåäö])')
_PRON_GEN_POSS = (
    ('minä', 'minun', 'ni', 'ni'), ('sinä', 'sinun', 'si', 'si'), ('hän', 'hänen', 'an', 'än'),
    ('me', 'meidän', 'mme', 'mme'), ('te', 'teidän', 'nne', 'nne'), ('he', 'heidän', 'an', 'än'),
)
_POSTP_SPECS = (
    ('kanssa', 'kanssa', True, None), ('mielestä', 'mielestä', False, None),
    ('luona', 'luona', True, None), ('luokse', 'luokse', True, 'luokseen'),
    ('puolella', 'puolella', True, None), ('puolesta', 'puolesta', True, None),
    ('takia', 'takia', True, None), ('vuoksi', 'vuokse', True, 'vuokseen'),
    ('jälkeen', 'jälkee', False, 'jälkeensä'), ('edessä', 'edessä', False, None),
    ('takana', 'takana', True, None), ('mukaan', 'mukaa', True, 'mukaansa'),
    ('alla', 'alla', True, None),
)
_POSTP_PRON = {
    (nom, postp): f'{gen} {p3 if (nom in ("hän", "he") and p3) else stem + (sb if back else sf)}'
    for postp, stem, back, p3 in _POSTP_SPECS
    for nom, gen, sb, sf in _PRON_GEN_POSS
}
_POSTP_KEYS = _fs('kanssa mielestä luona luokse puolella puolesta takia vuoksi jälkeen edessä takana mukaan alla')
_RE_NUM_HY = re.compile(r'(?<!\w)(\d++(?<=0))[ \t]++(luvu(?:lla|lle|lta|ssa|sta|n|t|ja|ina|issa|ista|ihin|illa|ille|ilta)|luku)(?![\w])|(?<!\w)(\d++)[ \t]++(vuotia(?:s|an|at|ita|iden|ana|aksi|alla|alle|alta|assa|asta)|vuotin(?:en|sen)|vuotis[a-zåäö]*)(?!\w)')
_RE_PAREN_L = re.compile(r'\(([ \t]++)(?=[^)\s])')
_RE_PAREN_R = re.compile(r'(?<=[^(\s])(?<![ \t])([ \t]++)\)')
_RE_DASH_HY = re.compile(r'(?<=[^\s+\-*/=(])( - )(?=[^\s+\-*/=0-9])')


# --- Apufunktiot ---

def _slim_analyses(raw):
    if not raw:
        return ()
    intern = sys.intern
    keep = _KEEP_KEYS
    out = []
    for a in raw:
        slim = {}
        for k, v in a.items():
            if k in keep:
                slim[intern(k)] = intern(v) if type(v) is str and k not in ('BASEFORM', 'FSTOUTPUT') else v
        out.append(slim)
    return tuple(out)


def _analyze(voikko, word, cache):
    res = cache.get(word)
    if res is None:
        res = cache[word] = _slim_analyses(voikko.analyze(word))
    return res


def _neg_base(w):
    f = w.replace('ä', 'a').replace('ö', 'o')
    for suf in _NEG_CLITICS:
        if f.endswith(suf) and f[:-len(suf)] in _KIELTO:
            return f[:-len(suf)]
    return f


def _has_proper(an):
    return any(a.get('CLASS') in _PROPER for a in an)


def _fin_any(an):
    return any(a.get('CLASS') == 'teonsana' and a.get('MOOD') in _FIN_MOODS and not a.get('PARTICIPLE') and not a.get('INFINITIVE') for a in an)


def _fin_pers(an, act3=False):
    for a in an:
        if a.get('CLASS') == 'teonsana' and a.get('MOOD') in _FIN_MOODS and not a.get('PARTICIPLE') and not a.get('INFINITIVE') and a.get('NEGATIVE') not in ('true', True):
            if (a.get('PERSON') == '3' and a.get('VOICE') != 'passive') if act3 else a.get('PERSON') in ('1', '2', '3'):
                return True
    return False


def _nom_subj(an):
    return any(a.get('SIJAMUOTO') == 'nimento' and not a.get('PARTICIPLE') and a.get('CLASS') in ('nimisana', 'asemosana', 'etunimi', 'sukunimi', 'paikannimi') for a in an)


def _sg_nom_only(an):
    return bool(an) and all(a.get('CLASS') == 'nimisana' and a.get('NUMBER') == 'singular' and a.get('SIJAMUOTO') == 'nimento' for a in an)


def _only_num(an, classes, skip_part=False, no_poss=False):
    if not an:
        return None
    nums = set()
    for a in an:
        if a.get('CLASS') not in classes or a.get('SIJAMUOTO') != 'nimento' or (skip_part and a.get('PARTICIPLE')) or (no_poss and a.get('POSSESSIVE')):
            return None
        nums.add(a.get('NUMBER'))
    return nums.pop() if len(nums) == 1 else None


def _case_like(orig, fixed):
    return fixed.upper() if orig.isupper() else fixed.capitalize() if orig[:1].isupper() else fixed


def _group_digits(num):
    parts = []
    while len(num) > 3:
        parts.append(num[-3:])
        num = num[:-3]
    parts.append(num)
    return '\u00a0'.join(reversed(parts))


def _coord_back(c, i, stop_words):
    for k in range(i - 1, max(-1, i - 6), -1):
        if c.low[k] in stop_words:
            return True
        if any(a.get('CLASS') == 'teonsana' and '[Tt]' in (a.get('FSTOUTPUT') or '') for a in c.an(k)):
            return False
    return False


def _url_or_email(text, start, end):
    ls, rs = text.rfind(' ', 0, start) + 1, text.find(' ', end)
    chunk = text[ls:rs if rs >= 0 else len(text)]
    return '://' in chunk or '@' in chunk


# --- Perussäännöt ---

def _r_double_word(c):
    for i in range(len(c.words) - 1):
        if c.low[i] != c.low[i + 1] or not c.empty[i]:
            continue
        prev, cur = c.words[i], c.words[i + 1]
        if len(cur.text) >= 2 and not cur.text[:1].isupper() and not (prev.text[:1].isupper() and prev.start > 0):
            c.add(cur.start, cur.end, f'Sana "{cur.text}" toistuu peräkkäin.', rule='DOUBLE_WORD', cat='grammar', sev='error')


def _conneg_ok(an, plural):
    for a in an:
        fst, cls = a.get('FSTOUTPUT') or '', a.get('CLASS')
        if '[Tk]' in fst or '[Ll][Rt]' in fst or (a.get('PERSON') == '4' and a.get('NEGATIVE') == 'true'):
            return True
        if cls == 'teonsana' and '[Tt]' in fst and a.get('NEGATIVE') in ('true', 'both'):
            return True
        if cls == 'laatusana' and '[Ll][Ru]' in fst and ('[Nm]' in fst) == plural:
            return True
        if a.get('MOOD') in ('conditional', 'potential') and a.get('PERSON') in ('3', '4'):
            return True
    return False


def _r_negation(c):
    for i, low in enumerate(c.low):
        if low in _NEG_SG or low in _NEG_PL:
            tok, plural = c.words[i], low in _NEG_PL
            for nxt in c.words[i + 1:i + 4]:
                if ',' in c.text[tok.end:nxt.start]:
                    break
                an = c.an(nxt.text)
                if not any((a.get('CLASS') == 'teonsana' and ('[Tt]' in (a.get('FSTOUTPUT') or '') or '[Tk]' in (a.get('FSTOUTPUT') or ''))) or a.get('PERSON') == '4' or (a.get('CLASS') == 'laatusana' and ('[Ll][Ru]' in (a.get('FSTOUTPUT') or '') or '[Ll][Rt]' in (a.get('FSTOUTPUT') or ''))) for a in an):
                    continue
                if not _conneg_ok(an, plural):
                    c.add(nxt.start, nxt.end, 'Kieltoverbin liittomuoto: kieltoverbin kanssa käytetään konnegatiivia (esim. "en tiennyt", "emme tienneet", ei "en tienneet").', rule='NEG_CONNEGATIVE', cat='grammar', sev='error')
                break
        # Pilkku ("olin minä, ei hän") ja rinnastus ("sinä ja minä emme") eivät ole virheitä.
        if (i + 1 < len(c.words) and (want := _PRON_KIELTO.get(low)) and c.low[i + 1] in _KIELTO_PERS and c.low[i + 1] != want
                and c.empty[i] and not (i and (c.low[i - 1] in ('ja', 'sekä', 'tai', 'eli') or (c.low[i - 1] == 'että' and 'sekä' in c.wset)))):
            cur = c.words[i + 1]
            c.add(cur.start, cur.end, f'Kieltosanan kongruenssi: pronominin "{c.words[i].text}" kanssa käytetään muotoa "{want}".', [want], rule='NEG_NUMBER', cat='grammar', sev='error')


def _r_olla(c):
    for i in range(len(c.words) - 1):
        if c.low[i + 1] not in _OLLA_3P or c.low[i] == 'kaikki' or ',' in c.gaps[i]:
            continue
        prev, cur = c.words[i], c.words[i + 1]
        van = [a for a in c.an(i + 1) if a.get('CLASS') == 'teonsana']
        if not van or _coord_back(c, i, ('ja', 'sekä', 'tai')):
            continue
        pan = c.an(i)
        if not pan or _has_proper(pan) or any(a.get('CLASS') != 'nimisana' for a in pan) or c.low[i].endswith(_POSS_END) or (prev.text[:1].isupper() and i > 0):
            continue
        is_sg = any(a.get('BASEFORM') == 'olla' and a.get('NUMBER') == 'singular' and a.get('PERSON') == '3' and a.get('MOOD') == 'indicative' and a.get('TENSE') == 'present_simple' for a in van)
        is_pl = any(a.get('BASEFORM') == 'olla' and a.get('NUMBER') == 'plural' and a.get('PERSON') == '3' and a.get('MOOD') == 'indicative' and a.get('TENSE') == 'present_simple' for a in van)
        if is_sg and any(a.get('NUMBER') == 'plural' and a.get('SIJAMUOTO') == 'nimento' for a in pan) and not any(a.get('NUMBER') == 'singular' for a in pan):
            pass_ahead = False
            for w in c.words[i + 1:i + 8]:
                frag = c.text[prev.end:w.start]
                if ',' in frag or '.' in frag:
                    break
                if any(a.get('PARTICIPLE') in ('present_passive', 'past_passive') for a in c.an(w.text)):
                    pass_ahead = True
                    break
            if not pass_ahead:
                c.add(cur.start, cur.end, f'Kongruenssi: monikollinen subjekti ("{prev.text}") vaatii monikollisen verbin (esim. "ovat").', ['ovat'], rule='SV_AGREEMENT', cat='grammar', sev='error')
        elif is_pl and any(a.get('NUMBER') == 'singular' and a.get('SIJAMUOTO') == 'nimento' for a in pan) and not any(a.get('NUMBER') == 'plural' for a in pan):
            c.add(cur.start, cur.end, f'Kongruenssi: yksiköllinen subjekti ("{prev.text}") vaatii yksiköllisen verbin (esim. "on").', ['on'], rule='SV_AGREEMENT', cat='grammar', sev='error')


def _r_sg_subj_pl_verb(c):
    for i in range(len(c.words) - 1):
        clow = c.low[i + 1]
        if clow in _OLLA_3P or len(clow) < 5 or not clow.endswith(_3PL_END) or not c.empty[i]:
            continue
        prev, cur = c.words[i], c.words[i + 1]
        if c.low[i] in _SG_SUBJ_SKIP or (prev.text[:1].isupper() and i > 0) or (i == 0 and prev.text[:1].islower()):
            continue
        if _coord_back(c, i, _COORD) or _RE_COORD_BEFORE.search(c.text[max(0, prev.start - 30):prev.start]) or _RE_ORD_BEFORE.search((c.before + c.text)[:len(c.before) + prev.start]):
            continue
        van = c.an(i + 1)
        if not any(a.get('CLASS') == 'teonsana' and a.get('PERSON') == '3' and a.get('NUMBER') == 'plural' and a.get('MOOD') in _FIN_MOODS for a in van) or any(a.get('BASEFORM') == 'olla' for a in van):
            continue
        pan = c.an(i)
        if _sg_nom_only(pan) and not _has_proper(pan) and not any(a.get('POSSESSIVE') for a in pan):
            c.add(cur.start, cur.end, f'Kongruenssi: yksiköllinen subjekti ("{prev.text}") ja monikon 3. persoonan verbi "{cur.text}". Tarkista luku.', rule='SV_NUMBER_NONOLLA', cat='grammar')


def _r_num_noun_case(c):
    for i in range(len(c.words) - 1):
        prev, cur = c.words[i], c.words[i + 1]
        digit = bool(_RE_PLAIN_COUNT.fullmatch(prev.text))
        if (c.low[i] not in _NUM_NOM and not digit) or c.gaps[i].strip() or (digit and not _INLINE_GAP.fullmatch(c.gaps[i])) or cur.text[:1].isupper():
            continue
        if (i > 0 and c.low[i - 1] in _NUM_CTX_SKIP) or c.low[i + 1] in _NUM_NOM or c.low[i + 1] in _NUM_BIG:
            continue
        if digit and (i == 0 or c.low[i - 1] not in _COUNT_VERBS or not _INLINE_GAP.fullmatch(c.text, c.words[i - 1].end, prev.start)):
            continue
        if digit and c.low[i + 1] in _ARITH_WORDS and _RE_RIGHT_OP.match(c.text, cur.end):
            continue
        can = c.an(i + 1)
        if _sg_nom_only(can) and not _has_proper(can) and not any(a.get('POSSESSIVE') for a in can):
            c.add(cur.start, cur.end, f'Numeraalin "{prev.text}" jälkeen laskettava on yksikön partitiivissa (esim. "kolme lasta"), ei nominatiivissa.', rule='NUM_NOUN_CASE', cat='grammar')


def _r_attr_agreement(c):
    n = len(c.words)
    for i in range(n - 1):
        if not c.empty[i] or c.low[i] in _NON_ADJ_SKIP or c.low[i + 1] in _ATTR_NOUN_SKIP or len(c.low[i]) < 2:
            continue
        adj, noun = c.words[i], c.words[i + 1]
        if noun.text[:1].isupper() or (adj.text[:1].isupper() and i > 0):
            continue
        a_num = _only_num(c.an(i), ('laatusana', 'nimisana_laatusana'), skip_part=True)
        if not a_num:
            continue
        nan = c.an(i + 1)
        n_num = _only_num(nan, ('nimisana',), no_poss=True)
        if not n_num or a_num == n_num or _has_proper(nan):
            continue
        if i + 2 < n and c.empty[i + 1] and _only_num(c.an(i + 2), ('nimisana',), no_poss=True):
            continue
        c.add(adj.start, noun.end, f'Kongruenssi: laatusana "{adj.text}" ja substantiivi "{noun.text}" ovat eri luvussa (esim. "isot talot", "iso talo").', rule='ATTR_AGREEMENT', cat='grammar')


def _r_lowercase_names(c):
    for i in range(1, len(c.words)):
        tok = c.words[i]
        if tok.text[:1].isupper():
            an = c.an(i)
            if not _has_proper(an) and any((a.get('BASEFORM') or '').lower() in _PIENET_ALKUT for a in an):
                c.add(tok.start, tok.end, 'Aakkosellisuus: kuukausien, viikonpäivien ja vuodenaikojen nimet kirjoitetaan pienellä alkukirjaimella. Jos sana on erisnimi (esim. sukunimi), älä muuta.', [c.low[i]], rule='CAP_COMMON_NOUN', cat='style', sev='style')


def _r_pron_verb(c):
    for i in range(len(c.words) - 1):
        req = _PRON_VERB_REQ.get(c.low[i])
        if not req or c.low[i + 1] in _KIELTO:
            continue
        all_an = c.an(i + 1)
        van = [a for a in all_an if a.get('CLASS') == 'teonsana' and a.get('MOOD') in ('indicative', 'potential', 'conditional', 'imperative')]
        if not van or len(van) < len(all_an):
            continue
        if any(a.get('NEGATIVE') in ('true', 'both', True) for a in van) and any(_neg_base(c.low[k]) in _KIELTO for k in range(max(0, i - 3), i)):
            continue
        pers = [(a.get('PERSON'), a.get('NUMBER')) for a in van if a.get('PERSON') in ('1', '2', '3')]
        if not pers or req in pers:
            continue
        fnd, prev, cur = pers[0], c.words[i], c.words[i + 1]
        form = _OLLA_PARADIGM.get((van[0].get('TENSE'), req[0], req[1])) if van[0].get('BASEFORM') == 'olla' else None
        c.add(cur.start, cur.end, f'Persoonakongruenssi: pronominin "{prev.text}" kanssa verbin tulee olla {"monikon" if req[1] == "plural" else "yksikön"} {req[0]}. persoonassa, mutta "{cur.text}" on {"yksikön" if fnd[1] == "singular" else "monikon"} {fnd[0]}. persoonaa.', [form] if form else [], rule='PRON_VERB_AGREEMENT', cat='grammar', sev='error')


def _split_tu_clitic(word):
    if word.endswith(('tu', 'ty')):
        return word, ''
    for suf in _TU_CLITICS:
        if word.endswith(suf) and word[:-len(suf)].endswith(('tu', 'ty')):
            return word[:-len(suf)], suf
    return '', ''


def _passive_only_participle_verb(analyses):
    verbs = set()
    for a in analyses:
        m = _RE_XP.search(a.get('FSTOUTPUT') or '') if a.get('CLASS') == 'laatusana' and a.get('PARTICIPLE') == 'past_passive' else None
        if not m:
            return None
        verbs.add(m.group(1))
    return verbs.pop() if len(verbs) == 1 else None


def check_active_perfect_passive_participle(sent_text, offset, words, voikko, cache):
    """"Minä olen menty" -> "olen mennyt" (VISK §1292)."""
    out = []
    for i, tok in enumerate(words):
        low = tok.lower
        num = _OLLA_NON3.get(low)
        if num is None and low == 'ole' and i > 0 and words[i - 1].lower in _NEG_FOR_OLE:
            num = 'plural' if words[i - 1].lower in ('emme', 'ette', 'eivät') else 'singular'
        if num is None:
            continue
        j = i + 1 + (1 if i + 1 < len(words) and words[i + 1].lower in _PERFECT_ADV else 0)
        if j >= len(words) or sent_text[words[j - 1].end:words[j].start].strip():
            continue
        nxt = words[j]
        base, clitic = _split_tu_clitic(nxt.lower)
        if not base or (verb := _passive_only_participle_verb(_analyze(voikko, nxt.text, cache))) not in _INTRANSITIVE_NUT:
            continue
        sg, pl = _INTRANSITIVE_NUT[verb]
        brepl = pl if num == 'plural' else sg
        q = clitic in ('ko', 'kö')
        repl = brepl if q else brepl + clitic
        ex = f'{words[i - 1].text}kö ole {brepl}' if low == 'ole' and i > 0 and words[i - 1].lower in _NEG_FOR_OLE else f'{tok.text}ko {brepl}'
        hint = f' Kysymysliite siirretään apuverbiin: "{ex}".' if q else ''
        out.append(Suggestion('PERFECT_PASSIVE_PARTICIPLE', 'grammar', 'error', offset + nxt.start, offset + nxt.end,
            f'Aktiivin perfekti muodostetaan NUT-partisiipilla ("{tok.text} {repl}"). TU-partisiippi kuuluu passiivin perfektiin, jossa apuverbi on yksikön 3. persoonassa ("on {nxt.text}").{hint}',
            [] if q else [repl]))
    return out


# --- Typografia ja merkit (ohjepankki) ---

def _range_ok(a, b):
    if (len(a) == 4 and 1800 <= int(a) <= 2199) or (len(b) == 4 and 1800 <= int(b) <= 2199):
        return not (len(a) == 4 and len(b) == 2 and 1 <= int(b) <= 12)
    return len(a) <= 2 and len(b) <= 2 and not (len(b) == 1 and len(a) >= 2)


def _check_fulltext_typo(text, offset, has_digit):
    out, low = [], text.lower()
    if '.' in text and ('klo.' in low or 'nro.' in low or 'hlö.' in low):
        out += [Suggestion('TYPO_ABBR_NO_DOT', 'spelling', 'warning', offset + m.start(), offset + m.end(),
                           f'Sisälyhenteen "{m.group(1).lower()}" perään ei tule pistettä.', [m.group(1)]) for m in _RE_ABBR_NODOT.finditer(text)]
    if any(ch in text for ch in '?!;:.'):
        out += [Suggestion('TYPO_SPACE_BEFORE_PUNCT', 'style', 'warning', offset + m.start(), offset + m.end(),
                           f'Välimerkin "{m.group(2) or m.group(4)}" eteen ei tule välilyöntiä.', [m.group(2) or m.group(4)])
                for m in _RE_SP_BEFORE.finditer(text)]
    if '?' in text or '!' in text:
        out += [Suggestion('TYPO_PUNCT_SPACE', 'style', 'warning', offset + m.start(1), offset + m.end(1),
                           f'Välimerkin "{m.group(1)}" jälkeen tulee välilyönti.', [m.group(1) + ' '])
                for m in _RE_PUNCT_SP.finditer(text) if not _url_or_email(text, m.start(), m.end())]
    if ' - ' in text:
        out += [Suggestion('TYPO_DASH_HYPHEN', 'style', 'style', offset + m.start(1), offset + m.end(1),
                           'Ajatusviivana käytetään pidempää viivaa (" – "), ei yhdysmerkkiä (" - ").', [' \u2013 '])
                for m in _RE_DASH_HY.finditer(text) if not _url_or_email(text, m.start(), m.end())]
    if '(' in text:
        out += [Suggestion('TYPO_PAREN_SPACE', 'style', 'warning', offset + m.start(), offset + m.end(),
                           'Sulkeen sisäpuolelle ei tule välilyöntiä.', ['(']) for m in _RE_PAREN_L.finditer(text)]
    if ')' in text:
        out += [Suggestion('TYPO_PAREN_SPACE', 'style', 'warning', offset + m.start(), offset + m.end(),
                           'Sulkeen sisäpuolelle ei tule välilyöntiä.', [')']) for m in _RE_PAREN_R.finditer(text)]
    if not has_digit:
        return out
    if 'klo' in low or 'kello' in low:
        if ':' in text:
            for m in _RE_CLOCK_COLON.finditer(text):
                if (hh := int(m.group(2))) <= 24 and int(m.group(3)) <= 59:
                    fix = f'{m.group(1)} {hh}.{m.group(3)}'
                    out.append(Suggestion('TYPO_CLOCK_FORMAT', 'style', 'style', offset + m.start(), offset + m.end(), f'Suomenkielisessä asiatekstissä tunnit ja minuutit erotetaan pisteellä ("{fix}"). Ohje on suositus.', [fix]))
        out += [Suggestion('TYPO_CLOCK_FORMAT', 'style', 'style', offset + m.start(), offset + m.end(), 'Kellonaikaan ei yleensä merkitä etunollaa ("klo 9.15"). Ohje on suositus.', [])
                for m in _RE_CLOCK_ZERO.finditer(text) if int(m.group(2)) <= 9]
    if '-' in text:
        for m in _RE_DATE_ISO.finditer(text):
            if 1 <= (mo := int(m.group(2))) <= 12 and 1 <= (d := int(m.group(3))) <= 31:
                fix = f'{d}.{mo}.{int(m.group(1))}'
                out.append(Suggestion('TYPO_DATE_FORMAT', 'style', 'warning', offset + m.start(), offset + m.end(), f'Suomenkielisessä tekstissä päiväys merkitään nousevasti pistein ("{fix}"). Laskeva ISO-muoto on standardinmukainen mutta ei suositeltu.', [fix]))
    if '/' in text:
        for m in _RE_DATE_SLASH.finditer(text):
            a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 0 < a <= 31 and 0 < b <= 31:
                repl = [f'{a}.{b}.{y}'] if a > 12 >= b else [f'{b}.{a}.{y}'] if b > 12 >= a else []
                out.append(Suggestion('TYPO_DATE_FORMAT', 'style', 'warning', offset + m.start(), offset + m.end(), 'Suomenkielisessä tekstissä päiväys merkitään pistein, ei kauttaviivoin ("3.4.2025").', repl))
    for m in _RE_NUMG5.finditer(text):
        num, prev = m.group(1), text[max(0, m.start() - 24):m.start()].rstrip().rsplit(' ', 1)[-1]
        if not (_RE_NUMG_COMP.match(text, m.end()) or (len(prev) >= 2 and prev.isalpha() and prev.isupper()) or (len(num) == 5 and text[m.end():].lstrip(' \u00a0')[:1].isupper())):
            fix = _group_digits(num)
            out.append(Suggestion('TYPO_NUMBER_GROUP', 'style', 'warning', offset + m.start(1), offset + m.end(1), f'Luku ryhmitellään kolmen numeron ryhmiin lopusta alkaen ("{fix}").', [fix]))
    for m in _RE_NUMG4.finditer(text):
        fix = _group_digits(m.group(1))
        out.append(Suggestion('TYPO_NUMBER_GROUP', 'style', 'warning', offset + m.start(1), offset + m.end(1), f'Luku ryhmitellään kolmen numeron ryhmiin lopusta alkaen ("{fix}").', [fix]))
    return out


def check_typography(sent_text, offset, clock=False):
    has_digit = not _DIGITS.isdisjoint(sent_text)
    if clock:
        return _check_fulltext_typo(sent_text, offset, has_digit) if (has_digit or any(ch in sent_text for ch in '.?!;:-()')) else []
    out, low = [], sent_text.lower()
    if has_digit:
        if '%' in sent_text:
            out += [Suggestion('TYPO_PERCENT_SPACE', 'style', 'warning', offset + m.start(), offset + m.end(), 'Numeron ja prosenttimerkin väliin tulee välilyönti ("10 %").', [m.group(1) + '\u00a0%']) for m in _RE_PERCENT.finditer(sent_text)]
        if '€' in sent_text or '$' in sent_text or '£' in sent_text:
            out += [Suggestion('TYPO_CURRENCY_SPACE', 'style', 'warning', offset + m.start(), offset + m.end(), 'Numeron ja rahayksikön tunnuksen väliin tulee välilyönti ("29,90 €").', [m.group(1) + '\u00a0' + m.group(2)]) for m in _RE_CURRENCY.finditer(sent_text)]
        out += [Suggestion('TYPO_UNIT_SPACE', 'style', 'warning', offset + m.start(), offset + m.end(), f'Numeron ja mittayksikön väliin tulee välilyönti ("{m.group(1)} {m.group(2)}").', [f'{m.group(1)}\u00a0{m.group(2)}']) for m in _RE_UNIT_SP.finditer(sent_text)]
        if 'luv' in low or 'vuot' in low or 'luku' in low:
            for m in _RE_NUM_HY.finditer(sent_text):
                num, tail = (m.group(1), m.group(2)) if m.group(1) is not None else (m.group(3), m.group(4))
                fix = f'{num}-{tail}'
                out.append(Suggestion('TYPO_NUM_HYPHEN', 'style', 'warning', offset + m.start(), offset + m.end(),
                                      f'Numeron ja yhdyssanan loppuosan väliin tulee yhdysmerkki ("{fix}").', [fix]))
        if '.' in sent_text:
            out += [Suggestion('TYPO_DECIMAL_POINT', 'style', 'warning', offset + m.start(), offset + m.end(), f'Suomenkielisessä tekstissä desimaaliluvun erottimena on pilkku ("{m.group(1)},{m.group(2)}"), ei piste.', [f'{m.group(1)},{m.group(2)}']) for m in _RE_DEC_PT.finditer(sent_text)]
        if '-' in sent_text:
            for m in _RE_RANGE.finditer(sent_text):
                a, b = m.group(1), m.group(2)
                if not _range_ok(a, b):
                    continue
                prev = sent_text[max(0, m.start() - 12):m.start()].rstrip().rsplit(' ', 1)[-1].rstrip(':').lower()
                if len(a) == 4 and len(b) == 4 and (a[0] == '0' or b[0] == '0' or prev.split('-')[0] in ('issn', 'isbn', 'ismn', 'doi', 'sku', 'id') or _RE_ID_SUF.search(prev)):
                    continue
                before, after = sent_text[:m.start()].rstrip(), sent_text[m.end():].lstrip()
                if after.startswith('='):
                    tok = after[1:].lstrip().split()[0].rstrip('.,;:!?)]') if after[1:].strip() else ''
                    if tok and (tok[0].isdigit() or tok[0] in '+-(' or _RE_EQ_RHS.fullmatch(tok)):
                        continue
                if before and ((before[-1] in '=+-*/' and (before[:-1].rstrip()[-1:] or ' ') in '0123456789+-*/(') or (before[-1] == '(' and (before[:-1][-1:] or ' ') in '0123456789+-*/(')):
                    continue
                fix = f'{a}\u2013{b}'
                out.append(Suggestion('TYPO_RANGE_HYPHEN', 'style', 'warning', offset + m.start(), offset + m.end(), f'Lukujen rajakohtien ja osapuolten tulosten välissä käytetään ajatusviivaa ("{fix}"), ei yhdysmerkkiä.', [fix]))
    if '"' in sent_text:
        out += [Suggestion('TYPO_QUOTE_MARK', 'style', 'warning', offset + m.start(), offset + m.end(), 'Suomenkielisessä tekstissä käytetään kaarevia lainausmerkkejä (””), ei suoria lainausmerkkejä (").', ['\u201d']) for m in _RE_QUOTE.finditer(sent_text)]
    if ',' in sent_text:
        out += [Suggestion('PUNCT_COMMA_SPACE', 'style', 'warning', offset + m.start(1), offset + m.end(1), 'Pilkun jälkeen tulee välilyönti (", ").', [', '])
                for m in _RE_COMMA_SP.finditer(sent_text) if not _url_or_email(sent_text, m.start(), m.end())]
    if any(k in low for k in _ABBR_TRIG):
        out += [Suggestion('TYPO_ABBR_DOT', 'spelling', 'warning', offset + m.start(), offset + m.end(), f'Lyhenteen perässä on piste ("{m.group(1).lower()}.").', [m.group(1) + '.']) for m in _RE_ABBR.finditer(sent_text)]
    if '.' in sent_text and ('ss.' in sent_text or 'vv.' in sent_text):
        out += [Suggestion('ABBR_SS_VV', 'style', 'style', offset + m.start(), offset + m.end(), f'Lyhenne "{m.group(1)}." on vanhentunut; nykyisin käytetään lyhennettä "{m.group(1)[0]}.".', [m.group(1)[0] + '.']) for m in _RE_SS_VV.finditer(sent_text)]
    return out


# --- Pilkkusäännöt ---

def _r_comma_subord(c):
    for i in range(2, len(c.words)):
        low = c.low[i]
        if low not in _SUBORD or c.words[i].text[:1].isupper() or not c.empty[i - 1] or c.low[i - 1] in _SUBORD_SKIP:
            continue
        if (low == 'että' and 'sekä' in c.low[max(0, i - 6):i]) or (low == 'vaikka' and i + 1 < len(c.words) and c.low[i + 1] in _VAIKKA_SKIP):
            continue
        t = c.words[i].text
        c.add(c.gap_start(i), c.words[i].end, f'Alistuskonjunktiolla "{t}" alkava sivulause erotetaan päälauseesta pilkulla (", {t}").', [', ' + t], rule='PUNCT_COMMA_SUBORD')


def _r_comma_relative(c):
    for i in range(1, len(c.words)):
        low = c.low[i]
        if low not in _REL_ALL or c.words[i].text[:1].isupper() or not c.empty[i - 1] or c.low[i - 1] in _REL_SKIP:
            continue
        if i + 1 < len(c.words):
            if c.low[i + 1] in _GEN_SKIP or (low == 'mitä' and any(a.get('COMPARISON') == 'superlative' for a in c.an(i + 1))):
                continue
            if low in _REL_QUANT and any(a.get('CLASS') in _REL_NOM and not a.get('PARTICIPLE') for a in c.an(i + 1)):
                continue
        t = c.words[i].text
        c.add(c.gap_start(i), c.words[i].end, f'Relatiivipronominilla "{t}" alkava relatiivilause erotetaan päälauseesta pilkulla (", {t}").', [', ' + t], rule='PUNCT_COMMA_RELATIVE')


def _r_comma_rinnastus(c):
    for i in range(1, len(c.words)):
        low = c.low[i]
        if low not in _RINN or c.words[i].text[:1].isupper() or not c.empty[i - 1] or c.low[i - 1] in _RINN_SKIP:
            continue
        if low in ('ja', 'tai'):
            if i < 3 or c.words[i - 1].text.endswith('-') or i + 2 >= len(c.words):
                continue
            pan = c.an(i - 1)
            if not pan or not _nom_subj(c.an(i + 1)):
                continue
            van = c.an(i + 2)
            if (c.low[i + 2] in ('eivät', 'eivätkö') or any(a.get('NUMBER') == 'plural' for a in van)) and _nom_subj(pan):
                continue
            if (_neg_base(c.low[i + 2]) in _KIELTO and c.low[i + 2] not in _NEG_3RD) or (_neg_base(c.low[i + 2]) not in _KIELTO and not _fin_pers(van, act3=True)):
                continue
        else:
            if i + 1 >= len(c.words):
                continue
            if (_neg_base(c.low[i + 1]) in _KIELTO and c.low[i + 1] not in _NEG_3RD) or (_neg_base(c.low[i + 1]) not in _KIELTO and not _fin_pers(c.an(i + 1), act3=True)):
                continue
        t = c.words[i].text
        c.add(c.gap_start(i), c.words[i].end, f'Kokonaisia päälauseita yhdistävän konjunktion "{t}" edellä on pilkku (", {t}").', [', ' + t], rule='PUNCT_COMMA_RINNASTUS')


def _r_comma_mutta_vaan(c):
    for i in range(1, len(c.words) - 2):
        if c.low[i] not in ('mutta', 'vaan') or ',' in c.gaps[i - 1] or _neg_base(c.low[i + 1]) in _KIELTO or c.low[i + 1].startswith('älä'):
            continue
        san = c.an(i + 1)
        if not san or not _nom_subj(san) or (_neg_base(c.low[i + 2]) not in _KIELTO and not _fin_pers(c.an(i + 2))):
            continue
        t = c.words[i].text
        c.add(c.gap_start(i), c.words[i].end, f'Kokonaisia päälauseita erottavan konjunktion "{t}" edellä on pilkku (", {t}").', [', ' + t], rule='PUNCT_COMMA_MUTTA_VAAN')


def _r_comma_kuin(c):
    for i in range(1, len(c.words)):
        if c.low[i] != 'kuin' or c.gaps[i - 1].strip() != ',' or c.low[i - 1] in _KUIN_ALLOW:
            continue
        if not any(a.get('COMPARISON') == 'comparative' for a in c.an(i - 1)) and any(_fin_any(c.an(w.text)) for w in c.words[i + 1:i + 5]):
            continue
        c.add(c.words[i - 1].end, c.words[i].end, f'Vertailevan kuin-sanan edellä ei käytetä pilkkua ("{c.words[i - 1].text} kuin").', [' kuin'], rule='PUNCT_COMMA_KUIN')


def _r_comma_johtolause(c):
    for m in _RE_JOHTO.finditer(c.text):
        opener = max(c.text.rfind(q, 0, m.start() + 1) for q in '”"“')
        if m.group(1) in '!?….' or (opener > 0 and c.text[:opener].strip()):
            continue
        s, e = m.start() + 1, m.start(4)
        c.add(s, e, f'Väittämän muotoisen lainauksen ja johtolauseen väliin tulee pilkku ("…", {m.group(4)} …).', [c.text[s] + ',' + c.text[s + 1:e]], rule='PUNCT_COMMA_JOHTOLAUSE')


def _lv_marker(c, idx):
    return any((a.get('MOOD') in ('E-infinitive', 'A-infinitive') and a.get('POSSESSIVE')) or (a.get('MOOD') == 'MA-infinitive' and a.get('SIJAMUOTO') == 'ulkoolento' and a.get('CLASS') == 'teonsana') or (a.get('PARTICIPLE') == 'past_passive' and a.get('POSSESSIVE')) for a in c.an(idx))


def _lv_first_fin(c):
    for i in range(len(c.words)):
        an = c.an(i)
        if not any(a.get('INFINITIVE') or a.get('MOOD', '').endswith('-infinitive') or a.get('PARTICIPLE') for a in an) and _fin_any(an):
            return i
    return len(c.words)


def _r_comma_lauseenvastike(c):
    seen, n = set(), len(c.words)

    def flag(i, why):
        s = c.words[i].end
        if c.low[i + 1] not in _LV_CONJ and c.gaps[i].strip() == ',' and s not in seen:
            seen.add(s)
            c.add(s, c.words[i + 1].start, f'Lauseenvastiketta ei eroteta pilkulla ({why}).', [' '], rule='PUNCT_COMMA_LAUSEENVASTIKE')

    if n >= 3:
        w0_lv = _lv_marker(c, 0)
        is_ilman = not w0_lv and c.low[0] == 'ilman' and any(a.get('CLASS') == 'suhdesana' for a in c.an(0))
        gen_pat = False
        if not w0_lv and not is_ilman and any(a.get('SIJAMUOTO') == 'omanto' for a in c.an(0)):
            fin = _lv_first_fin(c)
            gen_pat = any((a.get('CLASS') == 'teonsana' and a.get('MOOD') == 'E-infinitive') or (a.get('PARTICIPLE') == 'past_passive' and a.get('SIJAMUOTO') == 'osanto') for j in range(1, min(fin, n - 1)) for a in c.an(j))
        if w0_lv or gen_pat or (is_ilman and c.low[1] != 'muuta'):
            fin = _lv_first_fin(c)
            for i in range(min(fin, n - 1)):
                if c.gaps[i].strip() == ',':
                    if is_ilman and (c.low[1] == 'että' or any(c.low[k] in ('ja', 'tai', 'sekä', 'eli', 'vai') for k in range(i + 1, fin))):
                        break
                    flag(i, f'"{c.words[0].text} ..."')
                    break
    for i in range(n):
        if i > 0 and c.gaps[i - 1].strip() == ',':
            if _lv_marker(c, i):
                flag(i - 1, f'"{c.words[i].text}"-alkuinen vastike')
            elif c.low[i] == 'ilman' and any(a.get('CLASS') == 'suhdesana' for a in c.an(i)) and not (i + 1 < n and c.low[i + 1] in ('muuta', 'että')) and ',' not in c.text[:c.words[i - 1].end]:
                flag(i - 1, 'ilman-rakenne')
        if i + 1 < n and c.gaps[i].strip() == ',' and _lv_marker(c, i):
            flag(i, f'"{c.words[i].text}"-paatteinen vastike')


def _r_comma_list_ja(c):
    if c.text.count(',') < 2:
        return
    for i in range(2, len(c.words)):
        if c.low[i] not in _LJA_CONJ or c.gaps[i - 1].strip() != ',':
            continue
        j = i - 2
        while j >= 0 and c.gaps[j].strip() != ',':
            j -= 1
        if j < 0 or 'kuten' in c.low[j + 1:i] or any(_fin_any(c.an(k)) for k in range(j + 1, i)) or any(_fin_any(c.an(k)) for k in range(i + 1, len(c.words))):
            continue
        t = c.words[i].text
        c.add(c.words[i - 1].end, c.words[i].start, f'Luettelon viimeisen osan {t}-sanan edella ei kayteta pilkkua.', [f' {t}'], rule='PUNCT_COMMA_LIST_JA')


def _is_iq_word(c, i):
    ql = c.low[i]
    return ql in _IQ_QWORDS or (len(ql) >= 4 and ql.endswith(('ko', 'kö')) and any(a.get('CLASS') == 'teonsana' for a in c.an(i)))


def _r_comma_indirect_q(c):
    for i in range(1, len(c.words) - 1):
        if _is_iq_word(c, i) and c.empty[i - 1] and c.low[i + 1] not in _GEN_SKIP and any(a.get('CLASS') == 'teonsana' and a.get('BASEFORM') in _IQ_MATRIX for a in c.an(i - 1)):
            c.add(c.words[i - 1].end, c.words[i].start, f'Epäsuora kysymyslause erotetaan päälauseesta pilkulla ("{c.words[i - 1].text}, {c.words[i].text}").', [', '], rule='PUNCT_COMMA_INDIRECT_QUESTION')


def _r_etta_question(c):
    for i in range(1, len(c.words) - 1):
        if c.low[i] != 'että' or c.gaps[i - 1].strip() != ',' or not c.empty[i]:
            continue
        if (i + 2 < len(c.words) and c.low[i + 2] in _GEN_SKIP) or not _is_iq_word(c, i + 1):
            continue
        if any(a.get('CLASS') == 'teonsana' and a.get('BASEFORM') in _IQ_MATRIX for a in c.an(i - 1)):
            c.add(c.words[i].start, c.words[i + 1].start,
                  'Neutraalissa asiatyylissä epäsuoran kysymyslauseen edeltä jätetään "että" pois.',
                  [''], rule='STYLE_ETTA_QUESTION', sev='style')


def _r_comma_titles(c):
    for i in range(len(c.words) - 2):
        if c.low[i] not in _TITLES or c.low[i + 1] not in _TITLES or not c.empty[i]:
            continue
        a, b, nxt = c.words[i], c.words[i + 1], c.words[i + 2]
        if not nxt.text[:1].isupper() or (b.text[:1].isupper() and not b.text.isupper()):
            continue
        if all(any(an.get('CLASS') in ('nimisana', 'lyhenne') and an.get('SIJAMUOTO') in ('nimento', None) for an in c.an(k)) for k in (i, i + 1)) and not (i > 0 and any(an.get('SIJAMUOTO') == 'omanto' or an.get('CLASS') == 'nimisana_laatusana' for an in c.an(i - 1))):
            c.add(a.end, b.start, f'Nimeä täsmentävien perusmuotoisten titteleiden välissä on pilkku ("{a.text}, {b.text}").', [', '], rule='PUNCT_COMMA_TITLES')


def _r_comma_kuten(c):
    for i in range(1, len(c.words)):
        if c.low[i] != 'kuten' or not c.empty[i - 1]:
            continue
        for k in range(i + 1, min(i + 6, len(c.words))):
            if not c.empty[k - 1] or c.low[k] in _KUTEN_BREAK:
                break
            if _fin_any(c.an(k)):
                c.add(c.words[i - 1].end, c.words[i].start, 'Kuten-jakso, joka sisältää verbin, erotetaan päälauseesta pilkulla (", kuten").', [', '], rule='PUNCT_COMMA_KUTEN')
                break


def _r_comma_mita_sita(c):
    if c.low and c.low[0] == 'mitä':
        for j in range(2, len(c.words)):
            if c.low[j] == 'sitä':
                if c.empty[j - 1] and any(a.get('COMPARISON') == 'comparative' for k in range(1, j) for a in c.an(k)):
                    c.add(c.words[j - 1].end, c.words[j].start, 'Tasapainoisen mitä–sitä-rakenteen jäsenet erotetaan toisistaan pilkulla (", sitä").', [', '], rule='PUNCT_COMMA_MITA_SITA')
                break
    for second, firsts in _PAIR_SECONDS:
        seen = False
        for i, low in enumerate(c.low):
            if not seen and low in firsts:
                seen = True
            elif seen and low == second:
                if c.empty[i - 1] and c.low[i - 1] not in _PAIR_SKIP:
                    c.add(c.words[i - 1].end, c.words[i].start, f'Tasapainoisen sanaparin jäsenet erotetaan toisistaan pilkulla (", {second}").', [', '], rule='PUNCT_COMMA_MITA_SITA')
                break


# --- Sanaparit, sananvalinta ja toisteisuus ---

def _r_sanapari(c):
    for i, low in enumerate(c.low):
        if fixed := _SANAPARI_APART.get(low):
            t = c.words[i]
            c.add(t.start, t.end, f'Kiteytynyt sanapari kirjoitetaan erilleen: "{fixed}".', [_case_like(t.text, fixed)], rule='TYPO_SANAPARI')
        elif i + 1 < len(c.words) and c.empty[i] and (fixed := _SANAPARI_JOIN.get((low, c.low[i + 1]))):
            a, b = c.words[i], c.words[i + 1]
            c.add(a.start, b.end, f'Kiteytynyt sana kirjoitetaan yhteen: "{fixed}".', [fixed.upper() if a.text.isupper() and b.text.isupper() else fixed.capitalize() if a.text[:1].isupper() else fixed], rule='TYPO_SANAPARI')


def _r_word_collocations(c):
    n = len(c.words)
    for i in range(n - 1):
        if not c.empty[i]:
            continue
        low, nlow = c.low[i], c.low[i + 1]
        if nlow == 'kun' and low in _TO_KUIN:
            c.add(c.words[i + 1].start, c.words[i + 1].end, f'Vertailun sanaliitossa käytetään yleiskielessä kuin-sanaa: "{low} kuin".', ['kuin'], rule='WORD_KUN_KUIN')
        elif nlow == 'kuin' and low in _TO_KUN:
            c.add(c.words[i + 1].start, c.words[i + 1].end, f'Aikaa ilmaisevassa sanaliitossa käytetään yleiskielessä kun-sanaa: "{low} kun".', ['kun'], rule='WORD_KUN_KUIN')
        elif low == 'sitä' and nlow == 'mukaan' and i + 2 < n and c.empty[i + 1] and c.low[i + 2] in ('kuin', 'kun'):
            t = c.words[i + 1]
            c.add(t.start, t.end, 'Vakiintunut sanaliitto on "sitä mukaa", ei "sitä mukaan".', ['mukaa'], rule='WORD_SITA_MUKAA')
        elif low == 'sitä' and nlow in ('huolimatta', 'riippumatta'):
            t = c.words[i]
            c.add(t.start, t.end, f'Vakiintunut sanaliitto on "siitä {nlow}", ei "sitä {nlow}".', [_case_like(t.text, 'siitä')], rule='WORD_SITA_HUOLIMATTA')
        elif low == 'enemmän':
            an = c.an(i + 1)
            if an and all(a.get('CLASS') == 'laatusana' and a.get('COMPARISON') == 'comparative' and a.get('SIJAMUOTO') == 'nimento' and a.get('NUMBER') == 'singular' for a in an):
                a, b = c.words[i], c.words[i + 1]
                c.add(a.start, b.end, f'Kaksoiskomparatiivi: käytä pelkkää vertailumuotoa ("{b.text}").', [b.text], rule='WORD_DOUBLE_COMP')


def _r_pleonasm(c):
    n = len(c.words)
    for seq, msg in _PLEONASM:
        k = len(seq)
        for i in range(n - k + 1):
            if tuple(c.low[i:i + k]) == seq and all(c.empty[i:i + k - 1]):
                c.add(c.words[i].start, c.words[i + k - 1].end, msg, rule='STYLE_PLEONASM', sev='style')


def _r_postp_pron(c):
    for i in range(len(c.words) - 1):
        if c.empty[i] and (fix := _POSTP_PRON.get((c.low[i], c.low[i + 1]))):
            if c.low[i + 1] == 'mukaan' and i + 2 < len(c.words) and c.low[i + 2] in ('lukien', 'luettuna'):
                continue
            a, b = c.words[i], c.words[i + 1]
            c.add(a.start, b.end, f'Postposition "{b.text}" kanssa pronomini on genetiivissä ja vaatii omistusliitteen: "{fix}".',
                  [_case_like(a.text, fix)], rule='POSTP_PRON_CASE', cat='grammar', sev='error')


_PRON_KEYS, _PERF_KEYS = frozenset(_PRON_VERB_REQ), frozenset(_OLLA_NON3) | _fs('ole')
_COLLOC_KEYS = _fs('kun kuin enemmän huolimatta riippumatta')


def run_rules(sent_text, offset, tokens, voikko, cache, before=''):
    """Ajaa kaikki lausetason säännöt yhdellä esilasketulla kontekstilla."""
    words = [t for t in tokens if t.is_word]
    out, n = check_typography(sent_text, offset), len(words)
    if n == 0:
        return out
    c = _Ctx(sent_text, offset, words, voikko, cache, before)
    w = c.wset
    if w & _SANAPARI_TRIG:
        _r_sanapari(c)
    if n < 2:
        return out + c.out
    _r_double_word(c)
    if w & _NEG_ALL:
        _r_negation(c)
    if 'on' in w or 'ovat' in w:
        _r_olla(c)
    if w & _PRON_KEYS:
        _r_pron_verb(c)
    _r_sg_subj_pl_verb(c)
    if (w & _NUM_NOM) or not _DIGITS.isdisjoint(sent_text):
        _r_num_noun_case(c)
    _r_attr_agreement(c)
    if 'mutta' in w or 'vaan' in w:
        _r_comma_mutta_vaan(c)
    if n >= 3 and (w & _SUBORD):
        _r_comma_subord(c)
    if w & _REL_ALL:
        _r_comma_relative(c)
    if w & _RINN:
        _r_comma_rinnastus(c)
    if ',' in sent_text:
        if 'kuin' in w:
            _r_comma_kuin(c)
        _r_comma_lauseenvastike(c)
        if n >= 3:
            _r_comma_list_ja(c)
    if '"' in sent_text or '\u201d' in sent_text:
        _r_comma_johtolause(c)
    if n >= 3:
        _r_comma_indirect_q(c)
        if 'että' in w and ',' in sent_text:
            _r_etta_question(c)
        if w & _TITLES:
            _r_comma_titles(c)
    if 'kuten' in w:
        _r_comma_kuten(c)
    if w & _PAIR_TRIG:
        _r_comma_mita_sita(c)
    if w & _COLLOC_KEYS:
        _r_word_collocations(c)
    if w & _PLEONASM_TRIG:
        _r_pleonasm(c)
    if w & _POSTP_KEYS:
        _r_postp_pron(c)
    _r_lowercase_names(c)
    out += c.out
    if w & _PERF_KEYS:
        out += check_active_perfect_passive_participle(sent_text, offset, words, voikko, cache)
    return out
