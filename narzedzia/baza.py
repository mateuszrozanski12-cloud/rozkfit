#!/usr/bin/env python3
"""Baza produktów dla krajów Europy z Open Food Facts (licencja ODbL).

Wynik: baza/<kraj>.json = {"v": data, "src": ..., "p": [[nazwa, kcal, białko, tłuszcz, węgle, porcja_g, nutri, kod, [błonnik, cukry, sód mg]?], ...]}
Bez dodatkowych bibliotek. Test: python3 baza.py plik.csv.gz folder
"""
import gzip, heapq, json, os, re, sys, time, unicodedata, urllib.request, datetime, collections

URL = 'https://static.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz'
MAX = 100000   # produktów na kraj
REGION = 40000  # tyle najwyżej z każdego sąsiada, gdy własnych jest mało
BRAKI = 300  # ile popularnych produktów bez wartości wypisać dla Polski

# kod: (tagi w Open Food Facts, sąsiedzi do uzupełnienia)
K = {
 'pl': (['poland'], []), 'de': (['germany'], []), 'gb': (['united-kingdom'], []), 'fr': (['france'], []),
 'nl': (['netherlands'], ['be']), 'hr': (['croatia'], ['ba', 'rs', 'si', 'me', 'at']), 'rs': (['serbia'], ['me', 'ba', 'hr', 'mk', 'si', 'hu']),
 'es': (['spain'], []), 'it': (['italy'], []), 'pt': (['portugal'], ['es']), 'be': (['belgium'], ['fr', 'nl']),
 'lu': (['luxembourg'], ['fr', 'de', 'be']), 'ie': (['ireland'], ['gb']), 'ch': (['switzerland'], ['de', 'fr', 'it']),
 'at': (['austria'], ['de']), 'se': (['sweden'], []), 'no': (['norway'], ['se', 'dk']), 'dk': (['denmark'], ['se', 'de']),
 'fi': (['finland'], ['se']), 'is': (['iceland'], ['dk', 'gb']), 'ee': (['estonia'], ['lv', 'lt', 'fi']),
 'lv': (['latvia'], ['lt', 'ee', 'pl']), 'lt': (['lithuania'], ['lv', 'pl']), 'cz': (['czech-republic', 'czechia'], ['sk']),
 'sk': (['slovakia'], ['cz', 'hu', 'pl']), 'hu': (['hungary'], ['sk', 'at']), 'ro': (['romania'], ['md', 'hu']), 'bg': (['bulgaria'], ['ro', 'gr']),
 'ua': (['ukraine'], ['md', 'pl']), 'md': (['moldova', 'republic-of-moldova'], ['ro', 'ua', 'bg']), 'si': (['slovenia'], ['hr', 'at']),
 'ba': (['bosnia-and-herzegovina'], ['hr', 'rs', 'si', 'at']), 'me': (['montenegro'], ['rs', 'ba', 'hr', 'si', 'it']),
 'mk': (['north-macedonia', 'macedonia', 'republic-of-macedonia', 'the-former-yugoslav-republic-of-macedonia'], ['rs', 'bg', 'gr']),
 'al': (['albania'], ['it', 'gr', 'rs']), 'am': (['armenia'], ['ua', 'md', 'bg']), 'gr': (['greece'], ['cy']), 'cy': (['cyprus'], ['gr', 'gb']), 'mt': (['malta'], ['gb', 'it']),
}
TAG = {'en:' + t: k for k, (tags, _) in K.items() for t in tags}
_Z = {'de': 'BLS 4.0, Max Rubner-Institut, CC BY 4.0', 'gb': 'CoFID 2021, Public Health England, OGL v3.0', 'fi': 'Fineli, THL, CC BY 4.0',
      'no': 'Matvaretabellen, Mattilsynet, CC BY 4.0', 'se': 'Livsmedelsdatabasen, Livsmedelsverket, CC BY 4.0', 'dk': 'Frida, DTU Fødevareinstituttet, CC BY 4.0',
      'fr': 'Ciqual 2025, Anses, Licence Ouverte 2.0'}
