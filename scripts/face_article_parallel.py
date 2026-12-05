"""ساق المقال (ويكيبيديا/كومنز) بالتوازي، للاعيبة صفحة الانتقالات بترتيب الصفحة.

نفس منطق face_pipeline.main بالظبط (نفس الدوال، نفس الحقول، نفس الترخيص والمؤلف)،
بس بشوية ثريدات عشان الـ323 اسم يخلصوا في دقايق مش في ساعات.
"""
import argparse
import io
import json
import re
import sys
import time
import urllib.parse
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

DETECT = threading.Lock()   # كشف الوش مش آمن على التوازي في نفس العملية

from PIL import Image

sys.path.insert(0, "scripts")
import face_pipeline as F  # noqa: E402
import build_faces as bf  # noqa: E402
import build_tow_photos as tp  # noqa: E402


def one(name, team, faces=None, cache=None):
    faces = faces or {}
    cache = cache or {}
    """يرجع (name, face_rec|None, cache_rec, residue_rec|None)."""
    rec = cache.get(name) or {}
    if (faces.get(name) or {}).get("src"):
        return name, None, rec, None
    if rec.get("none"):
        return name, None, rec, None
    if not rec.get("img"):
        try:
            page = F.resolve(name, team)
            if not page:
                return name, None, {"none": True, "why": "no footballer article", "at": time.time()}, \
                    {"name": name, "team": team, "why": "no footballer article"}
            img = F.lead_image(page["title"])
            if not img:
                return name, None, {"none": True, "why": "article has no image",
                                    "page": page["title"], "at": time.time()}, \
                    {"name": name, "team": team, "why": "article has no image", "page": page["title"]}
            rec = {"page": page["title"], "img": img, "at": time.time()}
        except Exception as e:
            return name, None, {"none": True, "why": "resolve failed: %s" % type(e).__name__,
                                "at": time.time()}, {"name": name, "team": team, "why": "resolve failed"}
    try:
        raw = None
        for cand in (F.to_original(rec["img"]), rec["img"]):
            try:
                raw = F._get(cand, ua=F.IMG_UA)
                break
            except Exception:
                continue
        if raw is None:
            raise RuntimeError("download blocked")
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        with DETECT:
            face = tp.largest_face(img)
        if face is None:
            rec["needs_box"] = True
            return name, None, rec, {"name": name, "team": team,
                                     "why": "no readable face in the article image",
                                     "page": rec.get("page")}
        with DETECT:
            sq, box = tp.crop_face(img, face)
        bf.FACES.mkdir(parents=True, exist_ok=True)
        out = bf.FACES / (bf.slugify(name) + ".jpg")
        sq.resize((bf.SIZE, bf.SIZE), Image.LANCZOS).save(out, format="JPEG", quality=86, optimize=True)
        fname = re.sub(r"^\d+px-", "", urllib.parse.unquote(rec["img"].split("/")[-1]))
        li = F.licence(fname)
        article = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(
            (rec.get("page") or "").replace(" ", "_"))
        fr = {"src": "/faces/" + out.name, "credit": article, "source": article,
              "from": "article", "file": fname, "license": li["license"], "author": li["author"],
              "face_px": int(face[2]), "box": box,
              "src_w": img.width, "src_h": img.height,
              # نسبة مساحة الوش من كادر الصورة الأصلية: الوش ممكن يكون الوحيد في القص
              # وبرضه مش بيبان في دايرة ٥٦ بكسل لو كان صغير جوه صورة كبيرة
              "frame_share": round((face[2] * face[3]) / float(img.width * img.height), 5)}
        rec["src"] = fr["src"]
        rec["license"] = li["license"]
        rec["author"] = li["author"]
        return name, fr, rec, None
    except Exception:
        return name, None, rec, {"name": name, "team": team, "why": "article image not usable"}


def one_club(name, team):
    """ساق كارت النادي: صورة من صفحة النادي الرسمية، مع لينك الصفحة كمصدر."""
    try:
        csrc, cpage, cnum = F.club_image(name, team)
        if not csrc:
            return name, None, None, None
        raw = F._get(csrc, ua=F.IMG_UA)
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        with DETECT:
            face = tp.largest_face(img)
        if face is None:
            return name, None, None, {"name": name, "team": team, "why": "club card: no face"}
        with DETECT:
            sq, box = tp.crop_face(img, face)
        bf.FACES.mkdir(parents=True, exist_ok=True)
        out = bf.FACES / (bf.slugify(name) + ".jpg")
        sq.resize((bf.SIZE, bf.SIZE), Image.LANCZOS).save(out, format="JPEG", quality=86, optimize=True)
        fr = {"src": "/faces/" + out.name, "credit": cpage, "source": cpage, "from": "club",
              "file": csrc.split("/")[-1][:80], "license": "press/club media - source named",
              "author": "", "face_px": int(face[2]), "box": box,
              "src_w": img.width, "src_h": img.height,
              "frame_share": round((face[2] * face[3]) / float(img.width * img.height), 5)}
        return name, fr, None, None
    except Exception:
        return name, None, None, {"name": name, "team": team, "why": "club card: failed"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--leg", default="article", choices=("article", "club"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--seconds", type=int, default=100)
    args = ap.parse_args()

    faces = json.loads(F.FACES.read_text(encoding="utf-8")) if F.FACES.exists() else {}
    cache = json.loads(F.CACHE.read_text(encoding="utf-8")) if F.CACHE.exists() else {}
    residue = {}
    if F.RESIDUE.exists():
        try:
            residue = {r["name"]: r for r in json.loads(F.RESIDUE.read_text(encoding="utf-8"))}
        except Exception:
            residue = {}

    # اللي اتشال في تمريرة الجودة مبيترجعش تلقائي بنفس الصورة
    rej = {}
    qf = F.DATA / "faces_rejected.json"
    if qf.exists():
        try:
            rej = json.loads(qf.read_text(encoding="utf-8"))
        except Exception:
            rej = {}
    names = F.names_on_site()
    todo = [(n, names.get(n, "")) for n in F.transfer_order() if n not in rej
            if not (faces.get(n) or {}).get("src") and not (cache.get(n) or {}).get("none")
            and n not in rej]
    if args.limit:
        todo = todo[:args.limit]
    print("todo", len(todo), flush=True)

    started = time.time()
    added = 0
    done = 0
    # بروسيسات مش ثريدات: كشف الوش مش آمن على نفس العملية في نفس الوقت (سيجفولت)
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        fn = one if args.leg == "article" else one_club
        futs = {ex.submit(fn, n, t, faces, cache) if args.leg == "article"
                else ex.submit(fn, n, t): (n, t) for n, t in todo}
        for fut in as_completed(futs):
            name, fr, rec, res = fut.result()
            done += 1
            if rec:
                cache[name] = rec
            if fr:
                faces[name] = fr
                residue.pop(name, None)
                added += 1
            elif res:
                residue[name] = res
            if done % 25 == 0:
                # نحفظ على الطريق: لو الوقت خلص السطور اللي اتشغلت مش بتضيع
                F.FACES.write_text(json.dumps(faces, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
                F.CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
                print("done", done, "added", added, "%.0fs" % (time.time() - started), flush=True)
            if time.time() - started > args.seconds - 4:
                for f in futs:
                    f.cancel()
                break

    F.FACES.write_text(json.dumps(faces, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    F.CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    F.RESIDUE.write_text(json.dumps(list(residue.values()), ensure_ascii=False, indent=0),
                         encoding="utf-8")
    print("faces %d | +%d | done %d | %.0fs" % (len(faces), added, done, time.time() - started))


if __name__ == "__main__":
    main()
