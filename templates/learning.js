// Injected only by the localhost server. No personal records in the HTML payload.
if (LIVE && !DATA.share_mode) openLearning = (function () {
  const nav = document.getElementById("main-nav");
  nav.insertAdjacentHTML("beforeend", '<button type="button" class="nav-tab" data-view="venue">期刊格式</button>');
  nav.insertAdjacentHTML("beforeend", '<button type="button" class="nav-tab" data-view="learning">写作经验</button>');
  const area = document.createElement("section");
  area.id = "view-learning";
  area.className = "view-pane";
  document.getElementById("view-files").after(area);
  const labels = {candidate:"待确认", learned:"自动沿用", observed:"文风参考", project:"本项目采用", personal:"跨项目沿用", retired:"已停用"};
  const kinds = ["格式","文风","文字表达","论证","图件","表格","引文","其他"];
  const options = values => values.map(v => '<option>'+esc(v)+'</option>').join("");
  const localDate = t => t ? new Date(t).toLocaleDateString("zh-CN") : "";
  const css = document.createElement("style");
  css.textContent = [
    ".vg-note{padding:17px 22px;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.vg-note:last-child{border:0}.vg-source{color:var(--accent);text-decoration:underline;text-underline-offset:3px;overflow-wrap:anywhere}.vg-rules small{overflow-wrap:anywhere;min-width:0}.vg-rules .vg-note small{line-height:1.8}@media(max-width:800px){.vg-note{padding:12px}.vg-notes .vg-rules{max-height:none}}",
    "#view-venue{overflow:auto;background:var(--bg-app);color:var(--ink)}#view-venue [hidden]{display:none!important}#vg-version{margin:6px 0 0;color:var(--ink-3);font-size:13px}#vg-groups{margin:18px 0}#vg-find{width:175px;font-size:13px}",
    ".vg-spread{display:grid;grid-template-columns:1.17fr 1fr;gap:30px;align-items:start}.vg-rules{background:white;border:1px solid var(--line);border-radius:6px;overflow:hidden}",
    ".vg-rules button{display:block;width:100%;border:0;border-bottom:1px solid var(--line);background:white;text-align:left;padding:17px 22px;font:inherit;color:inherit;cursor:pointer}.vg-rules button:last-child{border:0}.vg-rules button:hover{background:var(--bg-subtle)}.vg-rules button[aria-pressed=true]{box-shadow:inset 3px 0 var(--accent);background:var(--accent-soft)}.vg-rules strong{font-size:15px}.vg-text{display:block;margin-top:7px;line-height:1.8;font-size:14px;overflow-wrap:anywhere}",
    ".vg-pdf{position:sticky;top:12px;text-align:center;font-size:13px}.vg-pdf [data-page]{border:1px solid var(--line);background:white;font:inherit;cursor:pointer;padding:4px 10px;border-radius:4px;color:inherit}.vg-pdf [aria-pressed=true]{background:var(--accent);color:white}.vg-pdf .vf-image button{background:white;border:1px solid var(--line);margin:10px auto 2px;display:block;width:min(100%,48vh);cursor:zoom-in;padding:0;box-shadow:0 4px 12px #1e3a5f0d}",
    "@media(max-width:800px){.vg-spread{grid-template-columns:1fr;gap:12px}.vg-pdf{position:static}.vg-rules button{padding:12px}.vg-rules{max-height:42vh;overflow:auto}}",
    "#lr-venue{margin-top:18px}.vf-header{border-left:4px solid var(--accent);padding-left:16px}.vf-header h2{font-size:20px;display:inline;margin-right:12px}.vf-header div{display:inline}.vf-header small{display:block;margin-top:3px}",
    ".vf-filters{margin:16px 0;gap:6px}.vf-filters small{margin-left:auto}#lr-venue button{font:inherit;border:1px solid var(--line);border-radius:5px;color:var(--ink);background:white;padding:5px 10px;cursor:pointer;font-size:13px}",
    "#lr-venue button:hover,#lr-venue button[aria-pressed=true]{border-color:var(--accent);background:var(--accent-soft);color:var(--accent)}#lr-venue .vf-filters button[aria-pressed=true]{color:white;background:var(--accent)}",
    ".vf-body{display:grid;grid-template-columns:minmax(265px,30%) minmax(0,1fr);gap:16px;align-items:start}.vf-items{position:sticky;top:10px;max-height:66vh;overflow:auto;scrollbar-width:thin;padding-right:4px}",
    "#lr-venue .vf-items button{display:flex;align-items:center;gap:10px;text-align:left;width:100%;padding:12px;margin-bottom:5px}.vf-tag{font-size:12px;padding:1px 7px;white-space:nowrap;border-radius:4px}",
    ".vf-0{background:#fff0e9;color:#993a19}.vf-1,.vf-warning{background:#fff5d9;color:#775005}.vf-2{background:#e7f6ef;color:#166047}.vf-3{background:#edf1f6;color:#48586a}.vf-warning{padding:10px}",
    ".vf-active h3{font-size:19px}.vf-active b{font-size:13px}.vf-active>div+div{margin-top:15px}.vf-active p{margin:4px 0 0;line-height:1.75;font-size:14px}.vf-result{padding:12px 15px;border-radius:5px}.vf-pages{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr));gap:12px}",
    ".vf-pages .lr-flex{gap:5px;font-size:13px;font-weight:600}#lr-venue [data-page]{font-size:12px;padding:3px 6px}#lr-venue .vf-image button{padding:4px;width:100%;margin-top:8px;cursor:zoom-in;min-height:80px}#lr-venue .vf-image button:disabled{cursor:default}.vf-image img{width:100%;display:block}",
    "#vf-zoom{max-width:96vw;width:1120px;padding:12px;border:none;border-radius:6px}#vf-zoom::backdrop{background:#15233599}#vf-zoom>div+div{overflow:auto;max-height:80vh;margin-top:6px}#vf-zoom img{width:100%;display:block;cursor:zoom-in}#vf-zoom img.actual{width:auto;max-width:none;cursor:zoom-out}",
    "@media(max-width:800px){.vf-body{grid-template-columns:minmax(0,1fr)}.vf-items{max-height:165px;position:relative;top:auto}.vf-filters small{margin:0}.vf-pages{grid-template-columns:1fr}}",
    "#view-learning [hidden]{display:none!important}",
    "#view-learning{overflow:auto;background:var(--bg-app);color:var(--ink)}",
    ".lr-wrap{width:min(1120px,94%);margin:0 auto;padding:28px 0 60px;height:max-content}",
    ".lr-wrap h2{font-size:23px;letter-spacing:.03em;margin:0}.lr-wrap h3{margin:0;font-size:15px}",
    ".lr-wrap small,.lr-sub{color:var(--ink-3);font-size:12px}.lr-sub{margin:3px 0 0}",
    ".lr-flex{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.lr-between{justify-content:space-between}",
    ".lr-bar{margin:22px 0 18px;gap:1px;border-bottom:1px solid var(--line-strong)}",
    ".lr-bar button{padding:10px 14px;background:none;border:0;color:var(--ink-3);cursor:pointer;font:inherit}",
    ".lr-bar button[aria-pressed=true]{color:var(--accent);box-shadow:inset 0 -3px var(--accent);font-weight:600}",
    ".lr-grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:16px}",
    ".lr-card{background:white;border:1px solid var(--line);border-radius:7px;padding:18px;min-width:0;overflow-wrap:anywhere}",
    ".lr-card p{margin:10px 0;white-space:pre-wrap}.lr-card details{border-top:1px solid var(--line);margin-top:14px;padding-top:10px;font-size:13px}",
    ".lr-card summary{cursor:pointer;color:var(--accent)}.lr-card ol{border-left:2px solid var(--line);padding-left:22px}",
    ".lr-tag{font-size:12px;padding:2px 8px;border-radius:4px;background:var(--accent-soft);color:var(--accent)}",
    ".lr-tag.candidate,.lr-tag.observed{color:var(--amber);background:var(--amber-bg)}.lr-tag.personal,.lr-tag.learned{background:var(--ins-bg);color:var(--ins-ink)}",
    ".lr-memory{padding:14px 18px;background:white;border:1px solid var(--line);border-radius:7px;margin:14px 0}.lr-memory label{font-weight:600}.lr-memory p{margin:6px 0 0}.lr-memory input{accent-color:var(--accent)}",
    ".lr-tag.retired{background:var(--bg-subtle);color:var(--ink-3)}.lr-track{height:5px;background:var(--bg-subtle);margin-top:6px}",
    ".lr-track div{height:100%;background:#487c89}.lr-item{padding:10px 0 5px;border-top:1px solid var(--line);margin-top:10px;font-size:13px}",
    ".lr-wrap select,.lr-wrap input,#lr-edit textarea,#lr-edit select{font:inherit;border:1px solid var(--line-strong);border-radius:5px;background:white;padding:6px 10px}",
    "#lr-edit{width:min(520px,94vw);padding:24px;border:1px solid var(--line);border-radius:9px}#lr-edit::backdrop{background:#18263855}",
    "#lr-edit label{display:block;margin:12px 0;font-size:13px}#lr-edit textarea{width:100%;resize:vertical;margin-top:4px}",
    "#lr-edit select{margin-left:8px}#lr-error{color:var(--del-ink)}.lr-empty{grid-column:1/-1;padding:42px;text-align:center;border:1px dashed var(--line-strong)}",
    "@media(max-width:1150px){.nav-tab{padding:0 6px;white-space:nowrap}.topbar-nav{overflow-x:auto;overflow-y:hidden;flex-shrink:1}.topbar-brand{min-width:0}}",
    "@media(max-width:800px){.lr-grid{grid-template-columns:1fr}.lr-bar button{padding:8px}}"
  ].join("\n");
  document.head.append(css);
  area.innerHTML = '<div class="lr-wrap"><div class="lr-flex lr-between"><div><h2>写作经验</h2>'+
    '<p class="lr-sub">在这里查看写作时可用的要求，随时调整或停用。</p></div>'+
    '<div class="lr-flex"><button class="btn-ghost" data-study="profile">参考文献学习</button><button class="btn-ghost" id="lr-atlas">本刊图鉴与样刊库</button><button class="btn-ghost" data-study="feedback">反馈变化</button><button class="btn-ghost" id="lr-reload">刷新</button><button class="btn-primary" id="lr-add">＋ 整理聊天要求</button></div></div>'+
    '<div class="lr-memory" id="lr-memory"><div class="lr-flex lr-between"><div class="lr-flex">'+
    '<label><input type="checkbox" id="lr-capture" disabled> 让写作 Skill 整理本项目反馈</label>'+
    '<label><input type="checkbox" id="lr-adaptive" disabled> 自动沿用</label></div><strong id="lr-count"></strong></div>'+
    '<p class="lr-sub" id="lr-description"></p></div>'+
    '<div class="lr-bar lr-flex" id="lr-tabs"></div><div class="lr-flex"><input id="lr-search" type="search" placeholder="查找规则或来源" aria-label="查找规则或来源">'+
    '<select id="lr-kind" aria-label="经验分类">'+options(["全部分类"].concat(kinds))+'</select>'+
    '<select id="lr-status" aria-label="采用范围">'+options(["全部状态"].concat(Object.values(labels)))+'</select><small id="lr-hint" role="status"></small></div>'+
    '<div class="lr-grid" id="lr-list"></div></div>';
  const edit = document.createElement("dialog");
  edit.id = "lr-edit";
  edit.innerHTML = '<form><h3>整理一条写作要求</h3><small id="lr-origin"></small>'+
    '<label>分类<select id="lr-cat">'+options(kinds)+'</select></label>'+
    '<label>具体要求<textarea id="lr-text" required rows="4" maxlength="1200" placeholder="用一句话写清楚希望保留或改变什么"></textarea></label>'+
    '<label>什么时候用，什么情况下例外<textarea id="lr-context" required rows="3" maxlength="500"></textarea></label>'+
    '<label>使用范围<select id="lr-mode">'+Object.entries(labels).map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join("")+'</select></label>'+
    '<p class="lr-sub">跨项目沿用会把要求和适用条件提供给本机其他项目。请勿包含稿件原文或身份信息。</p>'+
    '<p id="lr-error" role="alert"></p><div class="lr-flex"><button class="btn-primary">保存</button><button type="button" class="btn-ghost" id="lr-close">取消</button></div></form>';
  document.body.append(edit);
  const el = name => document.getElementById("lr-"+name);
  let mode = location.hash==="#venue-compare"?4:0, data = {cards:[], notes:[], sections:[]}, editing;
  const statuses = ["有差异","待核对","已核对","按条件"];
  let filter = "", selected = 0;
  const venue = document.createElement("div");
  venue.id="lr-venue";
  el("list").after(venue);
  const zoom=document.createElement("dialog");
  zoom.id="vf-zoom";
  zoom.innerHTML='<div class="lr-flex lr-between"><strong></strong><button class="btn-ghost">关闭</button></div><div><img alt="放大原页"></div>';
  document.body.append(zoom);
  zoom.querySelector("button").onclick=()=>zoom.close();
  zoom.querySelector("img").onclick=e=>e.target.classList.toggle("actual");
  const previewUrls=new Set();
  function clearPreview(){
    zoom.close();
    previewUrls.forEach(url=>URL.revokeObjectURL(url));
    previewUrls.clear();
  }
  async function displayPage(box,role,num,source=data.venueFormat,index=selected){
    const band=source.rows[index].bands[role+num];
    const file=source.files[role];
    const target=box.querySelector(".vf-image");
    const frame=document.createElement("button");
    frame.type="button";
    frame.textContent="原页加载中…";
    frame.disabled=true;
    target.replaceChildren(frame);
    box.querySelectorAll("[data-page]").forEach(btn=>btn.setAttribute("aria-pressed", Number(btn.dataset.page)===num));
    try {
      if(!file?.ok) throw Error();
      const result=await fetch("/api/venue-page/"+role+"/"+file.sha+"/"+num,{headers:{"X-SPV-Token":LIVE.csrf_token}});
      if(!result.ok) throw Error();
      const blob=await result.blob();
      if(!frame.isConnected) return;
      const url=URL.createObjectURL(blob);
      previewUrls.add(url);
      const img=new Image();
      img.alt=(role==="guide"?"期刊文件":"核对稿")+" · 第 "+num+" 页";
      img.onerror=()=>{frame.textContent="无法显示原页";frame.disabled=true};
      if(band){
        frame.style.position="relative";
        const mark=document.createElement("span");
        mark.style.cssText="position:absolute;inset:0;pointer-events:none;border-block:2px solid #bc6700;background:#ffbf132b";
        mark.style.top=band[0]+"%";
        mark.style.bottom=(100-band[1])+"%";
        frame.style.padding="0";
        frame.replaceChildren(img,mark);
      }else frame.replaceChildren(img);
      img.src=url;
      frame.title="点击放大 "+img.alt;
      frame.disabled=false;
      frame.onclick=()=>{
        zoom.querySelector("strong").textContent=img.alt+"　·　点图切换原尺寸";
        const full=zoom.querySelector("img");
        full.classList.remove("actual");
        full.onload=()=>full.parentElement.scrollTo(0,band?Math.max(0,full.height*(band[0]+band[1])/200-full.parentElement.clientHeight/2):0);
        full.src=url;
        zoom.showModal();
        full.parentElement.scrollTo(0,0);
      };
    } catch(_){
      frame.textContent=file?.ok?"未缓存此页，请核对原文件或刷新。":"未找到对应版本的文件。";
    }
  }
  // The journal guide can be read before the project contains any manuscript.
  const guidePane=document.createElement("section");
  guidePane.id="view-venue";
  guidePane.className="view-pane";
  area.before(guidePane);
  guidePane.innerHTML='<div class="lr-wrap"><div class="lr-flex lr-between"><h2 id="vg-title">期刊格式</h2>'+
    '<div class="lr-flex"><input type="search" id="vg-find" placeholder="查找期刊要求" aria-label="查找期刊要求">'+
    '<button class="btn-ghost" id="vg-compare" hidden>对照稿件 →</button></div></div>'+
    '<p id="vg-version"></p><div class="lr-bar lr-flex" id="vg-groups"></div><div id="vg-content"></div></div>';
  const vg = key=>guidePane.querySelector("#vg-"+key);
  let guide, group="", currentRule=0;
  function sourceLabel(r){
    if(r.url){
      const link=document.createElement("a");
      link.className="vg-source";
      link.href=r.url;
      link.target="_blank";
      link.rel="noopener noreferrer";
      link.textContent=r.ref+" ↗";
      return link.outerHTML;
    }
    if(!r.guide.length) return esc(r.ref);
    const pages=[...r.guide].sort((a,b)=>a-b).join("、");
    const detail=r.ref.includes("·")?" · "+r.ref.split("·").slice(1).join("·").trim():"";
    return esc("第 "+pages+" 页"+detail);
  }
  function showGuide(){
    clearPreview();
    const term=vg("find").value.trim().toLowerCase();
    const groups=[...new Set(guide.rows.map(r=>r.group))];
    if(!groups.includes(group)) group=groups[0];
    vg("groups").innerHTML=groups.map((name,i)=>'<button data-section="'+i+'" aria-pressed="'+(!term&&name===group)+'">'+esc(name)+'</button>').join("");
    vg("groups").onclick=e=>{
      if(e.target.dataset.section==null) return;
      group=groups[Number(e.target.dataset.section)];
      vg("find").value="";
      currentRule=-1;
      showGuide();
    };
    const items=guide.rows.map((r,i)=>({r,i})).filter(({r})=>term?
      [r.group,r.item,r.rule,r.ref].join(" ").toLowerCase().includes(term):r.group===group);
    if(!items.some(({i})=>i===currentRule)) currentRule=items[0]?.i;
    if(!items.length){
      vg("content").innerHTML='<p class="lr-empty">没找到相关要求。清空搜索可查看全部栏目。</p>';
      return;
    }
    const file=guide.files.guide;
    const withPage=file?.ok && items.some(({r})=>r.guide.length);
    if(withPage&&!guide.rows[currentRule].guide.length) currentRule=items.find(({r})=>r.guide.length).i;
    vg("content").innerHTML='<div class="'+(withPage?"vg-spread":"vg-notes")+'"><div class="vg-rules">'+items.map(({r,i})=>{
      const body='<span class="lr-flex lr-between"><strong>'+esc(r.item)+'</strong><small>'+sourceLabel(r)+'</small></span>'+
        '<span class="vg-text">'+esc(r.rule)+'</span>';
      return withPage&&r.guide.length?'<button data-rule="'+i+'" aria-pressed="'+(currentRule===i)+'">'+body+'</button>':
        '<div class="vg-note">'+body+'</div>';
    }).join("")+'</div>'+
      (withPage?'<aside class="vg-pdf"></aside>':"")+'</div>';
    showGuidePage();
  }
  function showGuidePage(){
    const panel=guidePane.querySelector(".vg-pdf");
    if(!panel) return;
    const pages=guide.rows[currentRule].guide;
    panel.innerHTML='<div class="lr-flex lr-between"><strong>期刊原页</strong><div class="lr-flex">'+
      pages.map(n=>'<button data-page="'+n+'">第 '+n+' 页</button>').join("")+'</div></div>'+
      (pages.length?'<div class="vf-image"></div><small>点图放大</small>':'<small>此条未标页码</small>');
    if(pages.length) displayPage(panel,"guide",pages[0],guide,currentRule);
  }
  vg("content").onclick=e=>{
    const btn=e.target.closest("button");
    if(!btn) return;
    if(btn.dataset.rule!=null){
      currentRule=Number(btn.dataset.rule);
      guidePane.querySelectorAll("[data-rule]").forEach(b=>b.setAttribute("aria-pressed",b===btn));
      clearPreview();
      showGuidePage();
      if(window.innerWidth<=800) guidePane.querySelector(".vg-pdf")?.scrollIntoView({block:"nearest"});
    } else if(btn.dataset.page){
      displayPage(guidePane.querySelector(".vg-pdf"),"guide",Number(btn.dataset.page),guide,currentRule);
    }
  };
  vg("find").oninput=()=>{if(guide?.rows?.length)showGuide()};
  vg("compare").onclick=()=>{
    mode=4;
    selected=currentRule;
    filter="";
    el("search").value="";
    area.scrollTop=0;
    switchView("learning");
  };
  openVenue=async()=>{
    history.replaceState(null,"","#venue");
    try {
      const res=await fetch("/api/venue",{cache:"no-store"});
      if(!res.ok) throw Error();
      guide=await res.json();
    }catch(_){guide={error:"期刊格式读取失败，请重新打开。"}}
    if(state.view!=="venue") return;
    vg("compare").hidden=!guide?.comparison;
    vg("find").hidden=!guide?.rows?.length;
    vg("title").textContent=guide?.title||DATA.venue||"期刊格式";
    if(!guide?.rows?.length){
      vg("version").textContent="";
      vg("groups").replaceChildren();
      vg("content").innerHTML='<p class="lr-empty">'+esc(guide?.error||"还没有期刊格式记录。可让写作助手查阅期刊官网的投稿须知，或整理已有的指南、模板和样刊。")+'</p>';
      return;
    }
    vg("version").textContent=guide.version+"　·　"+guide.scope+
      (guide.warnings.length?"　指南文件有变化或缺失，请复核来源。":"");
    showGuide();
  };
  function renderVenue(match){
    const v=data.venueFormat;
    el("hint").textContent="";
    if(!v || v.error){
      venue.innerHTML='<p class="lr-empty">'+esc(v?.error||"尚未建立期刊格式对照。可请写作助手根据期刊文件和当前导出稿整理 VENUE-FORMAT.md。")+'</p>';
      return;
    }
    const stale=v.warnings.length>0;
    const entries=v.rows.map((row,i)=>({row,i})).filter(({row})=>row.status&&match([row.item,row.rule,row.ref,row.action,row.result,row.status]));
    const list=entries.filter(({row})=>!filter||row.status===filter);
    if(!list.some(e=>e.i===selected)) selected=list[0]?.i;
    const tag=row=>'<span class="vf-tag vf-'+statuses.indexOf(row.status)+'">'+esc(row.status)+'</span>';
    const r=v.rows[selected];
    const source=role=>{
      const pages=r[role];
      if(!pages.length) return "";
      return '<section data-role="'+role+'"><div class="lr-flex">'+(role==="guide"?"期刊原页":"成品原页")+
        pages.map(n=>'<button data-page="'+n+'">第 '+n+' 页</button>').join("")+'</div><div class="vf-image"></div></section>';
    };
    venue.innerHTML='<div class="vf-header"><h2>'+esc(v.title)+'</h2><div>'+esc(v.version)+'</div><small>'+esc(v.scope)+'</small></div>'+
      (stale?'<p class="vf-warning" role="alert">'+esc(v.warnings.join("，"))+'。以下仅为旧版记录，请重新核对。</p>':"")+
      '<div class="lr-flex vf-filters">'+[""].concat(statuses).map(s=>'<button data-filter="'+s+'" aria-pressed="'+(s===filter)+'">'+
        (s||"全部")+' '+entries.filter(({row})=>!s||s===row.status).length+'</button>').join("")+
        '<small>'+(stale?"历史对照":"核对稿")+'　'+esc(v.edition)+'</small></div>'+
      (r?'<div class="vf-body"><div class="vf-items">'+list.map(({row,i})=>'<button data-index="'+i+'" aria-pressed="'+(i===selected)+'">'+
        tag(row)+esc(row.item)+'</button>').join("")+'</div><article class="lr-card vf-active">'+
        '<div class="lr-flex lr-between"><h3>'+esc(r.item)+'</h3>'+tag(r)+'</div>'+
        '<div class="vf-rule"><b>格式依据</b>　<small>'+sourceLabel(r)+'</small><p>'+esc(r.rule)+'</p></div>'+
        '<div class="vf-action"><b>写作与排版时</b><p>'+esc(r.action)+'</p></div>'+
        '<div class="vf-result vf-'+statuses.indexOf(r.status)+'"><b>'+(stale?"旧稿记录":"成品核对")+'</b><p>'+esc(r.result)+'</p></div>'+
        (r.guide.length||r.proof.length?'<div class="vf-pages">'+source("guide")+source("proof")+'</div><small>点图放大查看原页。</small>':"")+
        '<details><summary>查看文件与版本依据</summary><p>页面展示上次核对记录。刷新时校验文件内容和当前主稿，不会重新判断全文格式。</p>'+
        Object.values(v.files).map(f=>'<p>'+esc(f.name)+'<br><small>'+(f.ok?"指纹一致":"待复核")+' · SHA-256 '+esc(f.sha)+'</small></p>').join("")+'</details></article></div>':
        '<p class="lr-empty">没有符合筛选的核对项。</p>');
    venue.querySelectorAll("[data-role]").forEach(box=>displayPage(box,box.dataset.role,r[box.dataset.role][0]));
    const chosen=venue.querySelector("[data-index][aria-pressed=true]");
    if(chosen){
      const parent=chosen.parentElement;
      parent.scrollTop=chosen.offsetTop-parent.clientHeight/2;
    }
  }
  venue.onclick=e=>{
    const btn=e.target.closest("button");
    if(!btn) return;
    if(btn.dataset.page){
      const box=btn.closest("[data-role]");
      displayPage(box,box.dataset.role,Number(btn.dataset.page));
    }else if(btn.dataset.filter!=null || btn.dataset.index!=null){
      if(btn.dataset.filter!=null) filter=btn.dataset.filter;
      else selected=Number(btn.dataset.index);
      render();
      venue.querySelector(btn.dataset.filter!=null?'[data-filter][aria-pressed=true]':'[data-index][aria-pressed=true]')?.focus({preventScroll:true});
    }
  };
  function classify(text) {
    const hits = [/字号|行距|页码|缩进|排版|字体/,/文风|AI味|简洁|冗余/,/术语|措辞|翻译|用词/,/因果|转折|逻辑|证据|推断/,/图|坐标|刻度|图例/,/表头|表注|表格|三线表/,/引文|引用|文献/];
    return kinds[hits.findIndex(re=>re.test(text))] || "其他";
  }
  function show(row) {
    editing = row;
    el("origin").textContent = row.source;
    el("cat").value = row.category || classify(row.rule);
    el("text").value = row.rule;
    el("context").value = row.context || "";
    el("mode").value = row.status==="learned" ? "project" : row.status || "candidate";
    el("error").textContent = "";
    edit.showModal();
  }
  function render() {
    el("capture").checked=!!data.capture;
    el("capture").disabled=false;
    el("adaptive").disabled=false;
    el("adaptive").checked=!!data.adaptive;
    const count=states=>data.cards.filter(c=>states.includes(c.status)).length;
    el("count").textContent=count(["project","personal","learned"])+" 条生效要求　·　"+count(["observed"])+" 条文风参考";
    el("description").textContent=(data.adaptive?
      "明确纠正直接用于本项目。审阅后保留的表达只作写法参考，不据此认定科学结论。":
      data.capture?"新反馈只记为待确认建议。":"已暂停新增反馈。")+
      " 已有要求可单独调整或停用。不会后台读取聊天。";
    const tabs = ["我的要求","从批注整理","版面依据","样刊统计"];
    if(data.venueFormat?.comparison) tabs.push("稿件对照");
    else if(mode===4) mode=0;
    const sets = [data.cards,state.comments,data.notes,data.sections,data.venueFormat?.rows?.filter(r=>r.status)||[]];
    el("tabs").innerHTML = tabs.map((v,i)=>'<button aria-pressed="'+(mode===i)+'" data-lr-tab="'+i+'">'+v+' · '+sets[i].length+'</button>').join("");
    el("kind").hidden = el("status").hidden = mode!==0;
    const match = v=>String(v).toLowerCase().includes(el("search").value.trim().toLowerCase());
    if(state.view==="learning") clearPreview();
    venue.hidden=mode!==4;
    el("memory").hidden=el("add").hidden=el("list").hidden=mode===4;
    el("search").placeholder=mode===4?"查找表注、图号、摘要等":"查找规则或来源";
    if(mode===4) return renderVenue(match);
    let html = [], hint = "";
    if (mode===0) {
      hint = data.cards.filter(c=>c.status==="candidate").length+" 条待确认";
      data.cards.forEach((c,i)=>{
        if (el("kind").selectedIndex && c.category!==el("kind").value) return;
        if (el("status").selectedIndex && labels[c.status]!==el("status").value) return;
        if (!match([c.category,c.rule,c.context,c.source])) return;
        const changes = c.history.concat(c);
        html.push('<div class="lr-flex lr-between"><span class="lr-tag '+esc(c.status)+'">'+esc(labels[c.status])+'</span><small>'+esc(c.category)+' · '+localDate(c.updated)+'</small></div>'+
          '<p><strong>'+esc(c.rule)+'</strong></p><p class="lr-sub">'+esc(c.context)+'</p><div class="lr-flex lr-between"><small>'+esc(c.source)+'</small>'+
          (c.external?"":'<button class="btn-ghost" data-lr-edit="'+i+'">调整要求</button>')+'</div>'+
          (c.history.length?'<details><summary>查看变化 · '+changes.length+' 次记录</summary><ol>'+changes.map(r=>'<li>'+localDate(r.updated)+' · '+esc(labels[r.status])+' · '+esc(r.category)+'<p>'+esc(r.rule)+'</p><small>'+esc(r.context)+'</small></li>').join("")+'</ol></details>':""));
      });
    } else if (mode===1) {
      hint = "只列已保存批注。整理经验不会处理原批注。";
      state.comments.forEach((c,i)=>{
        if (!match([c.body,c.section_heading,c.file])) return;
        html.push('<div class="lr-flex lr-between"><span class="lr-tag">'+classify(c.body)+'</span><small>'+esc(c.section_heading || c.file)+'</small></div><p>'+esc(c.body)+'</p><button class="btn-ghost" data-lr-comment="'+i+'">提炼为要求</button>');
      });
    } else if (mode===2) {
      hint = "项目学习档案中已整理的观察。样刊惯例与投稿要求需分别判断。";
      data.notes.forEach(n=>{
        if (match(n)) html.push('<h3>'+esc(n[0])+'</h3><p>'+esc(n[2])+'</p><p class="lr-sub">适用条件　'+esc(n[3])+'</p><div class="lr-item">交付检查　'+esc(n[4])+'</div><small>'+esc(n[1])+'</small>');
      });
    } else {
      hint = "按英文词与汉字合计显示各来源占比。取自项目缓存，未实时核对原文。";
      data.sections.forEach(s=>{
        if (!match([s.name,s.samples.map(t=>t.name)])) return;
        const used = s.samples.filter(t=>!t.reason).length;
        html.push('<div class="lr-flex lr-between"><h3>'+esc(s.name)+'</h3><span class="lr-tag '+(used<=1?"candidate":"")+'">'+used+'/'+s.samples.length+' 篇'+(used===1?" · 单篇参考":"")+'</span></div>'+
          (!s.extractor?'<small>旧缓存，需重新提取</small>':"")+s.samples.map(t=>{
            const pct = Math.max(0,Math.min(100,Number(t.share)||0));
            const reason = /^combined /.test(t.reason) ? "合章单独统计" : /^no section matching/.test(t.reason) ? "未匹配指定章节" : t.reason;
            return '<div class="lr-item">'+esc(t.name)+'<br><small>'+esc((t.headings||[]).join(" · "))+" "+
              (t.reason?'未纳入 · '+esc(reason):Number(t.words)+' 词 · '+Number(t.chars)+' 字 · '+Number(t.sentences)+' 句'+(t.share==null?'':'　'+pct+'%'))+'</small>'+
              (t.reason||t.share==null?"":'<div class="lr-track"><div style="width:'+pct+'%"></div></div>')+'</div>';
          }).join(""));
      });
    }
    el("hint").textContent = hint;
    el("list").innerHTML = html.length ? html.map(v=>'<article class="lr-card">'+v+'</article>').join("") :
      '<div class="lr-empty">'+(sets[mode].length?"没有符合筛选的记录": ["从批注或聊天开始整理第一条要求。","暂时没有已保存的批注。","项目中尚未找到已核对的版面记录。","项目中尚未找到样刊学习缓存。"][mode])+'</div>';
  }
  async function load() {
    try {
      const res = await fetch("/api/learning",{cache:"no-store"});
      if (!res.ok) throw Error();
      data = await res.json();
      render();
    } catch (_) { el("hint").textContent = "未能读取本机经验库，请刷新重试。"; }
  }
  el("reload").onclick = load;
  el("capture").onchange = el("adaptive").onchange = async e=>{
    const input=e.target;
    const key=input===el("adaptive")?"adaptive":"capture";
    el("adaptive").disabled=el("capture").disabled=true;
    try {
      const r=await fetch("/api/learning",{method:"POST",headers:{"Content-Type":"application/json","X-SPV-Token":LIVE.csrf_token},
        body:JSON.stringify({[key]:input.checked})});
      if (!r.ok) throw Error();
      Object.assign(data,await r.json());
      if (!data.capture) data.adaptive=false;
      render();
    } catch (_) { input.checked=!!data[key]; el("hint").textContent="设置未保存，请重试。"; }
    finally { el("adaptive").disabled=el("capture").disabled=false; }
  };
  el("add").onclick = ()=>show({source:"手动整理 · 聊天",rule:""});
  el("close").onclick = ()=>edit.close();
  el("search").oninput = el("kind").onchange = el("status").onchange = render;
  area.addEventListener("click", e=>{
    if (e.target.closest("#lr-atlas") && typeof openAtlas === "function") {
      switchView("atlas");
      return;
    }
    const d = e.target.dataset;
    if (d.lrTab!=null) {
      mode=Number(d.lrTab); filter=""; el("search").value="";
      history.replaceState(null,"",mode===4?"#venue-compare":"#learning");
      render();
    }
    if (d.lrEdit!=null) show(data.cards[Number(d.lrEdit)]);
    if (d.lrComment!=null) {
      const c = state.comments[Number(d.lrComment)];
      const source = "批注 · "+c.comment_id;
      show(data.cards.find(r=>r.source===source) || {rule:c.body,source:source,context:c.section_heading || ""});
    }
  });
  edit.querySelector("form").onsubmit = async e=>{
    e.preventDefault();
    const status=el("mode").value;
    if(status==="observed" && !["文风","文字表达"].includes(el("cat").value)){
      el("error").textContent="文风参考只适用于文风或文字表达，请调整分类或使用范围。";return;
    }
    if (status==="personal" && !window.confirm("确认将这条要求和适用条件用于本机其他项目？")) return;
    const record={id:editing.id,revision:editing.revision,source:editing.source,rule:el("text").value,
      category:el("cat").value,context:el("context").value,status:status,confirm:status==="personal"};
    e.submitter.disabled=true;
    try {
      const r=await fetch("/api/learning",{method:"POST",headers:{"Content-Type":"application/json","X-SPV-Token":LIVE.csrf_token},body:JSON.stringify(record)});
      if (!r.ok) {
        el("error").textContent=r.status===409?"此条已更新，请保留文字并刷新后再改。":"保存失败，请检查内容或本机经验库。";
        return;
      }
      edit.close(); mode=0; el("search").value=""; el("kind").selectedIndex=el("status").selectedIndex=0;
      await load();
    } catch (_) { el("error").textContent="未能连接看板。文字已保留在这里。"; }
    finally { e.submitter.disabled=false; }
  };
  return options=>{
    if (options?.comment) {
      mode=1;
      el("search").value=options.comment.body.split(/\r?\n/)[0].slice(0,36);
    } else if(options?.rules) {
      mode=0;
      el("kind").selectedIndex=el("status").selectedIndex=0;
      el("search").value="";
    }
    history.replaceState(null,"",mode===4?"#venue-compare":"#learning");
    return load();
  };
})();
