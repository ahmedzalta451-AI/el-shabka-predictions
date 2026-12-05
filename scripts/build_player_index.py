#!/usr/bin/env python3
"""build_player_index.py — فهرس اللاعبين لصفحات اللاعبين وكروت المشاركة.

بيقرأ قاعدة Transfermarkt المحلية (~/pd/tm.duckdb) ويطلع:
  data/players/index.json   صف لكل لاعب في كل موسم في الدوريات الخمسة الكبرى، 2015/16 → 2025/26
  data/players/cards.json   أفضل اللاعبين في آخر موسم عندنا، جاهزين لكروت المشاركة

التقييم = أوزان المعادلة المنشورة على الأهداف/90 والصناعة/90 والدقايق بس (0.40 + 0.20 + 0.15)،
متطبّع لـ100. مفيش بطولات في التقييم ده، وبيتقول على الصفحة والكارت إنه على التلاتة دول.
اللي لعب أقل من 900 دقيقة مش داخل الفهرس أصلاً.
"""
import json, os, statistics
import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
DB = os.path.expanduser("~/pd/tm.duckdb")
COMPS = ["GB1", "ES1", "IT1", "L1", "FR1"]
MIN_MIN = 900
W = dict(goals=0.40, assists=0.20, minutes=0.15)
TOPMAX = W["goals"] + W["assists"] + W["minutes"]

SQL = """
select a.player_id pid, p.name, a.competition_id comp, g.season, c.name club,
       sum(a.minutes_played) mins, sum(a.goals) goals, sum(a.assists) assists, count(*) apps
from appearances a
join games g on g.game_id = a.game_id
left join clubs c on c.club_id = cast(a.player_club_id as varchar)
left join players p on p.player_id = a.player_id
where a.competition_id in ('GB1','ES1','IT1','L1','FR1')
  and g.season between '2015' and '2025'
group by 1,2,3,4,5
"""


def main():
    con = duckdb.connect(DB, read_only=True)
    rows = con.execute(SQL).fetchall()
    con.close()

    by_season = {}
    for pid, name, comp, season, club, mins, goals, assists, apps in rows:
        if not mins or mins < MIN_MIN or not name:
            continue
        by_season.setdefault((comp, season), []).append(
            dict(pid=pid, name=name, comp=comp, season=season, club=club or "",
                 mins=int(mins), goals=int(goals or 0), assists=int(assists or 0),
                 apps=int(apps or 0), g90=(goals or 0) * 90.0 / mins, a90=(assists or 0) * 90.0 / mins))

    out = []
    for (comp, season), ps in by_season.items():
        g95 = statistics.quantiles([p["g90"] for p in ps], n=20)[18] or 1.0
        a95 = statistics.quantiles([p["a90"] for p in ps], n=20)[18] or 1.0
        maxmins = max(p["mins"] for p in ps) or 1
        for p in ps:
            p["share"] = p["mins"] / maxmins
            s0 = (W["goals"] * min(p["g90"] / g95, 1) + W["assists"] * min(p["a90"] / a95, 1)
                  + W["minutes"] * p["share"])
            p["rating"] = round(100.0 * s0 / TOPMAX, 1)
        ps.sort(key=lambda p: -p["rating"])
        for i, p in enumerate(ps, 1):
            p["rank"] = i
        out.extend(ps)

    out.sort(key=lambda p: (p["comp"], p["season"], p["rank"]))
    seasons = sorted({p["season"] for p in out})
    cols = ["pid", "name", "comp", "season", "club", "mins", "goals", "assists", "rating", "rank", "apps"]
    idx = {"cols": cols, "seasons": seasons, "min_minutes": MIN_MIN,
           "note": "تقييم الشبكة = أوزان المعادلة على الأهداف/90 والصناعة/90 والدقايق بس، متطبّع لـ100.",
           "rows": [[p["pid"], p["name"], p["comp"], p["season"], p["club"], p["mins"],
                     p["goals"], p["assists"], p["rating"], p["rank"], p["apps"]] for p in out]}
    os.makedirs(os.path.join(DATA, "players"), exist_ok=True)
    with open(os.path.join(DATA, "players", "index.json"), "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, separators=(",", ":"))
    print("index rows:", len(out), "seasons:", seasons[0], "→", seasons[-1])

    latest = seasons[-1]
    cards = []
    for comp in COMPS:
        ps = [p for p in out if p["season"] == latest and p["comp"] == comp][:12]
        for p in ps:
            cards.append({k: p[k] for k in ("pid", "name", "comp", "season", "club", "mins",
                                            "goals", "assists", "rating", "rank", "apps")})
    for c in cards:
        c["name_ar"] = ""
    with open(os.path.join(DATA, "players", "cards.json"), "w", encoding="utf-8") as f:
        json.dump({"season": latest, "note": idx["note"], "rows": cards}, f, ensure_ascii=False, indent=1)
    print("cards:", len(cards), "season", latest)
    print("top:", [(c["name"], c["rating"]) for c in cards[:5]])


if __name__ == "__main__":
    main()
