# -*- coding: utf-8 -*-
"""
predictor.py — قلب الموديل: بياخد فريقين ويرجع احتمالات فوز/تعادل/خسارة
=====================================================================
بيستخدمه السكربت 4_predict.py، وتطبيق FastAPI، وأي حاجة تانية.

الاحتمالات بتتحسب من أوزان الانحدار اللوجستي المحفوظة في
`model/logreg_weights.json` (مصفوفة أوزان + متوسط + انحراف)، يعني مفيش حاجة
محتاجة scikit-learn وقت التشغيل — numpy بس. ده بيخلي النشر أخف وأثبت.
"""

import difflib
import json

import numpy as np
import pandas as pd

from common import DATA, MODEL_DIR, LEAGUES, LEAGUE_NAMES

CLASSES = ["H", "D", "A"]
ELO_HOME_ADV = 60.0

# أسماء الفرق في مصادر تانية (ESPN) → الأسماء في football-data.co.uk
ALIASES = {
    "AFC Bournemouth": "Bournemouth", "Hull City": "Hull", "Ipswich Town": "Ipswich",
    "Leeds United": "Leeds", "Manchester United": "Man United", "Coventry City": "Coventry",
    "Nottingham Forest": "Nott'm Forest", "Brighton & Hove Albion": "Brighton",
    "Manchester City": "Man City", "Tottenham Hotspur": "Tottenham", "Newcastle United": "Newcastle",
    "Racing Santander": "Santander", "Deportivo": "La Coruna", "Rayo Vallecano": "Vallecano",
    "Real Sociedad": "Sociedad", "Celta Vigo": "Celta", "Athletic Club": "Ath Bilbao",
    "Atlético Madrid": "Ath Madrid", "Real Betis": "Betis", "Málaga": "Malaga",
    "Feyenoord Rotterdam": "Feyenoord", "AEK Athens": "AEK", "AS Roma": "Roma",
    "Sporting CP": "Sp Lisbon", "Paris Saint-Germain": "Paris SG",
    "Borussia Dortmund": "Dortmund", "Internazionale": "Inter", "FC Porto": "Porto",
    "VfB Stuttgart": "Stuttgart", "Eintracht Frankfurt": "Ein Frankfurt",
    "Borussia Mönchengladbach": "M'gladbach", "Sporting Braga": "Sp Braga",
    "Vitória Guimarães": "Guimaraes", "Bayer Leverkusen": "Leverkusen",
    "Viking FK": "Viking", "LASK Linz": "LASK",
    # فرق مش موجودة في البيانات خالص:
    "Club Brugge": None, "Slavia Prague": None, "Shakhtar Donetsk": None,
    "Slovan Bratislava": None, "Sabah FK": None,
}


def elo_expected(home_elo, away_elo):
    return 1.0 / (1.0 + 10 ** (-((home_elo + ELO_HOME_ADV) - away_elo) / 400.0))


def softmax(z):
    z = np.asarray(z, dtype=float)
    e = np.exp(z - z.max())
    return e / e.sum()


