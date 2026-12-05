/* القايمة الجانبية (Drawer). عشان تضيف صفحة جديدة: ضيف سطر في MENU بس. */
(function(){
  /* التابات السفلية: بتتضاف تلقائي لكل صفحة بتحمّل shell.js. عشان تغيّر/تضيف تاب عدّل TABS بس. */
  var TABS = [
    {href:"/", label:"توقعات النهاردة", icon:'<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/></svg>'},
    {href:"/predict", label:"احسب توقع", icon:'<svg viewBox="0 0 24 24"><rect x="5" y="3" width="14" height="18" rx="2.5"/><path d="M8.5 7.5h7M9 12h.01M12 12h.01M15 12h.01M9 16h.01M12 16h.01M15 16h.01"/></svg>'},
    {href:"/record", label:"السجل", icon:'<svg viewBox="0 0 24 24"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg>'}
  ];
  var MENU = [
    {href:"/standings", label:"الترتيب",
     icon:'<svg viewBox="0 0 24 24"><path d="M4 5h16M4 10h16M4 15h16M4 20h10"/></svg>'},
    {href:"/projection", label:"الترتيب المتوقع",
     icon:'<svg viewBox="0 0 24 24"><path d="M4 19V9M10 19V5M16 19v-8M22 19H2"/><path d="M4 9l6-4 6 8"/></svg>'},
    {href:"/week", label:"أهم ماتشات الأسبوع",
     icon:'<svg viewBox="0 0 24 24"><path d="M12 3l2.6 5.6 6.1.8-4.5 4.2 1.2 6-5.4-3-5.4 3 1.2-6L3.3 9.4l6.1-.8z"/></svg>'},
    {href:"/simulation", label:"محاكاة الموسم",
     icon:'<svg viewBox="0 0 24 24"><path d="M3 17l5-5 4 4 8-9"/><path d="M15 7h5v5"/></svg>'},
    {href:"/parallel", label:"عالم موازٍ",
     icon:'<svg viewBox="0 0 24 24"><circle cx="9" cy="12" r="6"/><circle cx="15" cy="12" r="6"/></svg>'},
    {href:"/ballon-dor", label:"صاحب البلندور",
     icon:'<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="3.5"/><path d="M5 20c0-3.3 3.1-6 7-6s7 2.7 7 6"/></svg>'},
    {href:"/formations", label:"أحسن ١١",
     icon:'<svg viewBox="0 0 24 24"><path d="M4 20v-4a8 8 0 0116 0v4"/><circle cx="12" cy="7" r="3"/><path d="M9 20h6"/></svg>'},
    {href:"/transfer", label:"الانتقالات",
     icon:'<svg viewBox="0 0 24 24"><path d="M4 8h13l-3-3M20 16H7l3 3"/><path d="M4 8l3 3M20 16l-3-3"/></svg>'},
    {href:"/awards", label:"الجوايز",
     icon:'<svg viewBox="0 0 24 24"><circle cx="12" cy="9" r="5"/><path d="M9 13.5L8 21l4-2 4 2-1-7.5"/></svg>'}
    // ضيف هنا: {href:"/xxx", label:"الاسم", icon:'<svg viewBox="0 0 24 24">...</svg>'},
  ];
  /* ===== سلّم التصميم: مسافات وأنواع وأنصاف أقطار واحدة لكل الصفحات =====
     المسافات: 4 / 8 / 12 / 16 / 24 / 32 / 48
     الأنواع: 11.5 / 12.5 / 13.5 / 15 / 18 / 22 / 27 / 30
     الأنصاف: 10 / 14 / 18
     الهامش الجانبي: 12 موبايل، 24 تابلت، 32 ديسكتوب */
  var TOKENS = ':root{--s1:4px;--s2:8px;--s3:12px;--s4:16px;--s5:24px;--s6:32px;--s7:48px;'
    + '--r1:10px;--r2:14px;--r3:18px;'
    + '--t1:11.5px;--t2:12.5px;--t3:13.5px;--t4:15px;--t5:18px;--t6:22px;--t7:27px;--t8:30px;'
    + '--gut:12px}';

  var css = TOKENS + '.tabbar{position:fixed;bottom:0;left:0;right:0;z-index:50;display:flex;direction:rtl;background:rgba(14,22,19,.96);border-top:1px solid #22322c;padding-bottom:env(safe-area-inset-bottom);backdrop-filter:blur(8px)}'
  + '.tabbar a{flex:1;min-height:60px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;color:#8fa8a0;text-decoration:none;font-size:12px;position:relative;font-family:"Segoe UI",Tahoma,"Noto Kufi Arabic",Arial,sans-serif}'
  + '.tabbar a svg{width:24px;height:24px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}'
  + '.tabbar a.on{color:#25d366;font-weight:700}.tabbar a.on::before{content:"";position:absolute;top:0;left:22%;right:22%;height:3px;border-radius:0 0 3px 3px;background:#25d366}'
  + 'body{padding-bottom:calc(84px + env(safe-area-inset-bottom)) !important}'
  + '.mbtn{position:absolute;top:12px;right:12px;width:44px;height:44px;border-radius:12px;border:1px solid #22322c;background:#121a17;color:#e9f2ee;display:flex;align-items:center;justify-content:center;cursor:pointer;z-index:20;padding:0}'
  + '.mbtn svg,.dr svg{width:24px;height:24px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}'
  + '.dr-bg{position:fixed;inset:0;background:rgba(0,0,0,.55);opacity:0;pointer-events:none;transition:opacity .25s;z-index:90}'
  + '.dr{position:fixed;top:0;bottom:0;right:0;width:min(300px,84vw);background:#0f1714;border-left:1px solid #22322c;z-index:100;direction:rtl;'
  + 'transform:translateX(100%);transition:transform .25s ease;display:flex;flex-direction:column;padding-top:env(safe-area-inset-top);font-family:"Segoe UI",Tahoma,"Noto Kufi Arabic",Arial,sans-serif}'
  + '.dr-open .dr{transform:none}.dr-open .dr-bg{opacity:1;pointer-events:auto}'
  + '.dr-h{padding:22px 18px 16px;border-bottom:1px solid #22322c}.dr-h b{display:block;font-size:22px;color:#25d366}.dr-h small{color:#8fa8a0;font-size:12px}'
  + '.dr a{display:flex;align-items:center;gap:14px;padding:0 18px;min-height:54px;color:#e9f2ee;text-decoration:none;font-size:16px}'
  + '.dr-f{margin-top:auto;border-top:1px solid #22322c;padding:8px 0 calc(12px + env(safe-area-inset-bottom))}.dr .dr-f a{min-height:44px;font-size:14px;color:#8fa8a0}'
  + '.shf{text-align:center;padding:18px 0 4px;font-size:12px;font-family:"Segoe UI",Tahoma,Arial,sans-serif;color:#5d746c}.shf a{color:#8fa8a0;text-decoration:none;padding:10px 8px;display:inline-block}.shf span{margin:0 2px}'
  + '.dr a:active{background:#18231f}.dr a.on{color:#25d366;background:#13241c;font-weight:700}';
  /* ===== طبقة الديسكتوب والتابلت: الموبايل زي ما هو، والكروت بتتفرش على أكتر من عمود ===== */
  var RESP = '@media (min-width:768px){'
    + 'body{padding-left:24px;padding-right:24px}'
    + ':root{--gut:24px}'
    + '.wrap{max-width:880px}'
    + '}'
    + '@media (min-width:768px){'
    + '.wrap{max-width:1160px}'
    + 'h1{font-size:30px}'
    + '.sub{font-size:14.5px}'
    + '.box,.yr,.r,.pc{padding:16px}'
    + '.cgrid{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(100%,430px),1fr));align-items:stretch}'
    + '.cgrid>.box{margin-bottom:0}'
    + '.cgrid>.box:only-child{max-width:740px;margin-inline:auto}'
    + '.gh:has(+ .cgrid > .box:only-child){text-align:center}'
    + '#body:has(>.m),#body:has(>.cf){display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;align-items:start}'
    + '.wrap{max-width:1180px;margin-inline:auto}'
    + '#body>table,#body .tw{max-width:900px;margin-inline:auto}'
    + '#body>h2+table{margin-top:0}'
    + '#body:has(>.m)>*,#body:has(>.cf)>*{min-width:0;margin-bottom:0}'
    + '#body:has(>.m)>h2,#body:has(>.cf)>h2,#body:has(>.m)>h3,#body:has(>.cf)>h3,#body:has(>.m)>.empty,#body:has(>.cf)>.empty,#body:has(>.m)>.stamp,#body:has(>.cf)>.stamp,#body:has(>.m)>.warn,#body:has(>.cf)>.warn,#body:has(>.m)>.sub,#body:has(>.cf)>.sub,#body:has(>.m)>.note,#body:has(>.cf)>.note{grid-column:1/-1;text-align:center}'
    + '#body:has(>.m)>.grid,#body:has(>.cf)>.grid,#body:has(>.m)>.rec,#body:has(>.cf)>.rec{grid-column:1/-1;max-width:760px;width:100%;margin-inline:auto}'
    + '.cf{max-width:100%}'
    + '.tb{font-size:13.5px}'
    + '.tb th,.tb td{padding-top:9px;padding-bottom:9px}'
    + '.tb td.tm,.tb th.tm,.tb td.pl,.tb th.pl{max-width:none}'
    + '.tb td.rk{width:34px}'
    + '#body:has(>.yr){display:flex;flex-wrap:wrap;justify-content:center;gap:16px;align-items:stretch}'
    + '#body:has(>.yr)>.yr{flex:1 1 360px;max-width:440px;margin-bottom:0}'
    + '#ledger{display:flex;flex-wrap:wrap;justify-content:center;gap:14px;align-items:stretch}'
    + '#ledger>.r{flex:1 1 420px;max-width:620px;margin-bottom:0}'
    + '#xi{padding:18px 20px}'
    + '#xi>.line{margin-bottom:16px}'
    + '.line{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,228px),1fr));gap:12px;align-items:stretch}'
    + '.line>.lh{grid-column:1/-1;margin-bottom:2px}'
    + '.line>.pc{margin-bottom:0;height:100%}'
    + '.line>.pc:only-of-type{grid-column:1/-1;max-width:300px;justify-self:center}'
    + '.pc .pn{display:block;line-height:1.35}'
    + '.pc .pn i{display:block;margin:3px 0 0;font-size:11.5px}'
    + '.pc .sc3 b{font-size:20px}'
    + '#meta .sc3{max-width:760px;margin-inline:auto}'
    + '#bench{display:grid;grid-template-columns:1fr 1fr;gap:0 20px}'
    + '#list{display:flex;flex-wrap:wrap;justify-content:center;gap:14px;align-items:stretch}'
    + '#list>*{flex:1 1 340px;max-width:392px;min-width:0}'
    + '#list>.datebar,#list>.d,#list>.lg,#list>.gh,#list>h3,#list>.stamp,#list>.empty,#list>.notice,#list>#note{flex:0 0 100%;max-width:none}'
    + '#body:has(>.box){display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,430px),1fr));gap:16px;align-items:start}'
    + '#body:has(>.box)>*:not(.box){grid-column:1/-1}'
    + '#body:has(>.box)>.box{margin-bottom:0}'
    + '#xgcards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:12px}'
    + '.tabbar{left:50%;right:auto;transform:translateX(-50%);bottom:14px;width:min(760px,calc(100vw - 40px));border:1px solid #22322c;border-radius:16px;overflow:hidden;box-shadow:0 10px 30px rgba(0,0,0,.35)}'
    + '.tabbar a{white-space:nowrap;font-size:12.5px;min-height:56px}'
    + '.wrap{padding-bottom:28px}'
    + 'body{padding-bottom:132px !important}'
    + '}'
    + '@media (min-width:1400px){'
    + '.wrap{max-width:1360px}'
    + '#body:has(>.m),#body:has(>.cf){grid-template-columns:repeat(3,minmax(0,1fr))}'
    + 'h1{font-size:34px}'
    + '}'
    + '@media (min-width:1100px){.tabbar{display:none!important}body{padding-bottom:24px!important}}'
    + '@media (min-width:1700px){.wrap{max-width:1560px}}';
  css += RESP;
  css += '.tl{color:#25d366 !important;text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:4px;display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:0 6px;max-width:100%;box-sizing:border-box}.tl:active{background:#18231f;border-radius:8px}';
  var st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
  var here = location.pathname.replace(/\/$/, "") || "/";
  var FOOT = [{href:"/privacy",label:"الخصوصية"},{href:"/terms",label:"الشروط"},{href:"/contact",label:"تواصل معانا"}];
  var items = MENU.map(function(m){
    return '<a href="'+m.href+'"'+(m.href===here?' class="on"':'')+'>'+m.icon+'<span>'+m.label+'</span></a>';
  }).join("");
  var wrap = document.createElement("div");
  wrap.innerHTML = '<div class="dr-bg"></div><aside class="dr" aria-label="القايمة"><div class="dr-h"><b>الشبكة</b><small>EL SHABKA</small></div>'+items+'<div class="dr-f">'+FOOT.map(function(l){return '<a href="'+l.href+'">'+l.label+'</a>';}).join("")+'</div></aside>';
  document.body.appendChild(wrap);
  var ft = document.createElement("footer"); ft.className = "shf";
  ft.innerHTML = FOOT.map(function(l){return '<a href="'+l.href+'">'+l.label+'</a>';}).join("<span>·</span>");
  document.body.appendChild(ft);
  var tb = document.createElement("nav"); tb.className = "tabbar"; tb.setAttribute("aria-label","التنقل");
  tb.innerHTML = TABS.map(function(t){
    var on = t.href === here;
    return '<a href="'+t.href+'"'+(on?' class="on" aria-current="page"':'')+'>'+t.icon+'<span>'+t.label+'</span></a>';
  }).join("");
  document.body.appendChild(tb);
  var btn = document.createElement("button");
  btn.className = "mbtn"; btn.setAttribute("aria-label","القايمة");
  btn.innerHTML = '<svg viewBox="0 0 24 24"><path d="M4 7h16M4 12h16M4 17h16"/></svg>';
  var host = document.querySelector("header") || document.body;
  host.style.position = "relative"; host.insertBefore(btn, host.firstChild);
  function set(o){ document.body.classList.toggle("dr-open", o); }
  btn.onclick = function(){ set(true); };
  if(location.hash === "#menu") set(true);
  wrap.firstChild.onclick = function(){ set(false); };
  document.addEventListener("keydown", function(e){ if(e.key==="Escape") set(false); });
  wrap.querySelectorAll("a").forEach(function(a){ a.addEventListener("click", function(){ set(false); }); });
})();

