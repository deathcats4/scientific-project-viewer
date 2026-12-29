// Local project records are requested only when the overview is opened.
if (LIVE && !DATA.share_mode) openOverview = (function () {
  document.getElementById("main-nav").insertAdjacentHTML("afterbegin",
    '<button type="button" class="nav-tab" data-view="overview">项目总览</button>');
  const pane = document.createElement("section");
  pane.id = "view-overview";
  pane.className = "view-pane";
  document.getElementById("view-review").before(pane);
  const style = document.createElement("style");
  style.textContent = `
    #main-nav{min-width:0;overflow-x:auto;overflow-y:hidden;white-space:nowrap}
    #view-overview{overflow:auto;background:var(--bg-app);color:var(--ink);display:none}
    #view-overview.is-active{display:block}
    .ov-page{max-width:1220px;margin:auto;padding:30px 40px 70px;overflow-wrap:anywhere}
    .ov-page button{cursor:pointer;color:inherit;background:none;padding:0;border:0;font:inherit;text-align:left}
    .ov-page button:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
    .ov-page button:hover{color:var(--accent);background:var(--accent-soft)}
    .ov-page header,.ov-head,.ov-pills,.ov-row,.ov-figs{display:flex;align-items:center;gap:16px}
    .ov-page header,.ov-head{justify-content:space-between}
    .ov-page header{margin-bottom:21px}
    .ov-page h1{font-size:clamp(21px,2vw,27px);font-family:Georgia,"Songti SC","SimSun",serif;line-height:1.42;margin:7px 0 0;font-weight:bold}
    .ov-page h2{font-size:17px;margin:0;color:var(--accent);line-height:1.45}
    .ov-page small,.ov-source{font-size:12px;color:var(--ink-3);line-height:1.7}
    .ov-page .ov-meta{font-size:13px;color:#38665e;font-weight:600;letter-spacing:.35px}
    .ov-page .ov-go{background:var(--accent);color:white;border-radius:5px;white-space:nowrap;padding:11px 18px;font-size:14px}
    .ov-page .ov-go:hover{background:#315679;color:white}
    .ov-figs{gap:10px;overflow-x:auto;padding-bottom:6px}
    .ov-page .ov-fig{flex:1 0 83px;min-width:0;border:1px solid var(--line);background:white;border-radius:5px;padding:7px 6px 4px;text-align:center;max-width:200px}
    .ov-fig img{display:block;width:100%;height:86px;object-fit:contain}
    .ov-fig:hover img{opacity:.85}
    .ov-page .ov-fig:hover{border-color:var(--accent)}
    .ov-grid{display:grid;grid-template-columns:1.16fr 1fr;gap:34px;margin:22px 0 27px}
    .ov-grid>section{min-width:0}
    .ov-head{border-bottom:1px solid #bcc6cd;padding-bottom:10px;min-height:37px}
    .ov-head button{font-size:13px;color:var(--accent)}
    .ov-page .ov-row{width:100%;border-bottom:1px solid var(--line);padding:13px 5px;line-height:1.65;font-size:14px}
    .ov-row>span{flex:1;min-width:0}
    .ov-row:after{content:"›";color:var(--ink-3);font-size:20px}
    .ov-row b{font-size:15px;font-weight:600}
    .ov-row i{font:italic 24px Georgia;color:#42736b;flex:none}
    .ov-row small:not(.ov-cut),.ov-row b{display:block}
    .ov-row small:empty{display:none}
    .ov-page .ov-recent{font-size:13.5px;padding:9px 4px;gap:10px}
    .ov-recent time{flex:0 0 auto;min-width:43px;font-size:13px;color:#38665e;font-variant-numeric:tabular-nums}
    .ov-recent:after{line-height:1}
    .ov-pills{gap:22px;overflow-x:auto;white-space:nowrap;border-bottom:1px solid var(--line)}
    .ov-page .ov-pills button{border-bottom:2px solid transparent;font-size:15px;padding:10px 1px;color:var(--ink-3)}
    .ov-pills button[aria-pressed=true]{color:var(--accent);border-color:var(--accent);font-weight:600}
    .ov-pills small{margin-left:6px;font-weight:400}
    .ov-tools{display:flex;justify-content:space-between;gap:14px;align-items:center;border-bottom:1px solid var(--line)}
    .ov-tools .ov-pills{border:none}
    .ov-tools input{font:inherit;font-size:13px;padding:6px 10px;width:180px;border:1px solid var(--line);border-radius:5px;background:var(--bg-app)}
    .ov-page .ov-version{color:#92501e;font-size:13px;margin:14px 4px 0}
    .ov-records{background:white;border:1px solid var(--line);padding:7px 22px 10px;border-radius:7px}
    .ov-records .ov-row:last-child{border-bottom:none}
    .ov-cut{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
    .ov-records .ov-row>small{max-width:24%;text-align:right}
    .ov-page .ov-empty{font-size:14px;color:var(--ink-3);line-height:1.8}
    .ov-page dialog{width:min(640px,90vw);padding:24px;border:none;border-radius:9px;color:inherit;max-height:80vh;overflow:auto}
    .ov-page dialog::backdrop{background:#12243766}
    .ov-page dialog p{font-size:15px;line-height:1.9;white-space:pre-wrap}
    .ov-page dialog button{padding:4px 8px;white-space:nowrap}
    .ov-source{padding-top:14px;border-top:1px solid var(--line)}
    @media(max-width:820px){
      .ov-page{padding:22px 16px 50px}.ov-page header{flex-wrap:wrap}.ov-grid{grid-template-columns:1fr;gap:20px}
      .ov-records{padding:4px 12px}.ov-pills{gap:16px}.ov-tools{display:block;padding:0 0 8px}.ov-tools input{width:100%}
      .ov-records .ov-row{display:block}.ov-records .ov-row>small{max-width:none;text-align:left}.ov-records .ov-row:after{display:none}
    }
  `;
  document.head.appendChild(style);
  const tabs = {decisions:"作者决定",focus:"研究目标",claims:"论断与证据",terms:"术语",bounds:"解释边界"};
  let active = "decisions", data, request = 0;
  const ms = DATA.manuscripts.find(m => m.lang === "zh") || DATA.manuscripts[0];
  const heading = (ms && ms.sections[0] && ms.sections[0].heading || "").replace(/^\*+|\*+$/g,"").trim();
  const title = heading && !/^(摘要|引言|前言|正文|abstract|introduction|title)$/i.test(heading) ? heading : DATA.project_name;
  const figs = DATA.figures.filter(f => f.previewable && (f.thumb_src || f.full_src));
  const meta = [DATA.venue, DATA.version_tag, figs.length ? figs.length+" 幅图可预览" : ""].filter(Boolean);
  pane.innerHTML = '<div class="ov-page"><header><div><div class="ov-meta">'+esc(meta.join("　 / 　"))+
    '</div><h1>'+esc(title)+'</h1></div>'+(ms ? '<button class="ov-go" data-go="review">继续审阅　→</button>' : '')+'</header>'+
    (figs.length ? '<div class="ov-figs">'+figs.map((f,i) => '<button class="ov-fig" data-fig="'+i+'"><img alt="" loading="lazy" src="'+
      esc(f.thumb_src || f.full_src)+'"><small>'+esc(f.label)+'</small></button>').join("")+'</div>' : '')+
    '<div id="ov-content"></div><dialog aria-labelledby="ov-title"></dialog></div>';
  const content = pane.querySelector("#ov-content");
  const dialog = pane.querySelector("dialog");
  const empty = text => '<p class="ov-empty">'+esc(text)+'</p>';
  const trigger = (key,i) => ' data-record="'+key+'" data-index="'+i+'"';
  function render() {
    const tasks = data.next.map((r,i) => '<button class="ov-row"'+trigger("next",i)+'><i>'+String(i+1).padStart(2,"0")+
      '</i><span><b>'+esc(r.title)+'</b><small>'+esc(r.section.split("（")[0].replace(/^Open decisions.*/,"交接时待确认"))+'</small></span></button>').join("");
    const recent = data.recent.map((r,i) => {
      const version = r.title.match(/^v\d+\s+/i);
      const stamp = version ? version[0] : r.date.replace(/\d{4}-(\d\d)-(\d\d)/g,"$1/$2");
      return '<button class="ov-row ov-recent"'+trigger("recent",i)+'><time>'+esc(stamp)+'</time><span class="ov-cut">'+
        esc(r.title.replace(/^v\d+\s+/i,""))+'</span></button>';
    }).join("");
    content.innerHTML = '<div class="ov-links"><button data-study="claims">论断与证据</button><button data-study="profile">参考文献学习</button><button data-study="checks">写作检查</button><button data-study="submit">投稿准备</button><button data-study="log">研究历程</button><button data-study="feedback">反馈变化</button></div>'+
      '<div class="ov-grid"><section><div class="ov-head"><h2>接下来</h2><small>按项目记录</small></div>'+
      (tasks || empty("还没有记录下一步。"))+'</section><section><div class="ov-head"><h2>最近进展</h2>'+
      '<button data-go="timeline">查看迭代 →</button></div>'+(recent || empty("暂无当前进展摘要，可查看迭代历史。"))+
      '</section></div><section class="ov-records"><div class="ov-tools"><div class="ov-pills">'+Object.entries(tabs).map(([key,label]) =>
        '<button data-tab="'+key+'" aria-pressed="'+(active===key)+'">'+label+'<small>'+data[key].length+'</small></button>').join("")+
      '</div><input type="search" placeholder="搜索全部研究记录" aria-label="搜索全部研究记录"></div><div id="ov-list"></div></section>';
    pane.querySelector("input").oninput=renderList;
    renderList();
  }
  function renderList() {
    const query=pane.querySelector("input").value.trim().toLowerCase();
    pane.querySelectorAll("[data-tab]").forEach(b => b.setAttribute("aria-pressed",!query && b.dataset.tab===active));
    const keys=query ? Object.keys(tabs) : [active];
    const versions=[...new Set(data.claims.flatMap(r=>r.status.match(/\bv\d+/gi)||[]))];
    const warning=keys.includes("claims") && DATA.version_tag && versions.some(v=>v!==DATA.version_tag)
      ? '<p class="ov-version">'+esc("论断记录标注了 "+versions.join("、")+"，当前主稿为 "+DATA.version_tag+"。请按记录版本查阅证据。")+'</p>' : "";
    const rows=keys.map(key => data[key].map((r,i) => {
      if (query && !r.body.toLowerCase().includes(query)) return "";
      const label = r.code || (r.title.includes("：") && r.title.indexOf("：")<16 ? r.title.split("：")[0] : "");
      const desc = label && !r.code ? r.title.slice(label.length+1) : r.title;
      const extra = r.evidence || (!label && r.body.startsWith(r.title) ? r.body.slice(r.title.length).replace(/^(?:（[^）]*）)?：/,"") : "");
      const status = (r.status || r.date || r.section.replace("Claim boundaries","解释边界")).replace(/^working/i,"工作稿");
      return '<button class="ov-row"'+trigger(key,i)+'><span>'+(query?'<small>'+tabs[key]+'</small>':'')+(label ? '<b>'+esc(label)+'</b>' : '')+
        '<span class="ov-cut">'+esc(desc)+'</span><small class="ov-cut">'+(extra ? esc(extra) : "")+'</small></span><small>'+
        esc(status)+'</small></button>';
    }).join("")).join("");
    pane.querySelector("#ov-list").innerHTML = rows ? warning+rows : empty(query ? "没有匹配的记录。" : "暂无此类记录。总览只显示项目中已有的内容。");
  }
  pane.addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    const d = b.dataset;
    if (d.go) switchView(d.go);
    else if (d.fig !== undefined) gotoFigureStudio(figs[d.fig].label);
    else if (d.tab) { active=d.tab; pane.querySelector("input").value=""; renderList(); }
    else if (d.record) {
      const r=data[d.record][d.index];
      const label=tabs[d.record] || (d.record==="next" ? "接下来" : "最近进展");
      const body=r.code ? [r.title,r.evidence,r.status,r.note].filter(Boolean).join("\n\n") : r.body;
      dialog.innerHTML='<div class="ov-head"><h2 id="ov-title">'+esc(label+(r.code ? " · "+r.code : ""))+
        '</h2><button>关闭 ×</button></div><p>'+esc(body)+'</p><div class="ov-source">'+
        esc(r.file+"　·　第 "+r.line+" 行　·　"+r.section)+'</div>'+
        (d.record==="claims"?'<button data-study="claims" data-code="'+esc(r.code)+'">查看证据与正文 →</button>':'');
      dialog.showModal();
    } else if (dialog.contains(b)) dialog.close();
  });
  return async function () {
    const id = ++request;
    content.innerHTML = empty("正在读取项目记录…");
    try {
      const res = await fetch("/api/overview",{cache:"no-store",headers:{"X-SPV-Token":LIVE.csrf_token}});
      if (!res.ok) throw Error();
      const records = await res.json();
      if (id !== request) return;
      data=records;
      if (!data[active].length) active=Object.keys(tabs).find(k=>data[k].length) || "decisions";
      render();
    } catch (_) {
      if (id === request) content.innerHTML=empty("项目记录暂时无法读取，请重新打开总览。");
    }
  };
})();