ZRODLA = {**_Z, 'at': _Z['de'], 'ch': _Z['de'] + '; ' + _Z['fr'], 'lu': _Z['de'] + '; ' + _Z['fr'], 'be': _Z['fr'], 'ie': _Z['gb'], 'mt': _Z['gb']}
BAD = {'unknown', 'inconnu', 'unbekannt', 'desconocido', 'nieznany', 'test', 'product', 'produkt', 'n/a', 'na', 'none', 'null', 'xxx'}


# Początek kodu kreskowego nadany w danym kraju: takie produkty są wyżej w jego pliku.
GS1 = {
 'pl': ('590',), 'de': ('40', '41', '42', '43', '440'), 'gb': ('50',), 'fr': ('30', '31', '32', '33', '34', '35', '36', '37'), 'nl': ('87',), 'hr': ('385',),
 'rs': ('860',), 'es': ('84',), 'it': ('80', '81', '82', '83'), 'pt': ('560',), 'be': ('54',), 'lu': ('54',), 'ie': ('539',), 'ch': ('76',),
 'at': ('90', '91'), 'se': ('73',), 'no': ('70',), 'dk': ('57',), 'fi': ('64',), 'is': ('569',), 'ee': ('474',), 'lv': ('475',), 'lt': ('477',),
 'cz': ('859',), 'sk': ('858', '859'), 'hu': ('599',), 'ro': ('594',), 'bg': ('380',), 'ua': ('482',), 'md': ('484',), 'si': ('383',), 'ba': ('387',),
 'me': ('389', '860'), 'mk': ('531',), 'al': ('530',), 'am': ('485',), 'gr': ('520', '521'), 'cy': ('529', '520'), 'mt': ('535',),
}
# Kod nadany w jednym kraju, a w Open Food Facts nikt tego kraju nie zaznaczył: i tak dodajemy.
# Bez kodów wspólnych dla dwóch krajów (54, 520, 859 na Słowacji, 860 w Czarnogórze).
KOD = {p: k for k, ps in GS1.items() for p in ps if k not in ('lu', 'cy') and (k, p) not in (('sk', '859'), ('me', '860'))}
KOD['520'] = 'gr'


def kod_kraju(code):
    return KOD.get(code[:3]) or KOD.get(code[:2]) if len(code) == 13 else None


# Sieci, które działają w Polsce i w innych krajach: ich marki własne z zagranicy idą na koniec polskiego pliku,
# żeby skan działał od razu. Tylko produkty z kodem, bo po obcej nazwie i tak nikt nie szuka.
SIECI = re.compile(r"\b(kaufland|k[- ]?classic|k[- ]?bio|k[- ]?take|k[- ]?free|k[- ]?favourites|lidl|milbona|pilos|vemondo|combino|freeway|solevita|crownfield"
                   r"|snack ?day|italiamo|alesto|harvest basket|mcennedy|freshona|baresa|chef select|tastino|belbake|golden sun|sondey|fin carré|saskia|dulano"
                   r"|aldi|milsani|gut ?bio|moser roth|choceur|just veg|trader joe'?s|auchan|carrefour)\b", re.I)
# Kraj: ile najwyżej. Z sąsiednich rynków wszystko, z dalszych tylko najpopularniejsze (większości nie ma w Polsce).
SIECI_Z = {'pl': {'cz': MAX, 'sk': MAX, 'de': MAX, 'at': MAX, 'hu': MAX, 'ro': MAX, 'lt': MAX, 'hr': MAX, 'bg': MAX, 'fr': 2000, 'es': 2000, 'it': 1000, 'be': 1000, 'gb': 1000, 'nl': 1000}}

