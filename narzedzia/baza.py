#!/usr/bin/env python3
"""Baza produktów dla krajów Europy z Open Food Facts (licencja ODbL).

Wynik: baza/<kraj>.json = {"v": data, "src": ..., "p": [[nazwa, kcal, białko, tłuszcz, węgle, porcja_g, nutri, kod], ...]}
Bez dodatkowych bibliotek. Test: python3 baza.py plik.csv.gz folder
"""
import gzip, heapq, json, os, re, sys, time, unicodedata, urllib.request, datetime, collections

URL = 'https://static.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz'
MAX = 20000   # produktów na kraj
REGION = 4000  # tyle najwyżej z każdego sąsiada, gdy własnych jest mało

# kod: (tagi w Open Food Facts, sąsiedzi do uzupełnienia)
K = {
 'pl': (['poland'], []), 'de': (['germany'], []), 'gb': (['united-kingdom'], []), 'fr': (['france'], []),
 'nl': (['netherlands'], ['be']), 'hr': (['croatia'], ['ba', 'rs', 'si', 'me']), 'rs': (['serbia'], ['me', 'ba', 'hr', 'mk']),
 'es': (['spain'], []), 'it': (['italy'], []), 'pt': (['portugal'], ['es']), 'be': (['belgium'], ['fr', 'nl']),
 'lu': (['luxembourg'], ['fr', 'de', 'be']), 'ie': (['ireland'], ['gb']), 'ch': (['switzerland'], ['de', 'fr', 'it']),
 'at': (['austria'], ['de']), 'se': (['sweden'], []), 'no': (['norway'], ['se', 'dk']), 'dk': (['denmark'], ['se', 'de']),
 'fi': (['finland'], ['se']), 'is': (['iceland'], ['dk', 'gb']), 'ee': (['estonia'], ['lv', 'lt', 'fi']),
 'lv': (['latvia'], ['lt', 'ee']), 'lt': (['lithuania'], ['lv', 'pl']), 'cz': (['czech-republic', 'czechia'], ['sk']),
 'sk': (['slovakia'], ['cz', 'hu']), 'hu': (['hungary'], ['sk', 'at']), 'ro': (['romania'], ['md']), 'bg': (['bulgaria'], ['ro', 'gr']),
 'ua': (['ukraine'], ['pl']), 'md': (['moldova', 'republic-of-moldova'], ['ro', 'ua']), 'si': (['slovenia'], ['hr', 'at']),
 'ba': (['bosnia-and-herzegovina'], ['hr', 'rs', 'si']), 'me': (['montenegro'], ['rs', 'ba', 'hr']),
 'mk': (['north-macedonia', 'macedonia', 'republic-of-macedonia', 'the-former-yugoslav-republic-of-macedonia'], ['rs', 'bg', 'gr']),
 'al': (['albania'], ['it', 'gr', 'rs']), 'gr': (['greece'], ['cy']), 'cy': (['cyprus'], ['gr', 'gb']), 'mt': (['malta'], ['it', 'gb']),
}
TAG = {'en:' + t: k for k, (tags, _) in K.items() for t in tags}
BAD = {'unknown', 'inconnu', 'unbekannt', 'desconocido', 'nieznany', 'test', 'product', 'produkt', 'n/a', 'na', 'none', 'null', 'xxx'}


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
    return name[:70].rstrip() if len(name) <= 90 else None


def values(g):
    kcal, kj = num(g('energy-kcal_100g')), num(g('energy-kj_100g')) or num(g('energy_100g'))
    if kcal is None and kj is not None:
        kcal = kj / 4.184
    p, f, c = num(g('proteins_100g')), num(g('fat_100g')), num(g('carbohydrates_100g'))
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
    have, good, why, total = collections.Counter(), collections.Counter(), collections.Counter(), 0
    for g in rows(src):
        total += 1
        if total % 500000 == 0:
            print(total, flush=True)
        ks = {TAG[t] for t in g('countries_tags').split(',') if t in TAG}
        if not ks:
            continue
        for k in ks:
            have[k] += 1
        v, err = values(g)
        name = clean(g('product_name'), g('brands')) if v else None
        if not name:
            why[err or 'zła nazwa'] += 1
            continue
        code = g('code')
        if not re.fullmatch(r'\d{8,14}', code):
            code = ''
        ns = g('nutriscore_grade').lower()
        portion = num(g('serving_quantity'))
        portion = r1(portion) if portion and 1 <= portion <= 1500 else 0
        rank = (num(g('unique_scans_n')) or 0, num(g('completeness')) or 0, code)
        row = [name, *v, portion, ns if ns in ('a', 'b', 'c', 'd', 'e') else '', code]
        for k in ks:
            good[k] += 1
            h = heap[k]
            if len(h) < MAX * 2:
                heapq.heappush(h, (rank, row))
            elif rank > h[0][0]:
                heapq.heapreplace(h, (rank, row))

    # Najpopularniejsze na początek, bez powtórek (ta sama nazwa i prawie te same kalorie).
    def uniq(lst, seen, cap):
        r = []
        for rank, row in lst:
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
                     '', '| Kraj | W Open Food Facts | Po czyszczeniu | Własne w pliku | Od sąsiadów | Razem | Rozmiar |', '|---|---|---|---|---|---|---|']
    codes, s_all = set(), 0
    for k, (_, near) in K.items():
        seen = set()
        own = uniq(srt[k], seen, MAX)
        extra = []
        for nb in near:
            if len(own) + len(extra) >= MAX:
                break
            extra += uniq(srt[nb], seen, min(REGION, MAX - len(own) - len(extra)))
        lst = own + extra
        body = json.dumps({'v': today, 'src': 'Open Food Facts, ODbL', 'own': len(own), 'p': lst}, ensure_ascii=False, separators=(',', ':'))
        with open(f'{out}/{k}.json', 'w', encoding='utf-8') as f:
            f.write(body)
        gz = len(gzip.compress(body.encode()))
        info[k] = {'v': today, 'n': len(lst), 'own': len(own), 'kb': gz >> 10}
        codes |= {r[7] or r[0] for r in lst}
        s_all += len(lst)
        rep.append(f'| {k.upper()} | {have[k]} | {good[k]} | {len(own)} | {len(extra)} | **{len(lst)}** | {gz >> 10} KB |')
    rep += ['', f'**Różnych produktów łącznie: {len(codes)}** (wierszy w plikach: {s_all})', '', f'Przejrzano {total} produktów. Odrzucone: ' + ', '.join(f'{a}: {b}' for a, b in why.most_common()) + '.', '']
    json.dump(info, open(f'{out}/index.json', 'w'))
    open(f'{out}/RAPORT.md', 'w', encoding='utf-8').write('\n'.join(rep))
    print('\n'.join(rep))
    if sum(i['own'] for i in info.values()) < 1 or (len(sys.argv) < 2 and info['de']['own'] < 5000):
        sys.exit('Za mało produktów – coś poszło nie tak, nie zapisuję.')
    if len(sys.argv) < 2:
        os.remove(src)


if __name__ == '__main__':
    main()
