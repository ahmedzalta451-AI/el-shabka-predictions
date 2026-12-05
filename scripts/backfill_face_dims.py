"""أبعاد الصورة الأصلية لكل صورة لاعب، من غير تنزيل الصورة كلها (أول ٦٤ كيلو بس)."""
import io
import json
import sys
import urllib.request

from PIL import Image

sys.path.insert(0, "scripts")
import face_pipeline as F  # noqa: E402


def size_from_url(url, ua):
    for cand in (F.to_original(url), url):
        try:
            req = urllib.request.Request(cand, headers={"User-Agent": ua, "Range": "bytes=0-65535"})
            raw = urllib.request.urlopen(req, timeout=20).read()
            return Image.open(io.BytesIO(raw)).size
        except Exception:
            continue
    return None


def main():
    faces = json.loads(F.FACES.read_text(encoding="utf-8"))
    cache = json.loads(F.CACHE.read_text(encoding="utf-8"))
    tr = json.loads((F.DATA.parent / "transfer.json").read_text(encoding="utf-8"))
    names = [p["name"] for p in tr["players"] if (faces.get(p["name"]) or {}).get("src")]
    need = [n for n in names if not faces[n].get("src_w")]
    got = 0
    for n in need:
        url = (cache.get(n) or {}).get("img")
        if not url:
            continue
        wh = size_from_url(url, F.IMG_UA)
        if wh:
            faces[n]["src_w"], faces[n]["src_h"] = wh
            got += 1
    F.FACES.write_text(json.dumps(faces, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    print("needed", len(need), "filled", got)


if __name__ == "__main__":
    main()