class Predictor:
    def __init__(self, model_dir=MODEL_DIR, data_dir=DATA):
        self.weights = json.loads((model_dir / "logreg_weights.json").read_text(encoding="utf-8"))
        try:
            self.meta = json.loads((model_dir / "metrics.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.meta = {}
        self.state = pd.read_csv(data_dir / "team_state.csv").set_index("team")
        self.features = self.weights["features"]
        self.coef = np.array(self.weights["coef"], dtype=float)          # 3 × n_features
        self.intercept = np.array(self.weights["intercept"], dtype=float)
        self.mean = np.array(self.weights["mean"], dtype=float)
        self.scale = np.array(self.weights["scale"], dtype=float)
        # الموديل v2: مقياس تقييم واحد لكل الفرق، بيتستخدم بس لما الفريقين من دوريين مختلفين
        self.cross = None
        self.gelo = {}
        self.gelo_meta = {}
        try:
            cw = json.loads((model_dir / "logreg_weights_cross.json").read_text(encoding="utf-8"))
            ge = json.loads((data_dir / "global_elo.json").read_text(encoding="utf-8"))
            self.cross = dict(coef=np.array(cw["coef"], dtype=float), intercept=np.array(cw["intercept"], dtype=float),
                              mean=np.array(cw["mean"], dtype=float), scale=np.array(cw["scale"], dtype=float))
            self.gelo = ge.get("ratings", {})
            self.gelo_as_of = ge.get("as_of", "")
            self.gelo_meta = {"as_of": ge.get("as_of", ""), "n_matches": ge.get("n_matches", 0), "n_cross": ge.get("n_cross", 0)}
        except Exception:  # noqa: BLE001 - من غير الملفات دي الموديل بيشتغل زي الأول
            self.cross = None
        self.state_marker = None

    def refresh_global_elo(self, ge: dict):
        """تحديث التقييم العالمي في الذاكرة من نسخة أحدث (الكرون بيكتبها على جيتهاب كل ربع ساعة)."""
        self.gelo = ge.get("ratings", {})
        self.gelo_as_of = ge.get("as_of", "")
        self.gelo_meta = {"as_of": ge.get("as_of", ""), "n_matches": ge.get("n_matches", 0), "n_cross": ge.get("n_cross", 0)}

    def refresh_state(self, csv_text: str, marker=None):
        """تحديث حالة الفرق المحلية (Elo/فورما) في الذاكرة من CSV أحدث. بيرفض ملف بايظ بدل ما يكسر الموديل."""
        import io as _io
        df = pd.read_csv(_io.StringIO(csv_text))
        if "team" not in df.columns or df.empty or len(df) < 50:
            raise ValueError("team_state csv مش سليم")
        self.state = df.set_index("team")
        self.state_marker = marker

    # ---------- معلومات عامة ----------
    @property
    def trained_until(self):
        return self.meta.get("trained_until", "")

    @property
    def n_matches(self):
        return self.meta.get("n_total", 0)

    def teams(self, league=None):
        s = self.state.reset_index()
        if league:
            s = s[s["league"] == league]
        return sorted(s["team"].tolist())

    def leagues(self):
        return self.state.reset_index().groupby("league")["team"].apply(list).to_dict()

    def resolve(self, name: str):
        """يرجع اسم الفريق الرسمي اللي في البيانات، أو None لو مش معروف."""
        if name in self.state.index:
            return name
        if name in ALIASES:
            return ALIASES[name]
        match = difflib.get_close_matches(name, list(self.state.index), n=1, cutoff=0.82)
        return match[0] if match else None

    # ---------- التنبؤ ----------
    def features_for(self, home: str, away: str, elo=None):
        h = self.state.loc[home]
        a = self.state.loc[away]
        eh, ea = elo if elo else (h["elo"], a["elo"])
        row = {
            "elo_home": eh, "elo_away": ea,
            "elo_diff": eh - ea,
            "elo_exp_home": elo_expected(eh, ea),
            "form5_pts_home": h["form5_pts"], "form5_gf_home": h["form5_gf"], "form5_ga_home": h["form5_ga"],
            "form5_pts_away": a["form5_pts"], "form5_gf_away": a["form5_gf"], "form5_ga_away": a["form5_ga"],
            "home3_pts_home": h["home3_pts"], "away3_pts_away": a["away3_pts"],
            "rest_home": 5, "rest_away": 5,      # متوسط أيام الراحة (تقريب معقول)
            "match_no_home": 15,
        }
        for lg in LEAGUE_NAMES:
            row[f"lg_{lg}"] = 1.0 if h["league"] == lg else 0.0
        return np.array([row[f] for f in self.features], dtype=float)

    def proba(self, x, cross=False):
        m = self.cross if cross else None
        if m is None:
            z = self.intercept + ((x - self.mean) / self.scale) @ self.coef.T
        else:
            z = m["intercept"] + ((x - m["mean"]) / m["scale"]) @ m["coef"].T
        return softmax(z)

    def is_cross(self, home, away):
        return (self.cross is not None and self.state.loc[home, "league"] != self.state.loc[away, "league"])

    def predict(self, home_name: str, away_name: str):
        home, away = self.resolve(home_name), self.resolve(away_name)
        if home is None or away is None:
            missing = [n for n, v in [(home_name, home), (away_name, away)] if v is None]
            return {"ok": False, "not_covered": True,
                    "error": "مش مغطّاة: " + ", ".join(missing) + " (دوري مش في بياناتنا، فمفيش احتمال بنقدّمه)"}

        cross = self.is_cross(home, away)
        if cross and (home not in self.gelo or away not in self.gelo):
            return {"ok": False, "not_covered": True,
                    "error": "مش مغطّاة: مفيش تقييم عالمي لـ " + ", ".join(n for n in (home, away) if n not in self.gelo)}
        x = self.features_for(home, away, (self.gelo[home], self.gelo[away])) if cross else self.features_for(home, away)
        p = dict(zip(CLASSES, [float(round(v, 4)) for v in self.proba(x, cross)]))
        h, a = self.state.loc[home], self.state.loc[away]
        return {
            "ok": True, "home": home, "away": away,
            "league": LEAGUE_NAMES.get(h["league"], h["league"]),
            "probabilities": {"home_win": p["H"], "draw": p["D"], "away_win": p["A"]},
            "elo": {"home": float(h["elo"]), "away": float(a["elo"])},
            "form": {"home": float(h["form5_pts"]), "away": float(a["form5_pts"])},
            "model": "v2-global" if cross else "v1",
            "pick": {"H": f"فوز {home}", "D": "تعادل", "A": f"فوز {away}"}[max(p, key=p.get)],
        }
