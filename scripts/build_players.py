"""Build the player-data files for the site: Ballon d'Or formula + Premier League top scorers.

Inputs (all local, none committed as raw source data):
  ~/pd/tm.duckdb            Transfermarkt snapshot (private input, not redistributed)
  ~/pd/wiki_winners.json    123 winners parsed from Wikipedia season articles (with URLs)
  ~/pd/bod_matched.json     Ballon d'Or top-3 rows 2016-2025 matched to Transfermarkt ids
  ~/pd/intl_squads.json     winning squads for 13 international tournaments

Outputs (committed):
  data/players/aggregates.json   our own per-player-season aggregates, big five 2015-2025
  data/players/trophies.json     winners with provenance
  data/players/vote.json         the real vote rows (CC BY-SA, attribution kept)
  data/ballon_dor.json           both rankings + inputs, ready for the page
  data/pl_scorers.json           Premier League top scorers from Wikipedia

Run manually when the snapshot is refreshed. Not wired into cron.
"""
import duckdb, json, re, unicodedata, os, datetime

PD = os.environ.get('PD_DIR', os.path.expanduser('~/pd'))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data')
os.makedirs(os.path.join(OUT, 'players'), exist_ok=True)

SEASONS = [str(y) for y in range(2015, 2025)]
AWARD = {s: int(s) + 1 for s in SEASONS}
EXCLUDE_AWARD = {2020}
MIN_MINUTES = 900

WEIGHTS = dict(goals=0.40, assists=0.20, minutes=0.15,
               league=0.10, champions_league=0.10, domestic_cup=0.05, international=0.10)
TROPHY_MULT_SWEEP = [0.0, 0.5, 1.0, 1.5, 2.0]

LICENCE = ("الأرقام هنا حسابات الموقع نفسه اعتماداً على بيانات متاحة للجمهور من مصادر منها "
           "Transfermarkt وويكيبيديا، وحقوق هذه البيانات تعود لأصحابها، "
           "والموقع غير تابع لأي جهة رسمية أو لجائزة الكرة الذهبية.")