# Ta sama sieć w innych krajach: jej produkty z zagranicy idą na koniec pliku każdego kraju, w którym ma sklepy.
SIEC = [(re.compile(r, re.I), set(k.split())) for r, k in (
    (r"\b(lidl|milbona|pilos|vemondo|combino|freeway|solevita|crownfield|snack ?day|italiamo|alesto|harvest basket|mcennedy|freshona|baresa|chef select|tastino|belbake|golden sun|sondey|fin carré|saskia|dulano)\b",
     'hr rs pt lu ie at se dk fi ee lv lt cz sk hu ro bg si gr cy mt'),
    (r"\b(aldi|hofer|milsani|gut ?bio|moser roth|choceur|just veg|trader joe'?s)\b", 'pt lu ie at hu si'),
    (r"\b(kaufland|k[- ]?classic|k[- ]?bio|k[- ]?take|k[- ]?free|k[- ]?favourites)\b", 'cz sk ro bg hr md'),
    (r"\bcarrefour\b", 'lu ro gr al am'),
    (r"\bauchan\b", 'pt lu ro hu ua'),
    (r"\btesco\b", 'ie cz sk hu'),
    (r"\b(billa|clever)\b", 'at cz sk bg'),
    (r"\bpenny\b", 'at cz hu ro'),
    (r"\b(spar|despar|s-budget)\b", 'at hu si hr ie no dk gr cy al'),
)]
# Marki sprzedawane w całej Europie: dopełniają mniejsze kraje (ten sam jogurt czy baton jest i w Słowenii, i w Islandii).
MARKI = re.compile(r"\b(coca[- ]?cola|pepsi|fanta|sprite|7 ?up|schweppes|lipton|nestea|fuze ?tea|red bull|monster|powerade|gatorade|dr\.? pepper|mountain dew"
    r"|nestl[eé]|nesquik|nescaf[eé]|nespresso|maggi|knorr|kit ?kat|smarties|milka|oreo|toblerone|philadelphia|c[oô]te d'or|belvita|tuc"
    r"|kinder|ferrero|nutella|raffaello|tic tac|lindt|ritter sport|merci|toffifee|werther'?s|haribo|mentos|chupa chups|skittles|m ?& ?m'?s?|snickers|twix|bounty|milky way|maltesers"
    r"|lay'?s|pringles|doritos|cheetos|lorenz|crunchips|chio|kellogg'?s|cheerios|quaker|weetabix|nature valley"
    r"|danone|activia|actimel|danonino|alpro|oatly|zott|ehrmann|arla|lurpak|valio|campina|landliebe|pr[eé]sident|galbani|babybel|boursin|la vache qui rit|leerdammer|hochland|kiri|emmi|fage"
    r"|barilla|de cecco|buitoni|mutti|rummo|garofalo|ben'?s original|uncle ben'?s|heinz|hellmann'?s|calv[eé]|kikkoman|tabasco|old el paso|santa maria|patak'?s|blue dragon"
    r"|dr\.? oetker|findus|iglo|mccain|aviko|bonduelle|bird'?s eye|john west|rio mare|calvo|saupiquet|k[uü]hne|develey|thomy"
    r"|ben ?& ?jerry'?s|magnum|h[aä]agen|cornetto|carte d'or|langnese|algida"
    r"|garden gourmet|beyond meat|quorn|vivera|violife|rama|flora|becel|bertolli|wasa|finn crisp|leibniz|bahlsen|manner|loacker|lotus|biscoff|mcvitie'?s|walkers|st\.? dalfour|bonne maman|schwartau|zentis"
    r"|hipp|bebivita|evian|volvic|perrier|san pellegrino|vittel|innocent|tropicana|granini|rauch|hohes c|capri[- ]?sun|optimum nutrition|myprotein|esn|foodspring|biotech ?usa|scitec|barebells|nocco|celsius|quest|grenade|powerbar|clif|corny|huel|yfood)\b", re.I)

SIEC_Z = ['de', 'at', 'pl', 'cz', 'sk', 'hu', 'ro', 'hr', 'si', 'bg', 'lt', 'it', 'es', 'pt', 'fr', 'be', 'nl', 'gb', 'ie', 'dk', 'se', 'fi', 'gr']
SIEC_ILE = 2000   # tyle najwyżej z jednej sieci z jednego kraju


FR = {'fr', 'be', 'lu', 'ch'}
FR_WORDS = re.compile(r"\b(au|aux|avec|sans|goût|lait|mélange|noir|pâte|crème|fromage|jus d['’]|à la)\b", re.I)
CYR = {'rs', 'me', 'ba', 'mk', 'bg', 'ua', 'md', 'am'}   # tu cyrylica w nazwach jest normalna
GREEK = {'gr', 'cy'}
SR = dict(zip('абвгдђежзијклљмнњопрстћуфхцчџш', 'a b v g d đ e ž z i j k l lj m n nj o p r s t ć u f h c č dž š'.split()))


