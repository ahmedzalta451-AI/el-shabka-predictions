import re, unicodedata, difflib
from pathlib import Path
from datetime import datetime
MONTHS = {m:i+1 for i,m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
CC = {"ENG":["E0","E1"],"ESP":["SP1"],"GER":["D1"],"ITA":["I1"],"FRA":["F1"],"NED":["N1"],"POR":["P1"],"TUR":["T1"],"GRE":["G1"],
      "NOR":["NOR"],"AUT":["AUT"],"DEN":["DNK"],"SUI":["SWZ"],"POL":["POL"],"ROU":["ROU"],"SWE":["SWE"],"IRL":["IRL"],"FIN":["FIN"],"RUS":["RUS"]}
def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii","ignore").decode().lower()
    s = re.sub(r"\b(fc|afc|cf|sc|ac|as|fk|sk|bsc|ssc|us|rc|ud|cd|sv|tsg|vfl|vfb|1\.|club|de|calcio|1909|1899|04|05|96|98|29|ogc|osc|kv|nk|gnk|ssd|sad|real|rb|bv|sporting|clube|balompie|hotspur|united|city|town|rovers|albion|wanderers)\b"," ",s)
    return re.sub(r"[^a-z]+"," ",s).strip()
MANUAL = {"Manchester City":"Man City","Manchester United":"Man United","Sporting CP":"Sp Lisbon","CSKA Moskva":"CSKA Moscow","Spartak Moskva":"Spartak Moscow","FC København":"FC Copenhagen","Stade Rennais":"Rennes","Bor. Mönchengladbach":"M'gladbach","AEK Athen":"AEK","Brøndby IF":"Brondby","HJK Helsinki":"HJK","Paris Saint-Germain":"Paris SG","FC Barcelona":"Barcelona","Club Atlético de Madrid":"Ath Madrid","Atlético de Madrid":"Ath Madrid",
 "Real Madrid CF":"Real Madrid","Manchester City FC":"Man City","Manchester United FC":"Man United","Tottenham Hotspur FC":"Tottenham",
 "Newcastle United FC":"Newcastle","FC Bayern München":"Bayern Munich","Borussia Dortmund":"Dortmund","Bayer 04 Leverkusen":"Leverkusen",
 "FC Internazionale Milano":"Inter","AS Roma":"Roma","SSC Napoli":"Napoli","Juventus FC":"Juventus","AC Milan":"Milan","Atalanta BC":"Atalanta",
 "Sport Lisboa e Benfica":"Benfica","FC Porto":"Porto","Sporting Clube de Portugal":"Sp Lisbon","Feyenoord Rotterdam":"Feyenoord",
 "RB Leipzig":"RB Leipzig","Borussia Mönchengladbach":"M'gladbach","Eintracht Frankfurt":"Ein Frankfurt","Olympique de Marseille":"Marseille",
 "Olympique Lyonnais":"Lyon","AS Monaco FC":"Monaco","Stade Brestois 29":"Brest","Stade Rennais FC":"Rennes","Real Sociedad de Fútbol":"Sociedad",
 "Sevilla FC":"Sevilla","Villarreal CF":"Villarreal","Athletic Club":"Ath Bilbao","Real Betis Balompié":"Betis","Leicester City FC":"Leicester",
 "Wolverhampton Wanderers FC":"Wolves","Nottingham Forest FC":"Nott'm Forest","West Ham United FC":"West Ham","Brighton & Hove Albion FC":"Brighton",
 "Sporting Braga":"Sp Braga","SC Braga":"Sp Braga","Galatasaray SK":"Galatasaray","Fenerbahçe SK":"Fenerbahce","Beşiktaş JK":"Besiktas",
 "Olympiacos FC":"Olympiakos","PAOK FC":"PAOK","AEK Athens FC":"AEK","Panathinaikos FC":"Panathinaikos","AFC Ajax":"Ajax","PSV":"PSV Eindhoven",
 "SS Lazio":"Lazio","ACF Fiorentina":"Fiorentina","FC Bayern Munich":"Bayern Munich","TSG 1899 Hoffenheim":"Hoffenheim","VfL Wolfsburg":"Wolfsburg",
 "FC Salzburg":"Salzburg","FC Red Bull Salzburg":"Salzburg"}
LINE = re.compile(r"^\s+(?:\d{1,2}:\d{2}\s+)?(.+?)\s+v\s+(.+?)\s+(\d+)-(\d+)\s*(.*)$")
DATE = re.compile(r"^\s+(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+(\w{3})\s+(\d{1,2})(?:\s+(\d{4}))?\s*$")
TEAM = re.compile(r"^(.*?)\s*\(([A-Z]{3})\)\s*$")
def parse(path, season_start_year):
    out, yr, cur = [], None, None
    for ln in Path(path).read_text(encoding="utf-8").splitlines():
        m = DATE.match(ln)
        if m:
            mon = MONTHS[m.group(1)]
            yr = season_start_year if mon >= 7 else season_start_year + 1
            cur = (yr, mon)
            d = datetime(yr, mon, int(m.group(2))); continue
        m = LINE.match(ln)
        if m and cur:
            extra = m.group(5)
            if "a.e.t" in extra or "pen" in extra: continue
            a, b = TEAM.match(m.group(1)), TEAM.match(m.group(2))
            if not a or not b: continue
            out.append((d, a.group(1), a.group(2), b.group(1), b.group(2), int(m.group(3)), int(m.group(4))))
    return out
def mapper(known):
    """known: {league: set(team names)}. returns f(name, cc)->(league, team) or None"""
    idx = {}
    for lg, ts in known.items():
        for t in ts: idx.setdefault(lg, {})[norm(t)] = t
    def f(name, cc):
        lgs = [l for l in CC.get(cc, []) if l in known]
        if not lgs: return None
        cand = MANUAL.get(name)
        for l in lgs:
            if cand and cand in known[l]: return (l, cand)
        n = norm(name)
        for l in lgs:
            if n in idx[l]: return (l, idx[l][n])
        best = None
        for l in lgs:
            for k, t in idx[l].items():
                if k and (k in n or n in k) and len(k) >= 4: best = (l, t)
        if best: return best
        for l in lgs:
            r = difflib.get_close_matches(n, list(idx[l]), n=1, cutoff=0.8)
            if r: return (l, idx[l][r[0]])
        return None
    return f