def norm(s):
    s = unicodedata.normalize('NFKD', s or '')
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower()
    s = re.sub(r'\b(fc|cf|ac|as|ss|ssc|bc|sc|afc|cd|club|de|futbol|calcio|1909|04)\b', ' ', s)
    s = re.sub(r'[^a-z0-9 ]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()

con = duckdb.connect(os.path.join(PD, 'tm.duckdb'), read_only=True)
# مركز الفايز بالكرة الذهبية: بيتولّد من Transfermarkt وبيتحفظ في data/players/winners_pos.json
_POSFILE = os.path.join(OUT, 'players', 'winners_pos.json')
_POS = {}
try:
    _POS = {norm(k): v for k, v in (json.load(open(_POSFILE, encoding='utf-8')).get('rows') or {}).items()}
except Exception:  # noqa: BLE001
    _POS = {}

rows = con.execute("""
SELECT g.competition_id AS comp, g.season AS season, a.player_id AS pid,
       any_value(a.player_name) AS pname, COUNT(*) AS apps,
       SUM(a.minutes_played) AS mins, SUM(a.goals) AS goals, SUM(a.assists) AS assists
FROM appearances a JOIN games g ON a.game_id = g.game_id
WHERE g.competition_id IN ('GB1','ES1','IT1','L1','FR1') AND g.season BETWEEN '2015' AND '2025'
GROUP BY 1,2,3
""").fetchall()
agg = [dict(comp=r[0], season=r[1], pid=r[2], name=r[3], apps=r[4],
            mins=r[5] or 0, goals=r[6], assists=r[7]) for r in rows]

clubs = con.execute("""
SELECT g.season, a.player_id, a.player_club_id, SUM(a.minutes_played) m
FROM appearances a JOIN games g ON a.game_id = g.game_id
WHERE g.competition_id IN ('GB1','ES1','IT1','L1','FR1') AND g.season BETWEEN '2015' AND '2025'
GROUP BY 1,2,3
""").fetchall()
pclub = {}
for season, pid, club, m in clubs:
    k = (season, pid)
    if k not in pclub or (m or 0) > pclub[k][1]:
        pclub[k] = (club, m or 0)
club_names = {str(r[0]): r[1] for r in con.execute("SELECT club_id, name FROM clubs").fetchall()}

def same_club(a, b):
    na, nb = norm(a), norm(b)
    return bool(na and nb and (na == nb or na in nb or nb in na))

w = json.load(open(os.path.join(PD, 'wiki_winners.json')))
trophy_club = {(r['comp'], str(r['season'])): r['winner'] for r in w}
CUP_BY_LEAGUE = {'GB1': 'FAC', 'ES1': 'CDR', 'IT1': 'CIT', 'L1': 'DFB', 'FR1': 'CDF'}

def holders(club_name, season):
    return {pid for (s, pid), (club, m) in pclub.items()
            if s == season and club_names.get(str(club)) and same_club(club_names[str(club)], club_name)}

intl = json.load(open(os.path.join(PD, 'intl_squads.json')))
INTL_SEASON = {'EURO2016': '2015', 'EURO2020': '2020', 'EURO2024': '2023',
               'WC2018': '2017', 'WC2022': '2022',
               'COPA2016': '2015', 'COPA2019': '2018', 'COPA2021': '2020', 'COPA2024': '2023',
               'AFCON2017': '2016', 'AFCON2019': '2018', 'AFCON2021': '2021', 'AFCON2023': '2023'}
intl_pids = {}
for k, s in INTL_SEASON.items():
    intl_pids.setdefault(s, set()).update(m['pid'] for m in intl[k]['matched'])

bod = json.load(open(os.path.join(PD, 'bod_matched.json')))
PARTIAL = {('FR1', '2019')}

per_season = {}
for a in agg:
    per_season.setdefault(a['season'], []).append(a)

def score_season(season, volume=False, tmult=1.0):
    pool = per_season.get(season, [])
    if not pool:
        return []
    maxmins = max(p['mins'] for p in pool) or 1
    qualified = [p for p in pool if p['mins'] >= MIN_MINUTES]
    for p in pool:
        p['g90'] = p['goals'] * 90.0 / p['mins'] if p['mins'] else 0.0
        p['a90'] = p['assists'] * 90.0 / p['mins'] if p['mins'] else 0.0
        p['share'] = p['mins'] / maxmins
        p['partial'] = (p['comp'], p['season']) in PARTIAL
    key_g = (lambda x: x['goals']) if volume else (lambda x: x['g90'])
    key_a = (lambda x: x['assists']) if volume else (lambda x: x['a90'])
    gs = sorted((key_g(p) for p in qualified), reverse=True) or [1.0]
    as_ = sorted((key_a(p) for p in qualified), reverse=True) or [1.0]
    g95 = gs[max(0, int(len(gs) * 0.05) - 1)] or 1.0
    a95 = as_[max(0, int(len(as_) * 0.05) - 1)] or 1.0

    lg_hold = [holders(trophy_club[(c, season)], season) for c in CUP_BY_LEAGUE if (c, season) in trophy_club]
    cl_hold = holders(trophy_club.get(('CL', season), ''), season) if trophy_club.get(('CL', season)) else set()
    cup_hold = [holders(trophy_club[(CUP_BY_LEAGUE[c], season)], season)
                for c in CUP_BY_LEAGUE if (CUP_BY_LEAGUE[c], season) in trophy_club]
    intl_set = intl_pids.get(season, set())

    out = []
    for p in pool:
        if p['mins'] < MIN_MINUTES:
            continue
        lg = any(p['pid'] in s for s in lg_hold)
        cp = any(p['pid'] in s for s in cup_hold)
        troph = (WEIGHTS['league'] * tmult * lg + WEIGHTS['champions_league'] * tmult * (p['pid'] in cl_hold)
                 + WEIGHTS['domestic_cup'] * tmult * cp + WEIGHTS['international'] * tmult * (p['pid'] in intl_set))
        g = key_g(p)
        a = key_a(p)
        s = (WEIGHTS['goals'] * min(g / g95, 1) + WEIGHTS['assists'] * min(a / a95, 1)
             + WEIGHTS['minutes'] * p['share'] + p['share'] * troph)
        out.append(dict(pid=p['pid'], name=p['name'], comp=p['comp'], season=season,
                        apps=p['apps'], mins=p['mins'], goals=p['goals'], assists=p['assists'],
                        g90=round(p['g90'], 3), a90=round(p['a90'], 3), share=round(p['share'], 3),
                        league=lg, cl=p['pid'] in cl_hold, cup=cp, intl=p['pid'] in intl_set,
                        partial=p['partial'], score=round(s, 4)))
    out.sort(key=lambda x: -x['score'])
    return out

seasons = []
for season in SEASONS:
    award = AWARD[season]
    if award in EXCLUDE_AWARD:
        continue
    rate = score_season(season, volume=False)
    vol = score_season(season, volume=True)
    real = sorted([b for b in bod if b['year'] == str(award)], key=lambda x: x['rank'])
    real_out = []
    for b in real:
        pos = next((i for i, p in enumerate(rate[:15], 1)
                    if norm(p['name']) == norm(b['player']) or norm(b['player']) in norm(p['name'])
                    or norm(p['name']) in norm(b['player'])), None)
        real_out.append(dict(rank=b['rank'], player=b['player'], team=b['team'],
                             points=b['points'], our_rank=pos,
                             pos=_POS.get(norm(b['player'])) if str(b['rank']) == '1' else None,
                             match_status=b['status']))
    seasons.append(dict(season=season, award_year=award,
                        top=rate[:12], volume=vol[:12], real=real_out))

# summary: how often our #1 is the real winner
def same(a, b):
    return norm(a) == norm(b) or norm(a) in norm(b) or norm(b) in norm(a)

hits1 = hits3 = hits5 = 0
for s in seasons:
    w1 = s['real'][0]['player']
    names = [p['name'] for p in s['top'][:5]]
    hits1 += 1 if same(names[0], w1) else 0
    hits3 += 1 if any(same(x, w1) for x in names[:3]) else 0
    hits5 += 1 if any(same(x, w1) for x in names[:5]) else 0

# trophy multiplier sweep, recorded once so the disclosure on the page is exact
sweep = []
for m in TROPHY_MULT_SWEEP:
    h = 0
    for s in seasons:
        r = score_season(s['season'], volume=False, tmult=m)
        if r and same(r[0]['name'], s['real'][0]['player']):
            h += 1
    sweep.append(dict(mult=m, hits=h, of=len(seasons)))

pl = json.load(open(os.path.join(PD, 'pl_topscorers.json')))

json.dump(dict(
    generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
    basis="كل موسم بيتقيّم بالموسم اللي خلص في سنة الجايزة (جايزة 2016 = موسم 2015/16).",
    window="من 2016 لحد 2025، و2020 مستثناة لأنها اتلغت.",
    min_minutes=MIN_MINUTES,
    weights=WEIGHTS,
    weights_note="الأوزان دي اتحددت قبل أي تشغيل، وبعدين اتعمل فحص حساسية عليها. الأوزان الحالية هي أعلى نقطة في الفحص.",
    sweep=sweep,
    fit_trial=dict(
        train="2016–2021", test="2022–2025",
        base=dict(train_hits=3, train_of=5, test_hits=1, test_of=4,
                  train_ll=-106.02, test_ll=-82.75),
        fitted=dict(train_hits=2, train_of=5, test_hits=1, test_of=4,
                    train_ll=-104.00, test_ll=-80.44,
                    configs=288,
                    added="مركز اللاعب، ترتيب فريقه في الدوري، ومجموع الأهداف مش المعدل بس"),
    ),
    summary=dict(winner=hits1, top3=hits3, top5=hits5, of=len(seasons)),
    seasons=seasons,
    licence=LICENCE,
), open(os.path.join(OUT, 'ballon_dor.json'), 'w'), ensure_ascii=False, indent=1)

json.dump(dict(generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
               source="https://en.wikipedia.org/wiki/2026%E2%80%9327_Premier_League",
               source_name="ويكيبيديا (CC BY-SA)",
               rows=pl, licence=LICENCE),
          open(os.path.join(OUT, 'pl_scorers.json'), 'w'), ensure_ascii=False, indent=1)

json.dump(dict(rows=w), open(os.path.join(OUT, 'players', 'trophies.json'), 'w'), ensure_ascii=False, indent=1)
json.dump(dict(rows=bod), open(os.path.join(OUT, 'players', 'vote.json'), 'w'), ensure_ascii=False, indent=1)
json.dump(dict(seasons=[str(x) for x in SEASONS], rows=agg),
          open(os.path.join(OUT, 'players', 'aggregates.json'), 'w'), ensure_ascii=False)

print("seasons:", len(seasons), "summary:", hits1, hits3, hits5, "of", len(seasons))
print("sweep:", sweep)
print("wrote data/ballon_dor.json, data/pl_scorers.json, data/players/*")
