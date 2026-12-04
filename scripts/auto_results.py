#!/usr/bin/env python3
"""Auto-record finished match results into data/record.json.

Sources are the same ones used to verify kickoff times:
  * ESPN public scoreboard JSON (site.api.espn.com)
  * BBC Sport scores & fixtures page (HTML; UK time = UTC in December)

Rules:
  * Only a source that reports a FINAL score can write a result. Nothing is guessed.
  * If two sources disagree, nothing is written and the fixture waits for the next run.
  * Postponed / abandoned / cancelled fixtures get a state marker, never a score.
  * A score that a source later reports differently is corrected, with the old one kept
    in result_history. The prediction itself (p, pick) is never touched.
  * A fetch that fails writes nothing and leaves the fixture for the next run.

Usage:
  python scripts/auto_results.py            # write changes into data/record.json
  python scripts/auto_results.py --dry-run  # report what would change, write nothing
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    CAIRO = ZoneInfo("Africa/Cairo")
except Exception:  # pragma: no cover - zoneinfo is stdlib on 3.9+
    CAIRO = timezone(timedelta(hours=2))

ROOT = Path(__file__).resolve().parent.parent
RECORD = ROOT / "data" / "record.json"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
TIMEOUT = 25
GRACE = timedelta(minutes=150)      # a match cannot be over before kickoff + 2h30
CORRECTION_WINDOW = timedelta(days=7)

LEAGUE = {
    "الدوري الإنجليزي": "eng.1",
    "الدوري الإسباني": "esp.1",
    "دوري أبطال أوروبا": "uefa.champions",
}

ALIAS = {
    'manchester united': 'man united', 'man utd': 'man united',
    'manchester city': 'man city',
    'nottingham forest': 'nottm forest', 'nottm forest': 'nottm forest', 'nott m forest': 'nottm forest',
    'athletic club': 'ath bilbao', 'athletic bilbao': 'ath bilbao',
    'atletico madrid': 'ath madrid', 'atletico de madrid': 'ath madrid',
    'real sociedad': 'sociedad',
    'deportivo': 'la coruna', 'deportivo la coruna': 'la coruna',
    'espanyol': 'espanol',
    'sporting cp': 'sp lisbon', 'sporting lisbon': 'sp lisbon', 'sporting': 'sp lisbon',
    'hull city': 'hull', 'coventry city': 'coventry', 'ipswich town': 'ipswich',
    'leeds united': 'leeds', 'brighton and hove albion': 'brighton', 'brighton hove albion': 'brighton',
    'tottenham hotspur': 'tottenham', 'newcastle united': 'newcastle', 'afc bournemouth': 'bournemouth',
    'celta vigo': 'celta', 'rayo vallecano': 'vallecano', 'racing santander': 'santander',
    'real betis': 'betis', 'as roma': 'roma', 'internazionale': 'inter', 'inter milan': 'inter',
    'borussia dortmund': 'dortmund',
    'fc porto': 'porto', 'paris saint germain': 'paris sg', 'psg': 'paris sg',
    'aek athens': 'aek', 'vfb stuttgart': 'stuttgart', 'psv': 'psv eindhoven',
}


def norm(name: str) -> str:
    s = unicodedata.normalize('NFKD', name)
    s = ''.join(c for c in s if not unicodedata.combining(c))
    s = s.lower().replace('&', ' and ')
    s = re.sub(r"[.'`']", '', s)
    s = re.sub(r'[^a-z0-9/ ]', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return ALIAS.get(s, s)


def fetch(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.read().decode("utf-8", "replace")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
        print("  fetch failed: %s (%s)" % (url, exc))
        return None


# ---------------------------------------------------------------- sources

ESPN_STATE = {
    "STATUS_FULL_TIME": "FT",
    "STATUS_POSTPONED": "postponed",
    "STATUS_CANCELED": "canceled",
    "STATUS_CANCELLED": "canceled",
    "STATUS_ABANDONED": "abandoned",
    "STATUS_SUSPENDED": "suspended",
}


def espn_day(league: str, day):
    url = ("https://site.api.espn.com/apis/site/v2/sports/soccer/%s/scoreboard?dates=%s"
           % (league, day.strftime("%Y%m%d")))
    txt = fetch(url)
    if txt is None:
        return None
    try:
        data = json.loads(txt)
    except ValueError:
        print("  bad json from %s" % url)
        return None
    out = {}
    for ev in data.get("events", []):
        comps = ev.get("competitions") or []
        if not comps:
            continue
        teams = {t.get("homeAway"): t for t in comps[0].get("competitors", [])}
        h, a = teams.get("home"), teams.get("away")
        if not h or not a:
            continue
        state = ESPN_STATE.get(ev.get("status", {}).get("type", {}).get("name", ""), "other")
        item = {"state": state}
        if state == "FT":
            try:
                item["hg"] = int(h.get("score"))
                item["ag"] = int(a.get("score"))
            except (TypeError, ValueError):
                item["state"] = "other"
        out[(norm(h["team"]["displayName"]), norm(a["team"]["displayName"]))] = item
    return out


FT_RE = re.compile(r"^(.+?)\s+(\d{1,2})\s*,\s*(.+?)\s+(\d{1,2})\s+at\s+Full time$", re.I)
VS_RE = re.compile(r"^(.+?)\s+v\s+(.+?)(?:\s+at\s+(.+))?$", re.I)


def bbc_day(day):
    url = "https://www.bbc.com/sport/football/scores-fixtures/%s" % day.strftime("%Y-%m-%d")
    txt = fetch(url)
    if txt is None:
        return None
    out = {}
    for raw in re.findall(r'<span class="visually-hidden[^"]*">([^<]{3,160})</span>', txt):
        s = html.unescape(raw).strip()
        m = FT_RE.match(s)
        if m:
            out[(norm(m.group(1)), norm(m.group(3)))] = {
                "state": "FT", "hg": int(m.group(2)), "ag": int(m.group(4))}
            continue
        m2 = VS_RE.match(s)
        if m2:
            tail = (m2.group(3) or "").lower()
            state = ("postponed" if "postpon" in tail else
                     "abandoned" if "abandon" in tail else
                     "canceled" if "cancel" in tail or "cancell" in tail else None)
            if state:
                out[(norm(m2.group(1)), norm(m2.group(2)))] = {"state": state}
    return out


# ---------------------------------------------------------------- helpers

def kickoff(entry):
    raw = entry.get("kickoff_utc")
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def reference_day(entry, now):
    """The day to look the fixture up on, in UTC."""
    k = kickoff(entry)
    if k is not None:
        return k.date()
    d = entry.get("date") or now.astimezone(CAIRO).date().isoformat()
    try:
        return datetime.strptime(d, "%Y-%m-%d").date()
    except ValueError:
        return now.astimezone(CAIRO).date()


def pending(entry, now):
    if entry.get("result"):
        return False
    k = kickoff(entry)
    if k is not None:
        return now >= k + GRACE
    try:
        d = datetime.strptime(entry.get("date", ""), "%Y-%m-%d").date()
    except ValueError:
        return False
    return d < now.astimezone(CAIRO).date()


def correction_candidate(entry, now):
    if not entry.get("result"):
        return False
    stamp = entry.get("result_recorded_at")
    if not stamp:
        return False
    try:
        when = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return now - when <= CORRECTION_WINDOW


def res_of(hg, ag):
    return "H" if hg > ag else ("D" if hg == ag else "A")


def compute(record, now=None):
    """Work out the results that can be written, in place. Returns (changed, log, meta).

    Reads nothing from disk and writes nothing: the CLI and the scheduled function share it.
    """
    log = []
    meta = {"checked": 0, "espn_pages": 0, "bbc_pages": 0, "sources_ok": False,
            "recorded": [], "states": [], "skipped": []}
    now = now or datetime.now(timezone.utc)
    entries = record.get("entries", [])

    todo = [e for e in entries if pending(e, now) or correction_candidate(e, now)]
    meta["checked"] = len(todo)
    log.append("checked at %sZ, %d fixture(s) to look at"
               % (now.strftime("%Y-%m-%dT%H:%M"), len(todo)))
    if not todo:
        return False, log, meta

    espn_cache, bbc_cache = {}, {}
    for e in todo:
        day = reference_day(e, now)
        league = LEAGUE.get(e.get("competition", ""))
        if league:
            for d in (day, day - timedelta(days=1)):
                espn_cache.setdefault((league, d), None)
        for d in (day, day - timedelta(days=1)):
            bbc_cache.setdefault(d, None)

    for key in list(espn_cache):
        espn_cache[key] = espn_day(key[0], key[1])
    for d in list(bbc_cache):
        bbc_cache[d] = bbc_day(d)

    meta["espn_pages"] = sum(1 for v in espn_cache.values() if v is not None)
    meta["bbc_pages"] = sum(1 for v in bbc_cache.values() if v is not None)
    meta["sources_ok"] = bool(meta["espn_pages"] or meta["bbc_pages"])
    log.append("sources: ESPN %d/%d pages, BBC %d/%d pages"
               % (meta["espn_pages"], len(espn_cache), meta["bbc_pages"], len(bbc_cache)))
    if not meta["sources_ok"]:
        log.append("no source reachable, nothing written")
        return False, log, meta

    changed = False
    last_write = None

    for e in todo:
        key = (norm(e["home"]), norm(e["away"]))
        day = reference_day(e, now)
        league = LEAGUE.get(e.get("competition", ""))
        reports = []
        if league:
            for d in (day, day - timedelta(days=1)):
                item = (espn_cache.get((league, d)) or {}).get(key)
                if item:
                    reports.append(("ESPN", item))
                    break
        for d in (day, day - timedelta(days=1)):
            item = (bbc_cache.get(d) or {}).get(key)
            if item:
                reports.append(("BBC Sport", item))
                break

        label = "%s %s-%s" % (e.get("date"), e.get("home"), e.get("away"))
        if not reports:
            log.append("  %s: no report yet" % label)
            continue

        fts = [(src, r) for src, r in reports if r.get("state") == "FT"]
        states = [r.get("state") for src, r in reports if r.get("state") != "FT"]

        if fts:
            scores = {(r["hg"], r["ag"]) for src, r in fts}
            if len(scores) > 1:
                log.append("  %s: sources disagree %s - nothing written" % (label, sorted(scores)))
                meta["skipped"].append({"fixture": label, "why": "sources disagree"})
                continue
            hg, ag = scores.pop()
            srcs = sorted({src for src, _ in fts})
            old = e.get("result")
            if old and (old.get("hg"), old.get("ag")) == (hg, ag):
                log.append("  %s: already %d-%d, unchanged" % (label, hg, ag))
                continue
            if old:
                if not (len(srcs) >= 2 or srcs == ["ESPN"]):
                    log.append("  %s: single-source correction (%s) not applied" % (label, ",".join(srcs)))
                    meta["skipped"].append({"fixture": label, "why": "single-source correction"})
                    continue
                e.setdefault("result_history", []).append({
                    "hg": old.get("hg"), "ag": old.get("ag"), "res": old.get("res"),
                    "source": e.get("result_source"), "recorded_at": e.get("result_recorded_at")})
                log.append("  %s: CORRECTION %s -> %d-%d (%s)" % (
                    label, "%s-%s" % (old.get("hg"), old.get("ag")), hg, ag, "+".join(srcs)))
            else:
                log.append("  %s: record %d-%d (%s)" % (label, hg, ag, "+".join(srcs)))
            e["result"] = {"hg": hg, "ag": ag, "res": res_of(hg, ag)}
            e["hit"] = bool(e.get("pick")) and e["pick"] == e["result"]["res"]
            e["result_source"] = " + ".join(srcs)
            e["result_recorded_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
            for k in ("state", "state_source", "state_recorded_at"):
                e.pop(k, None)
            meta["recorded"].append({"fixture": label, "score": "%d-%d" % (hg, ag),
                                     "source": e["result_source"], "hit": e["hit"],
                                     "correction": bool(old)})
            changed = True
            last_write = now
            continue

        known = [s for s in states if s in ("postponed", "abandoned", "canceled", "suspended")]
        if known:
            state = known[0]
            if e.get("state") != state:
                log.append("  %s: %s - no score written" % (label, state))
                e["state"] = state
                e["state_source"] = "+".join(sorted({src for src, r in reports
                                                     if r.get("state") == state}))
                e["state_recorded_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
                meta["states"].append({"fixture": label, "state": state})
                changed = True
            continue

        log.append("  %s: no final score yet" % label)

    if changed and last_write is not None:
        record["updated"] = last_write.astimezone(CAIRO).date().isoformat()
    if not changed:
        log.append("no change")
    return changed, log, meta


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    record = json.loads(RECORD.read_text(encoding="utf-8"))
    changed, log, meta = compute(record)
    for line in log:
        print(line)
    if not changed:
        return 0
    if args.dry_run:
        print("dry run: nothing written")
        return 0
    RECORD.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    print("record.json written, updated=%s" % record.get("updated"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