def name_for(name, k):
    """Nazwa dla kraju k: serbska cyrylica na łacinkę; None, gdy pismo jest w tym kraju obce."""
    if name.isascii():
        return name
    cyr = greek = False
    for ch in name:
        if not ch.isalpha() or ch < '\u0370':
            continue
        if '\u0400' <= ch <= '\u052f':
            cyr = True
        elif '\u0370' <= ch <= '\u03ff' or '\u1f00' <= ch <= '\u1fff':
            greek = True
        elif k == 'am' and '\u0530' <= ch <= '\u058f':
            continue  # pismo ormiańskie
        elif not '\u1e00' <= ch <= '\u1eff':
            return None  # arabskie, gruzińskie, chińskie itd.
    if greek and k not in GREEK or cyr and k not in CYR:
        return None
    if cyr and k in ('rs', 'me', 'ba'):
        t = ''.join(SR[c] if c in SR else SR[c.lower()].capitalize() if c.lower() in SR else c for c in name)
        return None if re.search('[\u0400-\u052f]', t) else t
    return name


def local(k, code, name, n):
    """Jak bardzo produkt jest „stąd”. Skany liczą się na cały świat, więc bez tego wszędzie wygrywa Francja."""
    x = 1 / (1 + 0.15 * (n - 1))
    if len(code) == 13:
        if code.startswith(GS1[k]):
            x *= 6
        elif k not in FR and code.startswith(GS1['fr']):
            x *= 0.15
        elif code.startswith(('611', '613', '619')):
            x *= 0.05  # Maroko, Algieria, Tunezja
    if k not in FR and FR_WORDS.search(name):
        x *= 0.2
    return x


def num(x):
    try:
        v = float(x)
    except ValueError:
        return None
    return v if 0 <= v < 1e6 else None


def r1(v):
    v = round(v, 1)
    return int(v) if v == int(v) else v


def key(s):
    s = unicodedata.normalize('NFKD', s.lower())
    return ' '.join(re.findall(r'\w+', ''.join(c for c in s if not unicodedata.combining(c))))


def clean(name, brand):
    name = re.sub(r'&(quot|amp|lt|gt|#39);?', lambda m: {'quot': '', 'amp': '&', 'lt': '', 'gt': '', '#39': "'"}[m[1]], name)
    name = re.sub('[\u200b-\u200f\u2060\ufeff\u00ad]', '', name)
    name = re.sub(r'\s+', ' ', name).strip(' ,.;-–|*"')
    if len(name) < 2 or key(name) in BAD or sum(c.isalpha() for c in name) < 2:
        return None
    if 'http' in name or '@' in name or re.search(r'(.)\1{4}', name):
        return None
    if name.isupper() and len(name) > 6:
        name = name.capitalize()
    brand = re.sub(r'\s+', ' ', brand.split(',')[0]).strip()
    if brand and key(brand) not in BAD and key(brand) not in key(name):
        name = f'{brand} {name}'
    if len(name) > 70:
        name = name[:70].rsplit(' ', 1)[0].rstrip(' ,.;-–|(')
    return name


def values(g):
    kcal, kj = num(g('energy-kcal_100g')), num(g('energy-kj_100g')) or num(g('energy_100g'))
    if kcal is None and kj is not None:
        kcal = kj / 4.184
    p, f, c = num(g('proteins_100g')), num(g('fat_100g')), num(g('carbohydrates_100g'))
    if kcal is None and None not in (p, f, c) and p + f + c > 0 and not num(g('alcohol_100g')):
        kcal = max(0, 4 * p + 9 * f + 4 * (c - (num(g('polyols_100g')) or 0)) + 2.4 * (num(g('polyols_100g')) or 0))  # wzór z etykiet (UE 1169/2011)
    if kcal is p is f is c is None:  # zwykła woda bez tabeli: same zera
        cat = set(g('categories_tags').split(','))
        if cat & {'en:mineral-waters', 'en:spring-waters', 'en:natural-mineral-waters'} and not any('flavo' in x or 'sweet' in x or 'enriched' in x or 'soda' in x for x in cat):
            kcal = p = f = c = 0.0
    if None in (kcal, p, f, c):
        return None, 'brak wartości'
    if kcal > 905 or p > 100 or f > 100 or c > 100 or p + f + c > 102:
        return None, 'niemożliwe liczby'
    alko = num(g('alcohol_100g')) or 0
    calc = 4 * p + 9 * f + 4 * c + 7 * 0.789 * alko
    fib, pol = num(g('fiber_100g')) or 0, num(g('polyols_100g')) or 0
    low = 4 * p + 9 * f + 4 * max(0, c - pol) + 1.6 * pol
    high = calc + 2 * fib
    if kcal > high * 1.2 + 15 and not (alko or 'alcoholic' in g('categories_tags') or 'wine' in g('categories_tags') or 'beer' in g('categories_tags')):
        return None, 'kalorie nie pasują do makro'
    if kcal < low * 0.8 - 15:
        return None, 'kalorie nie pasują do makro'
    return (r1(kcal) if kcal < 10 else round(kcal), r1(p), r1(f), r1(c)), ''


