/* القايمة الجانبية (Drawer). عشان تضيف صفحة جديدة: ضيف سطر في MENU بس. */
(function(){
  var MENU = [
    {href:"/simulation", label:"محاكاة الموسم",
     icon:'<svg viewBox="0 0 24 24"><path d="M3 17l5-5 4 4 8-9"/><path d="M15 7h5v5"/></svg>'}
    // ضيف هنا: {href:"/xxx", label:"الاسم", icon:'<svg viewBox="0 0 24 24">...</svg>'},
  ];
  var css = '.mbtn{position:absolute;top:12px;right:12px;width:44px;height:44px;border-radius:12px;border:1px solid #22322c;background:#121a17;color:#e9f2ee;display:flex;align-items:center;justify-content:center;cursor:pointer;z-index:20;padding:0}'
  + '.mbtn svg,.dr svg{width:24px;height:24px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}'
  + '.dr-bg{position:fixed;inset:0;background:rgba(0,0,0,.55);opacity:0;pointer-events:none;transition:opacity .25s;z-index:90}'
  + '.dr{position:fixed;top:0;bottom:0;right:0;width:min(300px,84vw);background:#0f1714;border-left:1px solid #22322c;z-index:100;direction:rtl;'
  + 'transform:translateX(100%);transition:transform .25s ease;display:flex;flex-direction:column;padding-top:env(safe-area-inset-top);font-family:"Segoe UI",Tahoma,"Noto Kufi Arabic",Arial,sans-serif}'
  + '.dr-open .dr{transform:none}.dr-open .dr-bg{opacity:1;pointer-events:auto}'
  + '.dr-h{padding:22px 18px 16px;border-bottom:1px solid #22322c}.dr-h b{display:block;font-size:22px;color:#25d366}.dr-h small{color:#8fa8a0;font-size:12px}'
  + '.dr a{display:flex;align-items:center;gap:14px;padding:0 18px;min-height:54px;color:#e9f2ee;text-decoration:none;font-size:16px}'
  + '.dr a:active{background:#18231f}.dr a.on{color:#25d366;background:#13241c;font-weight:700}';
  var st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
  var here = location.pathname.replace(/\/$/, "") || "/";
  var items = MENU.map(function(m){
    return '<a href="'+m.href+'"'+(m.href===here?' class="on"':'')+'>'+m.icon+'<span>'+m.label+'</span></a>';
  }).join("");
  var wrap = document.createElement("div");
  wrap.innerHTML = '<div class="dr-bg"></div><aside class="dr" aria-label="القايمة"><div class="dr-h"><b>الشبكة</b><small>EL SHABKA</small></div>'+items+'</aside>';
  document.body.appendChild(wrap);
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
