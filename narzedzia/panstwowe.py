"""Państwowe tabele żywności (otwarte licencje): zwykłe jedzenie i dania z nazwami w języku kraju.

Gotowe w panstwowe.json: Niemcy BLS 4.0 (Max Rubner-Institut, CC BY 4.0), Wielka Brytania CoFID (OGL v3.0), Finlandia Fineli (THL, CC BY 4.0).
Pobierane tutaj: Norwegia Matvaretabellen (Mattilsynet, CC BY 4.0), Szwecja Livsmedelsverket (CC BY 4.0),
Francja Ciqual 2025 (Anses, Licence Ouverte 2.0), Dania Frida (DTU, CC BY 4.0).
Wiersz: [nazwa, kcal, białko, tłuszcz, węgle, porcja g, '', '', [błonnik, cukry, sód mg]]
"""
import json, os, re, subprocess, sys, tempfile, time, urllib.request
import xml.etree.ElementTree as ET

TU = os.path.dirname(os.path.abspath(__file__))
UA = {'User-Agent': 'Rozanfit/2.0 (rozkwit.app@interia.pl)', 'Accept': '*/*'}
# Gdzie mówi się tym językiem.
KRAJE = {'de': ['de', 'at', 'ch', 'lu'], 'gb': ['gb', 'ie', 'mt'], 'fi': ['fi'], 'no': ['no'], 'se': ['se'], 'fr': ['fr', 'be', 'lu', 'ch'], 'dk': ['dk']}
MIN = {'no': 1000, 'se': 1500, 'fr': 2000, 'dk': 700}


def get(url, t=120):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
                return r.read()
        except OSError as e:
            if i == 3 or getattr(e, 'code', 500) in (400, 401, 403, 404):
                raise
            time.sleep(3 * 2 ** i)


def num(v):
    try:
        return float(str(v).strip().lstrip('<').strip().replace(',', '.'))
    except ValueError:
        return None


def r1(v):
    v = round(v, 1)
    return int(v) if v == int(v) else v


def wiersz(name, kcal, p, f, c, fib=None, cuk=None, na=None, porcja=0):
    name = re.sub(r'\s+', ' ', name or '').strip(' ,;')
    if len(name) > 90:
        name = name[:90].rsplit(' ', 1)[0].rstrip(' ,;(')
    if not name or None in (kcal, p, f, c) or min(kcal, p, f, c) < 0 or kcal > 905 or p + f + c > 103:
        return None
    if 4 * p + 9 * f + 4 * c > kcal * 1.3 + 25:
        return None
    m = [r1(x) if x is not None and 0 <= x <= 100 else -1 for x in (fib, cuk)] + [round(na) if na is not None and 0 <= na <= 40000 else -1]
    return [name, round(kcal), r1(p), r1(f), r1(c), porcja, '', '', *([m] if m != [-1, -1, -1] else [])]


def norwegia():
    out = []
    for f in json.loads(get('https://www.matvaretabellen.no/api/nb/foods.json'))['foods']:
        v = {c.get('nutrientId'): num(c.get('quantity')) for c in f.get('constituents', [])}
        out.append(wiersz(f.get('foodName'), num((f.get('calories') or {}).get('quantity')), v.get('Protein'), v.get('Fett'), v.get('Karbo'), v.get('Fiber'), v.get('Mono+Di'), v.get('Na')))
    return out


def szwecja():
    api = 'https://dataportal.livsmedelsverket.se/livsmedel/api/v1/livsmedel'
    foods, ile = [], None
    while ile is None or len(foods) < ile:
        j = json.loads(get(f'{api}?offset={len(foods)}&limit=500&sprak=1'))
        ile = j['_meta']['totalRecords']
        if not j.get('livsmedel'):
            break
        foods += j['livsmedel']
    out = []
    for f in foods:
        v = {}
        for x in json.loads(get(f"{api}/{f['nummer']}/naringsvarden?sprak=1", 60)):
            v[(x.get('euroFIRkod') or '').strip(), (x.get('enhet') or '').strip()] = num(x.get('varde'))
        kj = v.get(('ENERC', 'kJ'))
        kcal = v.get(('ENERC', 'kcal'))
        out.append(wiersz(f.get('namn'), kcal if kcal is not None else kj and kj / 4.184, v.get(('PROT', 'g')), v.get(('FAT', 'g')), v.get(('CHO', 'g')), v.get(('FIBT', 'g')), v.get(('SUGAR', 'g')), v.get(('NA', 'mg'))))
        time.sleep(0.05)
    return out