def etykieta(g):
    """[błonnik g, cukry g, sód mg] na 100 g, -1 = nie podano. Pusta lista, gdy nie ma nic."""
    f, s, na = num(g('fiber_100g')), num(g('sugars_100g')), num(g('sodium_100g'))
    m = [r1(f) if f is not None and f <= 100 else -1, r1(s) if s is not None and s <= 100 else -1, round(na * 1000) if na is not None and na <= 40 else -1]
    return [] if m == [-1, -1, -1] else [m]


def rows(src):
    with gzip.open(src, 'rt', encoding='utf-8', errors='replace', newline='\n') as fh:
        head = fh.readline().rstrip('\r\n').split('\t')
        ix = {h: i for i, h in enumerate(head)}
        for need in ('code', 'product_name', 'brands', 'countries_tags', 'energy-kcal_100g', 'proteins_100g', 'fat_100g', 'carbohydrates_100g'):
            if need not in ix:
                sys.exit(f'Zmienił się format pliku Open Food Facts: brak kolumny {need}')
        n = len(head)
        for line in fh:
            a = line.rstrip('\r\n').split('\t')
            if len(a) == n:
                yield lambda k, a=a: a[ix[k]] if k in ix else ''


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else 'off.csv.gz'
    out = sys.argv[2] if len(sys.argv) > 2 else 'baza'
    if len(sys.argv) < 2:
        for t in range(4):
            try:
                req = urllib.request.Request(URL, headers={'User-Agent': 'Rozanfit/2.0 (rozkwit.app@interia.pl)'})
                with urllib.request.urlopen(req, timeout=120) as r, open(src, 'wb') as f:
                    while b := r.read(1 << 22):
                        f.write(b)
                    want = int(r.headers.get('Content-Length') or 0)
                if want and os.path.getsize(src) != want:
                    raise OSError('pobrano tylko część pliku')
                break
            except OSError as e:
                print('Pobieranie:', e, flush=True)
                if t == 3:
                    raise
                time.sleep(30)
        print('Pobrane:', os.path.getsize(src) >> 20, 'MB', flush=True)
    heap = {k: [] for k in K}
    kodem, braki = collections.Counter(), []
    ai, z_ai = {}, 0  # wartości przepisane przez AI ze zdjęć tabeli (narzedzia/uzupelnij.py)
    try:
        ai = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uzupelnione.json'), encoding='utf-8'))
    except OSError:
        pass
    have, good, why, total = collections.Counter(), collections.Counter(), collections.Counter(), 0
    for g in rows(src):
        total += 1
        if total % 500000 == 0:
            print(total, flush=True)
        ks = {TAG[t] for t in g('countries_tags').split(',') if t in TAG}
        for k in ks:
            have[k] += 1
        code = g('code')
        if not re.fullmatch(r'\d{8,14}', code):
            code = ''
        kk = kod_kraju(code)
        dop = kk if kk and kk not in ks else None  # kraj tylko z kodu kreskowego
        if dop:
            ks.add(dop)
        if not ks:
            continue
        v, err = values(g)
        if not v and err == 'brak wartości' and code in ai:
            v, err = tuple(ai[code]), ''
            z_ai += 1
        name = clean(g('product_name') or g('generic_name'), g('brands')) if v else None
        if not name:
            why[err or 'zła nazwa'] += 1
            if 'pl' in ks and err == 'brak wartości' and code:
                nm = clean(g('product_name') or g('generic_name'), g('brands'))
                sc = num(g('unique_scans_n')) or 0
                if nm and sc:
                    braki.append((sc, nm, code))
            continue
        ns = g('nutriscore_grade').lower()
        portion = num(g('serving_quantity'))
        portion = r1(portion) if portion and 1 <= portion <= 1500 else 0
        scans, full = num(g('unique_scans_n')) or 0, num(g('completeness')) or 0
        n = g('countries_tags').count(',') + 1
        for k in ks:
            nm = name_for(name, k)
            if not nm:
                continue
            good[k] += 1
            if k == dop:
                kodem[k] += 1
            rank = ((scans + 0.5) * local(k, code, name, n) * (0.3 if k == dop else 1), full, code)
            row = [nm, *v, portion, ns if ns in ('a', 'b', 'c', 'd', 'e') else '', code, *etykieta(g)]
            h = heap[k]
            if len(h) < MAX * 2:
                heapq.heappush(h, (rank, row))
            elif rank > h[0][0]:
                heapq.heapreplace(h, (rank, row))

    # Najpopularniejsze na początek, bez powtórek (ta sama nazwa i prawie te same kalorie).
    def uniq(lst, seen, cap, k):
        r = []
        for rank, row in lst:
            nm = name_for(row[0], k)
            if not nm:
                continue
            row = [nm, *row[1:]]
            kk = (key(row[0]), round(row[1] / 15))
            if kk in seen or (row[7] and row[7] in seen):
                continue
            seen.add(kk)
            if row[7]:
                seen.add(row[7])
            r.append(row)
            if len(r) >= cap:
                break
        return r

    srt = {k: sorted(h, key=lambda x: x[0], reverse=True) for k, h in heap.items()}
    os.makedirs(out, exist_ok=True)
    today = datetime.date.today().isoformat()
    info, rep = {}, [f'# Baza produktów Europy ({today})', '', 'Dane: [Open Food Facts](https://world.openfoodfacts.org), licencja [ODbL](https://opendatacommons.org/licenses/odbl/1-0/).',
                     '', '| Kraj | W Open Food Facts | Po czyszczeniu | W tym po kodzie | Własne w pliku | Od sąsiadów i z sieci | Razem | Rozmiar |', '|---|---|---|---|---|---|---|---|']
    codes, s_all = set(), 0
    kosz = {}
    try:
        kosz = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'koszyk.json'), encoding='utf-8'))
    except OSError:
        pass
    # Lokalne sieci fast food z oficjalnych tabel: p = z wagą porcji (na 100 g), f = same porcje (czyta aplikacja od 2.2).
    panstwo, panstwo_log = {}, []
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import panstwowe
        panstwo, panstwo_log = panstwowe.wczytaj(os.path.join(out, 'zrodla'))
    except Exception as e:
        print('Tabele państwowe pominięte:', repr(e), flush=True)
    fast = {}
    try:
        fast = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fastfood.json'), encoding='utf-8'))
    except OSError:
        pass
    test = ['', '## Test: codzienne zakupy', '', 'Ile zwykłych rzeczy ma w pliku kraju co najmniej 3 produkty.', '', '| Kraj | Znalezione | Brakuje |', '|---|---|---|']
    sieci = {(i, nb): [x for x in srt[nb] if x[1][7] and r.search(x[1][0])][:SIEC_ILE] for i, (r, _) in enumerate(SIEC) for nb in SIEC_Z}
    z_tabeli = {}
    marki = {nb: [x for x in srt[nb] if x[1][7] and MARKI.search(x[1][0])] for nb in SIEC_Z}
    for k, (_, near) in K.items():
        seen = set()
        own = uniq(srt[k], seen, MAX, k)
        extra = []
        for nb in near:
            if len(own) + len(extra) >= MAX:
                break
            extra += uniq(srt[nb], seen, min(REGION, MAX - len(own) - len(extra)), k)
        siec = []
        for nb, ile in SIECI_Z.get(k, {}).items():
            if len(own) + len(extra) + len(siec) >= MAX:
                break
            siec += uniq([x for x in srt[nb] if x[1][7] and SIECI.search(x[1][0])], seen, min(ile, MAX - len(own) - len(extra) - len(siec)), k)
        for (i, nb), l in sieci.items():
            wolne = MAX - len(own) - len(extra) - len(siec)
            if nb != k and k in SIEC[i][1] and wolne > 0:
                siec += uniq(l, seen, wolne, k)
        # Dalej: marki obecne w całej Europie, po tyle samo z każdego kraju, aż zapełni się plik.
        for ile in (1500, 4000, 12000):
            for nb in SIEC_Z:
                wolne = MAX - len(own) - len(extra) - len(siec)
                if wolne <= 0:
                    break
                if nb != k and nb not in near:
                    siec += uniq(marki[nb][:ile], seen, wolne, k)
        extra += siec
        ff = fast.get(k, {})
        # Zwykłe jedzenie z państwowej tabeli, bez tego, co już jest pod tą samą nazwą.
        tabela = []
        for r in panstwo.get(k, []):
            kk = (key(r[0]), round(r[1] / 15))
            if kk not in seen:
                seen.add(kk)
                tabela.append(r)
        z_tabeli[k] = len(tabela)
        # Najpierw fast food i popularne sklepowe, potem tabela państwowa, na końcu sąsiedzi, sieci i marki.
        lst = [[*r, '', ''] for r in ff.get('p', [])] + own + tabela + extra
        body = json.dumps({'v': today, 'src': 'Open Food Facts, ODbL' + ('; ' + ZRODLA[k] if z_tabeli[k] else ''), 'own': len(own), **({'f': ff['f']} if ff.get('f') else {}), 'p': lst}, ensure_ascii=False, separators=(',', ':'))
        with open(f'{out}/{k}.json', 'w', encoding='utf-8') as f:
            f.write(body)
        gz = len(gzip.compress(body.encode()))
        info[k] = {'v': today, 'n': len(lst), 'own': len(own), 'kb': gz >> 10}
        codes |= {r[7] or r[0] for r in lst}
        s_all += len(lst)
        if k in kosz:
            names = [key(r[0]) for r in lst]
            bad = [q for q in kosz[k].split('|') if sum(all(w in n for w in key(q).split()) for n in names) < 3]
            q = kosz[k].count('|') + 1
            test.append(f'| {k.upper()} | {q - len(bad)} z {q} | {", ".join(bad) or "–"} |')
        rep.append(f'| {k.upper()} | {have[k]} | {good[k]} | {kodem[k]} | {len(own)} | {len(extra)} | **{len(lst)}** | {gz >> 10} KB |')
    rep += ['', f'**Różnych produktów łącznie: {len(codes)}** (wierszy w plikach: {s_all})', '', f'Uzupełnione przez AI ze zdjęć: {z_ai}.', '', f'Przejrzano {total} produktów. Odrzucone: ' + ', '.join(f'{a}: {b}' for a, b in why.most_common()) + '.', *test, '']
    rep += ['## Państwowe tabele żywności', '', 'Źródła: ' + ', '.join(panstwo_log) + '.', '', *(f'- {k.upper()}: {n} pozycji ({ZRODLA[k]})' for k, n in z_tabeli.items() if n), '']
    rep += ['## Fast food z oficjalnych tabel', '', *(f'- {k.upper()}: {sum(map(len, v.values()))} pozycji' for k, v in fast.items()), '']
    json.dump(info, open(f'{out}/index.json', 'w'))
    braki.sort(key=lambda x: (-x[0], x[1]))
    with open(f'{out}/BRAKI-PL.md', 'w', encoding='utf-8') as f:
        f.write(f'# Popularne w Polsce, ale bez wartości ({today})\n\nWystarczy zeskanować w Rozanfit i zrobić zdjęcie tabelki.\n\n| Produkt | Kod |\n|---|---|\n')
        f.writelines(f'| {n.replace("|", "/")} | {c} |\n' for _, n, c in braki[:BRAKI])
    open(f'{out}/RAPORT.md', 'w', encoding='utf-8').write('\n'.join(rep))
    print('\n'.join(rep))
    if sum(i['own'] for i in info.values()) < 1 or (len(sys.argv) < 2 and info['de']['own'] < 5000):
        sys.exit('Za mało produktów – coś poszło nie tak, nie zapisuję.')
    if len(sys.argv) < 2:
        os.remove(src)


if __name__ == '__main__':
    main()
