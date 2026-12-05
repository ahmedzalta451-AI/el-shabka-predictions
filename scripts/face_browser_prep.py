# -*- coding: utf-8 -*-
"""scripts/face_browser_prep.py — بيجهّز دفعات صور اللاعبين لساق البراوزر.

بياخد كل اسم على الموقع مالوش صورة، بيتأكد إن مقاله اتحلّ (وبيحلّه لو لسه)، وبيجهّز ملفات JS
البراوزر يرسمها على canvas بمقاسات ثابتة (خلية ٣٢٠ بكسل)، ومعاها manifest بترتيب الأسماء.

التشغيل: python scripts/face_browser_prep.py [--limit 40]
بيطلع: /tmp/face_browser/batch-N.js و /tmp/face_browser/manifest.json
وبعده: شغّل الدفعات في البراوزر، خد سكرين شوت لكل واحدة، وبعدين:
  python scripts/face_browser_apply.py --sheets /downloads/shot-0.png /downloads/shot-1.png ...
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import face_pipeline as fp  # noqa: E402

OUT = "/tmp/face_browser"
CELL = 320
COLS = 3
ROWS = 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--names-file", default="",
                    help="ملف فيه أسماء سطر لكل اسم: يجهّز الدفعات للأسماء دي بس")
    args = ap.parse_args()

    faces = json.loads(fp.FACES.read_text(encoding="utf-8")) if fp.FACES.exists() else {}
    cache = json.loads(fp.CACHE.read_text(encoding="utf-8")) if fp.CACHE.exists() else {}
    names = fp.names_on_site()
    if args.names_file:
        want = {l.strip() for l in open(args.names_file, encoding="utf-8") if l.strip()}
        names = {n: t for n, t in names.items() if n in want}

    todo = []
    for name, team in sorted(names.items()):
        if (faces.get(name) or {}).get("src"):
            continue
        rec = cache.get(name) or {}
        if not rec.get("img"):
            if rec.get("none"):
                continue
            try:
                page = fp.resolve(name, team)
                if not page:
                    cache[name] = {"none": True, "why": "no footballer article"}
                    continue
                img = fp.lead_image(page["title"])
                if not img:
                    cache[name] = {"none": True, "why": "article has no image", "page": page["title"]}
                    continue
                cache[name] = {"page": page["title"], "img": img}
            except Exception:
                continue
        todo.append({"name": name, "img": cache[name]["img"]})
        if len(todo) >= args.limit:
            break

    fp.CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True),
                        encoding="utf-8")
    os.makedirs(OUT, exist_ok=True)
    per = COLS * ROWS
    manifest = []
    for k in range(0, len(todo), per):
        chunk = todo[k:k + per]
        js = ("const items = " + json.dumps(chunk, ensure_ascii=False) + ";\n"
              "const CELL=%d, COLS=%d, ROWS=%d;\n" % (CELL, COLS, ROWS) +
              "const c=document.createElement('canvas'); c.width=COLS*CELL; c.height=ROWS*CELL;\n"
              "const x=c.getContext('2d'); x.fillStyle='#000'; x.fillRect(0,0,c.width,c.height);\n"
              "await Promise.all(items.map(function(it,i){ return new Promise(function(res){\n"
              "  const im=new Image(); im.onload=function(){ const s=Math.max(CELL/im.width, CELL/im.height);\n"
              "    const w=im.width*s, h=im.height*s; x.drawImage(im,(i%COLS)*CELL+(CELL-w)/2,Math.floor(i/COLS)*CELL+(CELL-h)/2,w,h); res(); };\n"
              "  im.onerror=function(){ res(); }; im.src=it.img; }); }));\n"
              "document.body.innerHTML=''; document.body.style.margin='0'; document.body.appendChild(c);\n"
              "return items.length;")
        open(os.path.join(OUT, "batch-%d.js" % (k // per)), "w").write(js)
        manifest.append({"batch": k // per, "names": [x["name"] for x in chunk]})
    json.dump(manifest, open(os.path.join(OUT, "manifest.json"), "w"), ensure_ascii=False, indent=1)
    print("prepared %d names in %d batches -> %s" % (len(todo), len(manifest), OUT))


if __name__ == "__main__":
    main()