def ciqual(alim, compo):
    """Pliki Ciqual: alim = nazwy, compo = wartości."""
    def rek(path, tag):
        for _, el in ET.iterparse(path):
            if el.tag == tag:
                yield {c.tag: (c.text or '').strip() for c in el}
                el.clear()
    kody = {'328': 0, '25000': 1, '40000': 2, '31000': 3, '34100': 4, '32000': 5, '10110': 6, '25003': 7}
    w = {}
    for r in rek(compo, 'COMPO'):
        i = kody.get(r.get('const_code'))
        if i is not None:
            t = r.get('teneur', '')
            w.setdefault(r.get('alim_code'), [None] * 8)[i] = 0.0 if 'trace' in t.lower() else num(t)
    out = []
    for r in rek(alim, 'ALIM'):
        v = w.get(r.get('alim_code'))
        if v:
            out.append(wiersz(r.get('alim_nom_fr'), v[0], v[1] if v[1] is not None else v[7], *v[2:7]))
    return out


def francja():
    with tempfile.TemporaryDirectory() as d:
        for n in ('alim', 'compo'):
            with open(f'{d}/{n}.xml', 'wb') as f:
                f.write(get(f'https://zenodo.org/records/17550133/files/{n}_2025_11_03.xml?download=1', 600))
        return ciqual(f'{d}/alim.xml', f'{d}/compo.xml')


def dania():
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '--break-system-packages', 'openpyxl'], check=True)
    import openpyxl
    art = json.loads(get('https://api.figshare.com/v2/articles/32312844'))
    url = next(f['download_url'] for f in art['files'] if re.search(r'dataset.*\.xlsx$', f['name'], re.I))
    with tempfile.TemporaryDirectory() as d:
        with open(f'{d}/f.xlsx', 'wb') as f:
            f.write(get(url, 300))
        wb = openpyxl.load_workbook(f'{d}/f.xlsx', read_only=True, data_only=True)

        def ark(nazwa, *kol):
            it = wb[nazwa].iter_rows(values_only=True)
            h = [str(x or '').strip() for x in next(it)]
            ix = [h.index(k) for k in kol]
            for r in it:
                yield [r[i] if i < len(r) else None for i in ix]
        nazwy = {str(a): b for a, b in ark('Food', 'FoodID', 'FødevareNavn') if a is not None}
        ids = {'356': 0, '218': 1, '141': 2, '172': 3, '168': 4, '245': 5, '201': 6}
        w = {}
        for fid, pid, val in ark('Data_Normalised', 'FoodID', 'ParameterID', 'ResVal'):
            i = ids.get(str(pid).split('.')[0])
            if i is not None and val is not None:
                w.setdefault(str(fid), [None] * 7)[i] = num(val)
    return [wiersz(str(nazwy.get(k) or ''), *v) for k, v in w.items()]


def wczytaj(pamiec):
    """{kraj: wiersze}. Pobrane tabele zostają w folderze [pamiec] na prawie rok. Gdy pobranie się nie uda, kraj zostaje bez nich."""
    with open(f'{TU}/panstwowe.json', encoding='utf-8') as f:
        baza = json.load(f)
    log = [f'{k.upper()} {len(v)}' for k, v in baza.items()]
    os.makedirs(pamiec, exist_ok=True)
    for k, fn in (('no', norwegia), ('fr', francja), ('dk', dania), ('se', szwecja)):
        plik, stare = f'{pamiec}/{k}.json', None
        try:
            stare = json.load(open(plik, encoding='utf-8'))
        except (OSError, ValueError):
            pass
        if stare and time.time() - stare['t'] < 300 * 86400:
            baza[k] = stare['p']
        else:
            try:
                l = [x for x in fn() if x]
                if len(l) < MIN[k]:
                    raise ValueError(f'tylko {len(l)} pozycji')
                baza[k] = l
                json.dump({'t': int(time.time()), 'p': l}, open(plik, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
            except Exception as e:  # jedna niedostępna strona nie może zatrzymać całej bazy
                print('Tabela', k, 'niepobrana:', repr(e)[:300], flush=True)
                if stare:
                    baza[k] = stare['p']
        log.append(f'{k.upper()} {len(baza[k])}' if k in baza else f'{k.upper()} niepobrana')
    out = {}
    for src, kraje in KRAJE.items():
        for kraj in kraje:
            out.setdefault(kraj, []).extend(baza.get(src, []))
    return out, log
