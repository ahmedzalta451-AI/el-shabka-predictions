# -*- coding: utf-8 -*-
"""
common.py — إعدادات المشروع المشتركة (Shared settings)
=====================================================
كل السكربتات بتستورد من هنا: أسماء الدوريات، المسارات، والدالة اللي بتقرا ملفات CSV.
"""

import sys
from pathlib import Path

import pandas as pd

# على ويندوز الطرفية أحيانا مش بتفهم العربي — السطرين دول بيخلو الطباعة UTF-8
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

# مسارات المشروع (Project paths)
ROOT = Path(__file__).resolve().parent
DATA_RAW = ROOT / "data" / "raw"
DATA = ROOT / "data"
MODEL_DIR = ROOT / "model"
OUTPUT = ROOT / "output"

# بنعمل المجلدات لو مش موجودة، وبنتجاهل الخطأ لو الملفات للقراءة فقط
# (زي سيرفرات Vercel اللي بتشغّل الكود من /var/task للقراءة فقط)
for _p in (DATA_RAW, DATA, MODEL_DIR, OUTPUT):
    try:
        _p.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

# الدوريات المتاحة مجانا على football-data.co.uk
# القيمة = (اسم الدوري بالعربي, كود الملف, هل هو "دوري كبير" نستخدمه في التقييم)
LEAGUES = {
    "E0":  ("الدوري الإنجليزي الممتاز", "E0"),
    "SP1": ("الدوري الإسباني (لا ليغا)", "SP1"),
    "D1":  ("الدوري الألماني (بوندسليغا)", "D1"),
    "I1":  ("الدوري الإيطالي (سيري آ)", "I1"),
    "F1":  ("الدوري الفرنسي (ليغ 1)", "F1"),
    "N1":  ("الدوري الهولندي", "N1"),
    "P1":  ("الدوري البرتغالي", "P1"),
    "T1":  ("الدوري التركي", "T1"),
    "G1":  ("الدوري اليوناني", "G1"),
    "E1":  ("دوري البطولة الإنجليزي (تشامبيونشيب)", "E1"),
}

# دوريات إضافية من مجلد /new (ملف واحد لكل دوري فيه كل المواسم)
# بنستخدمها عشان نغطي فرق دوري الأبطال اللي مش في الدوريات الكبيرة
EXTRA_LEAGUES = {
    "NOR": "الدوري النرويجي", "AUT": "الدوري النمساوي", "DNK": "الدوري الدنماركي",
    "SWZ": "الدوري السويسري", "POL": "الدوري البولندي", "ROU": "الدوري الروماني",
    "SWE": "الدوري السويدي", "IRL": "الدوري الأيرلندي", "FIN": "الدوري الفنلندي",
    "RUS": "الدوري الروسي",
}
EXTRA_START_SEASON = 2016   # ناخد من موسم 2016/17 وطالع

# أسماء الدوريات بالعربي (الرئيسية + الإضافية)
LEAGUE_NAMES = {k: v[0] for k, v in LEAGUES.items()}
LEAGUE_NAMES.update(EXTRA_LEAGUES)

# المواسم: 2122 يعني 2021/2022 ... 2627 يعني 2026/2027 (الموسم الحالي)
SEASONS = ["2122", "2223", "2324", "2425", "2526", "2627"]

# الأعمدة اللي بنحتاجها من ملفات football-data.co.uk
USECOLS = [
    "Div", "Date", "Time", "HomeTeam", "AwayTeam",
    "FTHG", "FTAG", "FTR",
    "B365H", "B365D", "B365A",   # أسعار المراهنات (بنستخدمها كمقارنة، مش كمدخل للموديل)
    "AvgH", "AvgD", "AvgA",      # متوسط الأسعار من كل شركات المراهنات
]


def read_raw(div: str, season: str) -> pd.DataFrame | None:
    """يقرا ملف CSV واحد. بيرجع None لو الملف مش موجود."""
    path = DATA_RAW / f"{div}_{season}.csv"
    if not path.exists() or path.stat().st_size < 2000:
        return None
    df = pd.read_csv(path, encoding="utf-8-sig", usecols=lambda c: c in USECOLS)
    df["league"] = div
    df["season"] = season
    return df


def read_extra(code: str) -> pd.DataFrame | None:
    """يقرا ملف دوري إضافي من data/raw/new_<CODE>.csv (كل المواسم في ملف واحد)."""
    path = DATA_RAW / f"new_{code}.csv"
    if not path.exists() or path.stat().st_size < 2000:
        return None
    df = pd.read_csv(path, encoding="utf-8-sig", low_memory=False)
    df = df.rename(columns={"Home": "HomeTeam", "Away": "AwayTeam", "HG": "FTHG",
                            "AG": "FTAG", "Res": "FTR"})
    # عمود الموسم ممكن يكون "2016" أو "2016/2017" — بناخد أول 4 أرقام
    season_start = df["Season"].astype(str).str.extract(r"(\d{4})")[0].astype(float)
    df = df[season_start >= EXTRA_START_SEASON].copy()
    df["league"] = code
    df["season"] = season_start[df.index].astype(int).astype(str)
    for src, dst in [("AvgCH", "AvgH"), ("AvgCD", "AvgD"), ("AvgCA", "AvgA"),
                     ("PSCH", "B365H"), ("PSCD", "B365D"), ("PSCA", "B365A")]:
        if src in df.columns:
            df[dst] = df[src]
    keep = ["Div", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR",
            "AvgH", "AvgD", "AvgA", "B365H", "B365D", "B365A", "league", "season"]
    for c in keep:
        if c not in df.columns:
            df[c] = pd.NA
    return df[keep]
