# -*- coding: utf-8 -*-
"""scripts/build_award_photos.py — صور فايزين جائزة أفضل لاعب في الشهر.

نفس منطق صور تشكيلة الأسبوع: بحث في كومنز، كشف وش، والتأكد إن القصّة نفسها فيها وش،
وبعدين أكبر وش بالبكسل. الترخيص والمصدر بيتسجّلوا مع كل صورة. لو مفيش صورة مقروءة،
الصفحة بتحطّ دايرة بالحروف الأولى.

التشغيل: python scripts/build_award_photos.py
"""
import importlib.util, io, json, base64, os, sys
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image
spec=importlib.util.spec_from_file_location("bt", os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_tow_photos.py")); bt=importlib.util.module_from_spec(spec); spec.loader.exec_module(bt)
d=json.load(open('data/players/monthly_awards.json'))
winners=[v['top'][0] for v in d['leagues'].values() if v.get('top')]
out={}
for w in winners:
    name=w['name']; best=None
    for t in bt.PREFERRED.get(name,[])+bt.page_image_titles(name)+bt.commons_candidates(name):
        info=bt.file_info(t)
        if not info: continue
        got=bt.try_candidate(info,name)
        if not got: continue
        sq,box,ratio,fpx=got
        if ratio<0.42: continue
        if best is None or fpx>best[0]: best=(fpx,ratio,sq,box,info)
        if fpx>=400 and ratio>=0.45: break
    if not best:
        out[name]={"img":None,"team":w['team']}; print("FALLBACK",name); continue
    fpx,ratio,sq,box,info=best
    buf=io.BytesIO(); sq.resize((256,256),Image.LANCZOS).save(buf,format="JPEG",quality=84,optimize=True)
    out[name]={"img":"data:image/jpeg;base64,"+base64.b64encode(buf.getvalue()).decode(),"team":w['team'],
               "crop":box,"face_ratio":round(ratio,2),"face_px":fpx,"license":info["license"],
               "artist":info["artist"],"file":info["file"],"source":info["source"]}
    print("OK",name,"|",info["license"],"|",fpx,"px |",info["file"][:50])
json.dump(out,open('data/players/monthly_awards_photos.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)
print("wrote",len(out))
