import json, hashlib, time, os, re
import requests
from bs4 import BeautifulSoup

URL = 'https://ipsc.fftir.org/index.pl?lang=fr&sort=level'
NTFY = os.environ.get('NTFY_TOPIC', 'ipsc-france-valery')
UA = {'User-Agent': 'ipsc-map/1.0 (usage perso)'}

def load(path, default):
    try:
        return json.load(open(path, encoding='utf-8'))
    except FileNotFoundError:
        return default

geocache = load('geocache.json', {})

def geocode(place):
    if place in geocache:
        return geocache[place]
    r = requests.get('https://nominatim.openstreetmap.org/search',
        params={'q': place + ', France', 'format': 'json', 'limit': 1}, headers=UA, timeout=30)
    data = r.json()
    geocache[place] = [float(data[0]['lat']), float(data[0]['lon'])] if data else None
    time.sleep(1.1)
    return geocache[place]

def parse_dates(text):
    # formats : 03.–05.07.2026 ou 12.12.2026
    m = re.match(r'(\d{2})\.(?:–(\d{2})\.)?(\d{2})\.(\d{4})', text.replace('–', '–').strip())
    if not m:
        return None, None
    d1, d2, mo, y = m.groups()
    start = f'{y}-{mo}-{d1}'
    end = f'{y}-{mo}-{d2 or d1}'
    return start, end

html = requests.get(URL, headers=UA, timeout=30).text
soup = BeautifulSoup(html, 'html.parser')
matches = []
for tr in soup.select('table tr'):
    td = [c.get_text(' ', strip=True) for c in tr.find_all('td')]
    if len(td) < 7:
        continue
    discipline, level, region, name, place, dates, status = td[:7]
    start, end = parse_dates(dates)
    if not start:
        continue
    matches.append({'discipline': discipline, 'niveau': level, 'nom': name,
        'lieu': place, 'debut': start, 'fin': end, 'statut': status,
        'coord': geocode(place)})

matches.sort(key=lambda m: m['debut'])

old = load('matches.json', [])
key = lambda m: (m['nom'], m['debut'], m['fin'], m['lieu'], m['statut'], m['discipline'])
old_map = {key(m) for m in old}
new_map = {key(m) for m in matches}
added = [m for m in matches if key(m) not in old_map]
removed = [m for m in old if key(m) not in new_map]

json.dump(matches, open('matches.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
json.dump(geocache, open('geocache.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

if old and (added or removed):
    lines = ['Nouveau/modifié : ' + m['nom'] + ' (' + m['lieu'] + ', ' + m['debut'] + ', ' + m['statut'] + ')' for m in added[:8]]
    lines += ['Retiré/modifié : ' + m['nom'] for m in removed[:4]]
    requests.post('https://ntfy.sh/' + NTFY, data='\n'.join(lines).encode('utf-8'),
        headers={'Title': 'Calendrier IPSC mis à jour'})
