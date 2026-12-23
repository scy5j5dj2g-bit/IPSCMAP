import json, os, re, datetime
from urllib.parse import unquote, urljoin
import requests
from bs4 import BeautifulSoup

# FFTir d'abord (liste française complète), puis le calendrier international
URLS = ['https://ipsc.fftir.org/index.pl?lang=en', 'https://ipscmatch.de/index.pl?lang=en']
NTFY = os.environ.get('NTFY_TOPIC')
UA = {'User-Agent': 'ipsc-map/2.0 (usage perso)'}
MOIS = dict(zip('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(), range(1, 13)))

def parse_dates(t):
    m = re.match(r'(\d{2})\.(?:(\d{2})\.)?(?:\s*[–-]\s*(\d{2})\.(\d{2})\.)?(\d{4})', t)
    if not m:
        return None, None
    d1, m1, d2, m2, y = m.groups()
    return f'{y}-{m1 or m2}-{d1}', f'{y}-{m2 or m1}-{d2 or d1}'

def parse_heure(t):
    m = re.search(r'(\d{1,2}):(\d{2})\s*([AP]M)?', t)
    if not m:
        return ''
    h = int(m[1])
    if m[3]:
        h = h % 12 + (12 if m[3] == 'PM' else 0)
    return f'{h:02d}:{m[2]}'

def parse_insc(t):
    m = re.match(r'(\d{1,2}) (\w{3}) (\d{4})', t)
    if m and m[2] in MOIS:
        return f'{m[3]}-{MOIS[m[2]]:02d}-{int(m[1]):02d}'
    return None

lignes = []
for url in URLS:
    r = requests.get(url, headers=UA, timeout=60)
    r.raise_for_status()
    lignes += [(url, tr) for tr in BeautifulSoup(r.text, 'html.parser').find_all('tr')]

matches, vus = [], set()
for url, tr in lignes:
    td = tr.find_all('td', recursive=False)
    if len(td) < 7:
        continue
    txt = [c.get_text(' ', strip=True) for c in td]
    img = td[2].find('img')
    flag = re.search(r'flag-([A-Z]{3})', img.get('src', '')) if img else None
    debut, fin = parse_dates(txt[5])
    if not flag or not debut:
        continue
    coord = None
    for a in tr.find_all('a', href=True):
        c = re.search(r'maps/place/\s*(-?\d+(?:\.\d+)?)\s*,[\s+]*(-?\d+(?:\.\d+)?)', unquote(a['href']))
        if c:
            coord = [float(c[1]), float(c[2])]
    lien = ''
    for a in td[3].find_all('a', href=True):
        h = urljoin(url, a['href'])
        if h.startswith('http') and (a.get_text(strip=True) or not lien):
            lien = h
    util = txt[7] if len(txt) > 7 else ''
    m = {'lien': lien, 'discipline': txt[0], 'niveau': txt[1], 'pays': flag[1], 'nom': txt[3],
         'lieu': txt[4], 'debut': debut, 'fin': fin, 'statut': txt[6],
         'inscription': parse_insc(util), 'heure': parse_heure(util),
         'remplissage': util if util.endswith('%') else '', 'coord': coord}
    k = (m['pays'], m['nom'], debut, m['discipline'])
    if k not in vus:
        vus.add(k)
        matches.append(m)

if not matches:
    raise SystemExit('Aucun match lu : la page a change, matches.json est conserve.')
matches.sort(key=lambda m: m['debut'])

try:
    old = json.load(open('matches.json', encoding='utf-8'))
except FileNotFoundError:
    old = []
# Badges NEW : on note la date de chaque changement et on la garde 7 jours
jour = datetime.date.today()

def etat(m, champ):
    if champ == 'insc':
        if m.get('inscription'):
            return m['inscription'] + m.get('heure', '')
        return 'ouvert' if m.get('remplissage') else ''
    return m.get(champ)

exact, proche = {}, {}
for o in old:
    if 'pays' in o:
        k = (o['pays'], o['nom'], o['discipline'])
        exact[k + (o['debut'],)] = o
        proche.setdefault(k, []).append(o)

for m in matches:
    if not exact:
        break
    k = (m['pays'], m['nom'], m['discipline'])
    o = exact.get(k + (m['debut'],)) or (proche[k][0] if len(proche.get(k, [])) == 1 else None)
    if o is None:
        m['maj'] = {'nouveau': jour.isoformat()}
        continue
    maj = {c: d for c, d in o.get('maj', {}).items()
           if (jour - datetime.date.fromisoformat(d)).days < 7}
    for champ in ('debut', 'fin', 'lieu', 'niveau', 'statut', 'insc', 'lien'):
        # un champ ajouté par une nouvelle version du script n'est pas une nouveauté
        if champ in ('insc', 'lien'):
            connu = 'heure' in o if champ == 'insc' else 'lien' in o
        else:
            connu = champ in o
        if connu and etat(o, champ) != etat(m, champ):
            maj['debut' if champ == 'fin' else champ] = jour.isoformat()
    if maj:
        m['maj'] = maj

json.dump(matches, open('matches.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(matches), 'matchs,', len({m['pays'] for m in matches}), 'pays')

# Alertes : matchs français à venir uniquement
today = datetime.date.today().isoformat()
key = lambda m: (m['nom'], m['debut'], m['fin'], m['lieu'], m['statut'], m['discipline'], m.get('inscription'))
if NTFY and old and 'pays' in old[0]:
    avant = {key(m) for m in old if m['pays'] == 'FRA'}
    new = [m for m in matches if m['pays'] == 'FRA' and m['fin'] >= today and key(m) not in avant]
    if new:
        txt = '\n'.join(f"{m['nom']} ({m['lieu']}, {m['debut']}, {m['statut']})" for m in new[:10])
        requests.post('https://ntfy.sh/' + NTFY, data=txt.encode('utf-8'),
                      headers={'Title': 'Calendrier IPSC France mis a jour'}, timeout=30)