/* رقم واحد في الصفحة: الأرقام اللاتينية بس، حتى لو النص اللي جاي من البيانات بالهندي */
(function(){
  var AR = /[\u0660-\u0669\u06F0-\u06F9\u066A]/;
  function fix(t){
    return t.replace(/[\u0660-\u0669]/g, function(d){ return String(d.charCodeAt(0) - 0x0660); })
            .replace(/[\u06F0-\u06F9]/g, function(d){ return String(d.charCodeAt(0) - 0x06F0); })
            .replace(/\u066A/g, "%");
  }
  function walk(n){
    if(n.nodeType === 3){ if(AR.test(n.nodeValue)) n.nodeValue = fix(n.nodeValue); return; }
    if(n.nodeType !== 1 || n.tagName === "SCRIPT" || n.tagName === "STYLE") return;
    for(var c = n.firstChild; c; c = c.nextSibling) walk(c);
  }
  var busy = false;
  function run(){ if(busy) return; busy = true; walk(document.body); busy = false; }
  run();
  new MutationObserver(function(ms){
    ms.forEach(function(m){
      if(m.type === "characterData") walk(m.target);
      m.addedNodes && m.addedNodes.forEach(walk);
    });
  }).observe(document.body, {childList:true, subtree:true, characterData:true});
})();
