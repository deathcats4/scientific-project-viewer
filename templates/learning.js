// Injected only by the localhost server. No personal records in the HTML payload.
if (LIVE && !DATA.share_mode) openLearning = (function () {
  const nav = document.getElementById("main-nav");
  nav.insertAdjacentHTML("beforeend", '<button type="button" class="nav-tab" data-view="learning">写作经验</button>');
  const area = document.createElement("section");
  area.id = "view-learning";
  area.className = "view-pane";
  document.getElementById("view-files").after(area);
  const labels = {candidate:"待确认", project:"本项目采用", personal:"跨项目沿用", retired:"已停用"};
  const kinds = ["格式","文风","文字表达","论证","图件","表格","引文","其他"];
  const options = values => values.map(v => '<option>'+esc(v)+'</option>').join("");
  const localDate = t => t ? new Date(t).toLocaleDateString("zh-CN") : "";
  const css = document.createElement("style");
  css.textContent = [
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
    ".lr-tag.candidate{color:var(--amber);background:var(--amber-bg)}.lr-tag.personal{background:var(--ins-bg);color:var(--ins-ink)}",
    ".lr-tag.retired{background:var(--bg-subtle);color:var(--ink-3)}.lr-track{height:5px;background:var(--bg-subtle);margin-top:6px}",
    ".lr-track div{height:100%;background:#487c89}.lr-item{padding:10px 0 5px;border-top:1px solid var(--line);margin-top:10px;font-size:13px}",
    ".lr-wrap select,.lr-wrap input,#lr-edit textarea,#lr-edit select{font:inherit;border:1px solid var(--line-strong);border-radius:5px;background:white;padding:6px 10px}",
    "#lr-edit{width:min(520px,94vw);padding:24px;border:1px solid var(--line);border-radius:9px}#lr-edit::backdrop{background:#18263855}",
    "#lr-edit label{display:block;margin:12px 0;font-size:13px}#lr-edit textarea{width:100%;resize:vertical;margin-top:4px}",
    "#lr-edit select{margin-left:8px}#lr-error{color:var(--del-ink)}.lr-empty{grid-column:1/-1;padding:42px;text-align:center;border:1px dashed var(--line-strong)}",
    "@media(max-width:1150px){.nav-tab{padding:0 6px;white-space:nowrap}.topbar-nav{overflow-x:auto;flex-shrink:1}.topbar-brand{min-width:0}}",
    "@media(max-width:800px){.lr-grid{grid-template-columns:1fr}.lr-bar button{padding:8px}}"
  ].join("\n");
  document.head.append(css);
  area.innerHTML = '<div class="lr-wrap"><div class="lr-flex lr-between"><div><h2>写作经验</h2>'+
    '<p class="lr-sub">从作者反馈中整理要求，查看样刊和模板依据。只有确认采用的条目会交给写作助手。</p></div>'+
    '<div class="lr-flex"><button class="btn-ghost" id="lr-reload">刷新</button><button class="btn-primary" id="lr-add">＋ 整理聊天要求</button></div></div>'+
    '<label class="lr-flex lr-sub"><input type="checkbox" id="lr-capture" disabled>允许配套写作 Skill 将本项目聊天中的明确纠正整理为待确认建议，不读取聊天历史</label>'+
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
  let mode = 0, data = {cards:[], notes:[], sections:[]}, editing;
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
    el("mode").value = row.status || "candidate";
    el("error").textContent = "";
    edit.showModal();
  }
  function render() {
    el("capture").checked=!!data.capture;
    el("capture").disabled=false;
    const tabs = ["我的要求","从批注整理","版面依据","样刊统计"];
    const sets = [data.cards,state.comments,data.notes,data.sections];
    el("tabs").innerHTML = tabs.map((v,i)=>'<button aria-pressed="'+(mode===i)+'" data-lr-tab="'+i+'">'+v+' · '+sets[i].length+'</button>').join("");
    el("kind").hidden = el("status").hidden = mode!==0;
    const match = v=>String(v).toLowerCase().includes(el("search").value.trim().toLowerCase());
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
  el("capture").onchange = async e=>{
    const input=e.target;
    input.disabled=true;
    try {
      const r=await fetch("/api/learning",{method:"POST",headers:{"Content-Type":"application/json","X-SPV-Token":LIVE.csrf_token},
        body:JSON.stringify({capture:input.checked})});
      if (!r.ok) throw Error();
      data.capture=(await r.json()).capture;
    } catch (_) { input.checked=!!data.capture; el("hint").textContent="设置未保存，请重试。"; }
    finally { input.disabled=false; }
  };
  el("add").onclick = ()=>show({source:"手动整理 · 聊天",rule:""});
  el("close").onclick = ()=>edit.close();
  el("search").oninput = el("kind").onchange = el("status").onchange = render;
  area.addEventListener("click", e=>{
    const d = e.target.dataset;
    if (d.lrTab!=null) { mode=Number(d.lrTab); el("search").value=""; render(); }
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
  return load;
})();
