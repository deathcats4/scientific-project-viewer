// Live-only links between the current draft, research records and writing library.
if (LIVE && !DATA.share_mode) openResearch = (function () {
  document.querySelector('[data-view="review"]').insertAdjacentHTML("afterend",
    '<button type="button" class="nav-tab" data-view="research">研究与论证</button>');
  const pane = document.createElement("section");
  pane.className = "view-pane";
  pane.id = "view-research";
  document.getElementById("view-review").after(pane);
  const css = document.createElement("style");
  css.textContent = `
    .ov-page .ov-links{display:flex;flex-wrap:wrap;gap:6px 22px;margin:6px 0 0}
    .ov-page .ov-links button,.ov-page dialog [data-study]{font-size:13px;color:var(--accent);padding:5px 0}
    #view-research{background:var(--bg-app);overflow:auto;flex-direction:column;color:var(--ink)}
    .rx{max-width:1260px;width:100%;margin:0 auto;padding:24px 32px 52px;line-height:1.75;font-size:14px;overflow-wrap:anywhere}
    .rx button,.rx input{font:inherit;color:inherit}
    .rx button{border:0;background:transparent;padding:0;cursor:pointer;text-align:left}
    .rx button:hover,.rx button:focus-visible{color:var(--accent);background:var(--accent-soft)}
    .rx small,.rx-muted{font-size:12.5px;color:var(--ink-3)}
    .rx h1,.rx h2,.rx h3,.rx p{margin:0}
    .rx h1{font-size:22px;color:var(--accent)}
    .rx h2{font-size:19px;line-height:1.68;font-weight:600}
    .rx h3{font-size:15px;color:var(--accent);margin-bottom:8px}
    .rx p+p{margin-top:8px}
    .rx-top,.rx-nav,.rx-line,.rx-buttons{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
    .rx-top,.rx-line{justify-content:space-between}
    .rx-top input{border:1px solid var(--line);border-radius:5px;padding:5px 12px;width:230px;background:white}
    .rx-nav{gap:0 24px;margin:12px 0 20px;border-bottom:1px solid var(--line);flex-wrap:nowrap;overflow:auto}
    .rx-nav button{flex:none;padding:7px 0 10px;border-bottom:2px solid transparent}
    .rx-nav [aria-pressed=true]{border-color:var(--accent);color:var(--accent);font-weight:bold}
    .rx-split{display:grid;grid-template-columns:minmax(265px,31%) minmax(0,1fr);gap:24px;align-items:start}
    .rx-list{max-height:calc(100vh - 215px);overflow:auto;position:sticky;top:12px}
    .rx-list button{display:block;width:100%;padding:12px 15px;border-bottom:1px solid var(--line)}
    .rx-list button[aria-pressed=true]{background:var(--accent-soft);box-shadow:inset 3px 0 var(--accent)}
    .rx-list span{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.65}
    .rx-card{min-width:0;background:white;border:1px solid var(--line);border-radius:7px;padding:22px 26px}
    .rx-section{border-top:1px solid var(--line);padding-top:16px;margin-top:17px}
    .rx-kicker{color:#326b60;font-size:13px;font-weight:600;letter-spacing:.25px;margin-bottom:8px}
    .rx-note{padding:8px 13px;background:#f9f3e8;color:#80502c;border-radius:4px;font-size:13px;margin:12px 0}
    .rx-buttons{gap:8px;margin-top:10px}
    .rx .rx-chip{display:inline-flex;align-items:center;gap:6px;max-width:100%;border:1px solid #cbd6df;border-radius:5px;padding:5px 10px;color:var(--accent);font-size:13px}
    .rx-chip img{height:45px;width:68px;object-fit:contain}
    .rx details{padding:9px 0;border-bottom:1px solid var(--line)}
    .rx summary{cursor:pointer;color:var(--accent)}
    .rx details p,.rx-text{white-space:pre-wrap;margin:7px 0}
    .rx-data{overflow:auto;margin:12px 0}
    .rx table{font-size:13px;border-collapse:collapse;width:100%;overflow-wrap:normal}
    .rx td,.rx th{text-align:left;padding:7px 10px;border:1px solid var(--line);min-width:76px}
    .rx td:first-child{overflow-wrap:anywhere;min-width:130px}
    .rx th{background:var(--bg-app)}
    .rx .rx-bar{height:5px;background:var(--accent-soft);margin:4px 0 12px}
    .rx-bar i{display:block;background:#47887a;height:100%}
    @media(max-width:820px){.rx{padding:16px}.rx-split{grid-template-columns:100%;gap:12px}.rx-list{max-height:205px;position:static}.rx-card{padding:14px}.rx-nav{gap:16px}}
  `;
  document.head.append(css);
  const tabs={claims:"论断与证据",basis:"写作依据",profile:"参考文献学习",checks:"写作检查",submit:"投稿准备",log:"研究历程",feedback:"反馈变化"};
  const chinese={Abstract:"摘要",Introduction:"引言",Methods:"方法",Results:"结果",Discussion:"讨论",Conclusions:"结论"};
  const names={personal:"跨项目沿用",project:"本项目采用",candidate:"待确认",retired:"已停用",learned:"自动沿用",observed:"文风参考"};
  let tab="claims", db, lib, generation=0, pending="", selected={}, renderers=[], actions=[];
  const text=v=>esc(String(v??""));
  const brief=s=>'<p class="rx-muted">'+text(s)+'</p>';
  const line=s=>'<p>'+text(s)+'</p>';
  const note=s=>'<div class="rx-note">'+text(s)+'</div>';
  const group=(s,body)=>body?'<section class="rx-section"><h3>'+text(s)+'</h3>'+body+'</section>':"";
  const chips=s=>s?'<div class="rx-buttons">'+s+'</div>':"";
  const button=(s,fn,html="")=>'<button class="rx-chip" data-act="'+(actions.push(fn)-1)+'">'+html+text(s)+'</button>';
  const link=(key,label,ref="")=>button(label,()=>choose(key,ref));
  const go=(key,label)=>button(label,()=>switchView(key));
  const detail=(label,body)=>'<details><summary>'+text(label)+'</summary><p>'+text(body)+'</p></details>';
  const head=(meta,title)=>'<div class="rx-kicker">'+text(meta)+'</div><h2>'+text(title)+'</h2>';
  const table=rows=>!rows?.length?"":'<div class="rx-data"><table>'+rows.map((r,i)=>'<tr>'+r.map(s=>i?'<td>'+text(s)+'</td>':'<th>'+text(s)+'</th>').join("")+'</tr>').join("")+'</table></div>';
  const drafts=DATA.manuscripts;
  const primary=()=>drafts.find(m=>m.lang===state.lang)||drafts[0];
  const secNum=s=>s.heading.match(/^\s*(\d+(?:\.\d+)*)/)?.[1];
  const origin=r=>brief(r.file+" · "+r.section+" · 第 "+r.line+" 行");
  function currentSections(){
    return primary()?.sections.filter(s=>s.paragraphs.some(p=>p.target_idx!=null)||s.paragraphs.length===0)||[];
  }
  function jump(m,s,p){
    state.lang=m.lang; state.bilingual=false; state.mode="clean";
    state.onlyChanged=state.onlyMeasurements=false;
    state.compareBaseByLang[m.lang]="default";
    delete state.customDiffByLang[m.lang];
    state.activeSectionId=s.id;
    switchView("review"); renderReaderBar(); renderOutline(); renderPaperStream(); renderInspector();
    const block=document.getElementById("block-"+s.id);
    const target=p ? block?.querySelector('[data-target-idx="'+Number(p.target_idx)+'"]') : null;
    (target || block)?.scrollIntoView({block:target?"center":"start"});
    if(target){target.classList.add("is-focused"); setTimeout(()=>target.classList.remove("is-focused"),1800);}
  }
  function readLink(m,s,p,label){
    return button(label||s.heading,()=>jump(m,s,p));
  }
  function matching(m,re){
    const hits=[];
    for(const s of m.sections) for(const p of s.paragraphs){
      if(p.target_idx!=null && re.test(p.plain||"")) hits.push({s,p});
    }
    return hits;
  }
  function chapter(s){
    if(!s) return "";
    const sections=primary().sections;
    const title=sections.slice(0,sections.indexOf(s)+1).reverse().find(x=>!secNum(x)?.includes("."))?.heading||s.heading;
    return Object.keys(chinese).find(k=>title.toLowerCase().includes(k.toLowerCase()) || title.includes(chinese[k]))||"";
  }
  function sectionLinks(r){
    const numbers=new Set();
    for(const m of r.evidence.matchAll(/§\s*(\d+(?:\.\d+)*)(?:\s*[–—-]\s*§?(\d+(?:\.\d+)*))?/g)){
      numbers.add(m[1]);
      if(m[2]){
        const [a,b]=[m[1],m[2]].map(v=>v.split("."));
        const start=Number(a.pop()), end=Number(b.pop());
        if(Number.isSafeInteger(start) && Number.isSafeInteger(end) && a.join(".")===b.join(".") && end-start<50)
          for(let i=start+1;i<=end;i++) numbers.add(a.concat(i).join("."));
      }
    }
    return currentSections().filter(s=>numbers.has(secNum(s)));
  }
  function figures(r){
    const ids=new Set();
    const refs=r.evidence.split(/原文图|文献图/)[0];
    for(const m of refs.matchAll(/(?:附?图|fig(?:ure)?s?\.?)\s*((?:S?\d+[a-z]?(?:\s*[–—-]\s*(?:S?\d+[a-z]?|[a-z]))?)(?:\s*[,、，]\s*S?\d+[a-z]?(?:\s*[–—-]\s*S?\d+)?)*)/gi)){
      for(const range of m[1].matchAll(/(S?)(\d+)(?:\s*[–—-]\s*S?(\d+))?/gi)){
        const start=Number(range[2]), end=Number(range[3]||start);
        if(Number.isSafeInteger(start) && Number.isSafeInteger(end))
          for(let i=start;i<=Math.min(start+80,end);i++) ids.add(range[1].toUpperCase()+i);
      }
    }
    return DATA.figures.filter(f=>ids.has(f.label.replace(/^fig(?:ure)?\.?\s*/i,"").toUpperCase()));
  }
  function figureButton(f){
    const src=f.thumb_src||f.full_src;
    return button(f.label,()=>gotoFigureStudio(f.label),src?'<img alt="" loading="lazy" src="'+text(src)+'">':"");
  }
  function claim(r){
    const secs=sectionLinks(r), figs=figures(r);
    const versions=r.status.match(/\bv\d+/ig)||[];
    const stale=versions.some(v=>DATA.version_tag && v!==DATA.version_tag);
    const tables=[];
    for(const m of r.evidence.split(/原文图|文献图/)[0].matchAll(/(?:^|[^附])(?:表|table)\s*(\d+)/ig)){
      const hit=primary() && matching(primary(),new RegExp("^(?:表|table)\\s*"+Number(m[1])+"(?![0-9])","i"))[0];
      if(hit) tables.push(readLink(primary(),hit.s,hit.p,"表 "+m[1]));
    }
    const items=db.outputs.filter(x=>r.evidence.includes(x.code));
    const citations=secs.flatMap(s=>s.paragraphs.filter(p=>p.target_idx!=null &&
      /(?:19|20)\d{2}[a-z]?\s*[)）;,，；]|\[\d+(?:[-–, ]\d+)*\]/.test(p.plain)).map(p=>({s,p})));
    return head(r.code+"　 / 　"+r.status.replace("working","工作稿"),r.title)+
      (stale?note("当前稿为 "+DATA.version_tag+"。下方按编号查找同名位置，旧版的证据关系需要重新核实。"):"")+
      group("记录中的证据",line(r.evidence)+(r.note?brief(r.note):"")+items.map(x=>line(x.code+" · "+x.title)).join(""))+
      group("在当前稿中定位",chips(secs.map(s=>readLink(primary(),s)).join("")+tables.join(""))+chips(figs.map(figureButton).join(""))||
        brief("没有可直接定位的同名章节或图件。"))+
      group("相关章节含引文的段落 · 供回查",citations.slice(0,12).map(({s,p})=>detail(s.heading+" · 第 "+(p.target_idx+1)+" 段",p.plain)+chips(readLink(primary(),s,p,"读原段"))).join(""))+
      group("回看判断依据",chips(link("basis","作者决定与解释边界","decisions")+link("profile","参考文献学习",chapter(secs[0]))+link("log","研究历程"))+origin(r));
  }
  function profileRows(){
    const rows=db.profiles.map(x=>({...x}));
    for(const s of lib.sections){
      let row=rows.find(x=>x.title===s.name);
      if(!row){row={title:s.name,rules:[],pairs:[]};rows.push(row);}
      row.corpus=s.samples;
    }
    return rows;
  }
  function profile(r){
    const title=chinese[r.title]||r.title;
    const secs=currentSections().filter(s=>chapter(s)===r.title || chinese[chapter(s)]===r.title || s.heading.includes(title));
    const scope=r.corpus||[];
    const samples=scope.map(t=>'<div class="rx-line"><span>'+text(t.name)+'</span><small>'+
      text(t.reason?"未纳入":(t.words||0)+" 词 · "+(t.chars||0)+" 字 · "+(t.sentences||0)+" 句")+'</small></div>'+
      (t.reason?brief(t.reason):'<div class="rx-bar"><i style="width:'+Math.min(100,Math.max(0,Number(t.share)||0))+'%"></i></div>')).join("");
    const rules=r.rules.length?r.rules:db.profiles.find(g=>g.title==="全文")?.rules.filter(s=>s.startsWith(title))||[];
    const claims=db.records.claims.filter(c=>sectionLinks(c).some(s=>secs.includes(s)));
    const actual=scope.filter(t=>!t.reason).length;
    const baseline=(r.samples||[]).slice(1).filter(row=>!/^range|^pooled/i.test(row[0])).length;
    const conflict=scope.length && baseline && actual!==baseline;
    return head("参考文献学习　 / 　"+(r.line?"VENUE-PROFILE.md · 第 "+r.line+" 行":"分节统计缓存"),title)+
      brief("样刊观察只供参考。原稿对照沿用记录时的版本。")+
      (conflict?note("期刊档案列了 "+baseline+" 篇样刊，分节缓存纳入 "+actual+" 篇。两处样本数量不同，统计分开展示。"):"")+
      chips(secs.slice(0,4).map(s=>readLink(primary(),s)).join("")+go("venue","期刊格式")+(typeof openAtlas==="function"?go("atlas","本刊图鉴与样刊原句库"):""))+
      group("章节写法",rules.map(line).join("")||brief("尚未记录本节写法。"))+
      group("样刊来源 · 分节缓存",samples)+group("逐篇统计 · 期刊档案",table(r.samples))+
      group("写法与原稿对照",r.pairs.map(line).join(""))+group("样刊统计",table(r.metrics))+
      group("相关论断",chips(claims.map(c=>link("claims",c.code,c.code)).join("")));
  }
  function basis(){
    const groups=[["论文目标","focus"],["作者已确认","decisions"],["解释边界","bounds"],["术语与写法","terms"],["接下来","next"]];
    return groups.map(([title,key])=>{
      const rows=db.records[key];
      return {ref:key,meta:rows.length+" 条记录",title,body:rows.map(r=>r.body),draw:()=>head("项目写作依据",title)+
        brief("来自项目记录，不能据此判断某次 AI 对话实际读取了哪些内容。")+
        rows.map(r=>group(r.code||r.title.slice(0,42),line(r.code?[r.title,r.evidence,r.status].join(" · "):r.body)+origin(r))).join("")+
        chips(link("claims","看论断与证据")+link("feedback","写作偏好")+link("log","查研究历程"))};
    });
  }
  function checks(){
    const diag=DATA.diagnostics||{};
    const issues=(diag.missing_figures||[]).map(s=>"未匹配图件 · "+s)
      .concat((diag.unreferenced_figures||[]).map(s=>"未匹配正文引用 · "+s));
    return drafts.map((m,i)=>{
      const rep=db.reports[i], metric=rep?.metrics;
      const hits=matching(m,/\b(?:TODO|TBD|FIXME|XXX)\b|\[(?:待补|待填|插入|请补)|【待|Error! Reference source not found|错误[!！]未找到引用源/i);
      const nums=matching(m,/\d\s*(?:%|‰|mm\b|μm\b|cm\b|mg\b|m\b|km\b|°C|℃)/i);
      return {title:m.curr_name,meta:(m.label||m.lang)+" · "+(metric?"已有机械检查":"未导入机械检查"),draw:()=>{
        const checkNames={mechanical:"机械检查",style_audit:"文风检查",reference_comparison:"参考对比",required_sections:"章节完整性",double_blind:"双盲",supplement:"补充材料",highlights:"亮点"};
        const references=m.sections.find(s=>/参考文献|^references\b/i.test(s.heading));
        const unknown=references && !metric?.references_count;
        const info=metric ? brief("检查日期 "+rep.date+" · 已完成 "+Object.keys(rep.checks).filter(k=>rep.checks[k]==="completed").map(k=>checkNames[k]||k).join(" / ")+
          " · 仅对应该次配置")+
          table([["错误","警告","摘要长度","识别的参考文献条数"],[metric.errors,metric.warnings,metric.abstract_words==null?"未计数":metric.abstract_words+(metric.abstract_unit==="w"?" 词":" 字"),unknown?"未识别":metric.references_count]])+
          (unknown?note("正文有参考文献章节，但检查脚本没有识别到条目。引文与文末条目的对应关系仍需核对。")+chips(readLink(m,references)):"")+
          rep.findings.map(x=>detail("L"+x.line+" · "+x.kind,x.detail)).join("") :
          brief("没有与这个文件内容匹配的 manuscript_lint 报告。");
        const locs=list=>chips(list.slice(0,30).map(({s,p})=>readLink(m,s,p,(secNum(s)||s.heading.slice(0,8))+" · "+p.plain.slice(0,45)+"…")).join(""));
        return head("写作检查",m.curr_name)+group("写作 Skill 的机械检查",info)+
          group("图件引用 · 项目扫描",issues.length?issues.map(line).join("")+chips(DATA.figures.filter(f=>(diag.unreferenced_figures||[]).includes(f.label)).map(figureButton).join("")):brief("未报告缺图或未引用图件。"))+
          group("占位符与失效引用 · 当前稿检索",locs(hits)||brief("未命中常见标记。"))+
          group("含数值与单位的段落 · "+nums.length+" 段",brief("按单位检索，最多列出前 30 段。请结合数据来源核实数值。")+locs(nums))+
          chips(go("venue","查期刊格式")+link("submit","看投稿准备"));
      }};
    });
  }
  function submission(){
    const files=(DATA.companions||[]).map(f=>f.rel_path);
    const entries=[{title:"主稿与导出件",meta:DATA.version_tag,draw:()=>head("投稿准备 · 只读盘点","主稿与导出件")+
      brief("按文件名和版本核对。列出的类别是常见材料，是否必交以目标期刊为准。")+
      group("审阅主稿",drafts.map(m=>line(m.curr_rel)).join("")||brief("尚未识别主稿。"))+
      group("查看器识别的配套文件",files.map(f=>{
        const v=f.match(/v\d+/i)?.[0];
        return line(f)+(v&&DATA.version_tag&&v!==DATA.version_tag?note("文件名为 "+v+"，当前稿为 "+DATA.version_tag+"。"):"");
      }).join("")||brief("暂无配套文件。"))+
      group("期刊档案中的投稿说明",db.contract.map(r=>detail("第 "+r.line+" 行 · "+r.body.slice(0,55),r.body)).join(""))+
      chips(go("venue","查看期刊格式")+go("files","文件与归档")+link("checks","写作检查"))}];
    for(const [key,rows] of Object.entries(db.materials)){
      const headings=key==="声明"?currentSections().filter(s=>/声明|贡献|可用性|competing|declaration|availability|CRediT/i.test(s.heading)):[];
      entries.push({title:key,meta:rows.length+" 份文件"+(headings.length?" · "+headings.length+" 处正文":""),
        draw:()=>head("投稿准备",key)+brief("仅按项目根目录和当前主稿所在目录的文件名匹配，按修改时间排列。")+
          group("主稿内的相关章节",chips(headings.map(s=>readLink(primary(),s)).join("")))+
          group("匹配的材料",rows.map(r=>line(r.path)+brief(new Date(r.time*1000).toLocaleDateString("zh-CN")+
            (r.version!=null?" · 文件名 v"+r.version+" / 主稿 "+DATA.version_tag:" · 文件名未标版本"))).join("")||brief("这些目录中未匹配到独立文件。"))+
          chips(go("files","查文件归档")+go("venue","查投稿要求"))});
    }
    entries.push({title:"成果索引",meta:db.outputs.length+" 条登记",body:db.outputs,draw:()=>head("outputs/INDEX.md","成果索引")+
      brief("以下为索引登记状态，未逐项核实文件是否存在。")+
      table([["编号","成果","日期","登记状态"],...db.outputs.map(o=>[o.code,o.title,o.date,o.status])])});
    return entries;
  }
  function feedback(){
    const events=[];
    for(const card of lib.cards){
      for(const r of (card.history||[]).concat(card))
        events.push({title:r.rule,meta:(new Date(r.updated).toLocaleDateString("zh-CN"))+" · "+r.category+" · "+names[r.status],
          time:r.updated,body:r.context,draw:()=>head(r.category+"　 / 　"+names[r.status],r.rule)+line(r.context)+
            brief(r.source)+group("这条要求的变化",card.history.concat(card).map(x=>line(new Date(x.updated).toLocaleDateString("zh-CN")+" · "+names[x.status]+"　"+x.rule)).join(""))+
            chips(button("管理写作要求",()=>switchView("learning",{rules:true})))});
    }
    for(const c of state.comments){
      const time=c.created_at||c.created||"";
      events.push({title:c.body,meta:(time?String(time).slice(0,10)+" · ":"")+"已保存批注",time,body:c.section_heading,
        draw:()=>head("批注 · "+(c.section_heading||c.file||"全文"),c.body)+
          (c.quote?group("原文摘录",line(c.quote)):"")+brief("批注不会自动成为写作偏好。")+
          chips(button("从批注整理",()=>switchView("learning",{comment:c})))});
    }
    return events.sort((a,b)=>String(b.time).localeCompare(String(a.time)));
  }
  function entries(){
    if(tab==="basis") return basis();
    if(tab==="checks") return checks();
    if(tab==="submit") return submission();
    if(tab==="feedback") return feedback();
    if(tab==="profile") return profileRows().map(r=>({ref:r.title,title:chinese[r.title]||r.title,
      meta:r.title+" · "+(r.rules.length?r.rules.length+" 条写法":"样刊记录"),body:r,draw:()=>profile(r)}));
    if(tab==="log") return db.journal.map(r=>({title:r.title,meta:r.date,body:r.body,draw:()=>{
      const keys=new Set((r.body+" "+r.title).match(/\bO-\d+/g)||[]);
      return head("研究历程　 / 　"+r.date,r.title)+'<div class="rx-text">'+text(r.body)+'</div>'+
        brief("RESEARCH_LOG.md · 第 "+r.line+" 行起")+
        group("对应成果",db.outputs.filter(x=>keys.has(x.code)).map(x=>line(x.code+" · "+x.title)).join(""))+
        chips(go("timeline","查看历代脉络")+link("basis","回看作者决定"));}}));
    return db.records.claims.map(r=>({ref:r.code,title:r.title,meta:r.code+"　·　"+r.status.replace("working","工作稿"),body:r,draw:()=>claim(r)}));
  }

  pane.innerHTML='<div class="rx"><div class="rx-top"><h1>研究与论证</h1><input type="search" placeholder="在本栏查找" aria-label="在本栏查找"></div>'+
    '<div class="rx-nav">'+Object.entries(tabs).map(([k,s])=>'<button data-rxtab="'+k+'">'+s+'</button>').join("")+
    '</div><div class="rx-split"></div></div>';
  const input=pane.querySelector("input"), split=pane.querySelector(".rx-split");
  function show(i){
    selected[tab]=i;
    actions=[];
    split.querySelectorAll("[data-row]").forEach(b=>b.setAttribute("aria-pressed",+b.dataset.row===i));
    split.querySelector(".rx-card").innerHTML=renderers[i].draw();
    pane.scrollTop=0;
  }
  function render(ref=""){
    if(!db) return;
    pane.querySelectorAll("[data-rxtab]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.rxtab===tab));
    renderers=entries();
    const q=input.value.trim().toLowerCase();
    const rows=renderers.map((r,i)=>({r,i})).filter(({r})=>JSON.stringify(r).toLowerCase().includes(q));
    const matched=rows.find(({r})=>ref && r.ref===ref)||rows.find(({r})=>ref && r.ref===chinese[ref]);
    const pick=matched||(ref?rows[0]:rows.find(({i})=>i===selected[tab]))||rows[0];
    if(!pick){
      split.innerHTML=brief(q?"未找到匹配记录。":"本项目暂无这类记录。");
      return;
    }
    split.innerHTML='<div class="rx-list">'+rows.map(({r,i})=>'<button data-row="'+i+'"><small>'+text(r.meta)+
      '</small><span>'+text(r.title)+'</span></button>').join("")+'</div><article class="rx-card"></article>';
    show(pick.i);
    if(ref && !matched && tab==="profile") split.querySelector(".rx-card").insertAdjacentHTML("afterbegin",
      note("没有匹配的章节档案。下面显示首条可用记录，供另行选择。"));
    const list=split.querySelector(".rx-list"), chosen=list.querySelector('[aria-pressed="true"]');
    list.scrollTop=Math.max(0,chosen.offsetTop-list.clientHeight/2);
  }
  function choose(key,ref=""){
    tab=key;input.value="";
    history.replaceState(null,"","#research/"+tab);
    render(ref);
  }
  input.oninput=()=>render();
  pane.onclick=e=>{
    const b=e.target.closest("button");
    if(!b) return;
    const d=b.dataset;
    if(d.rxtab) choose(d.rxtab);
    else if(d.row!=null) show(+d.row);
    else if(d.act!=null) actions[+d.act]();
  };
  document.addEventListener("click",e=>{
    const b=e.target.closest("[data-study]");
    if(!b) return;
    let key=b.dataset.study;
    pending=b.dataset.code||"";
    if(key==="chapter"){
      const active=currentMs()?.sections.find(s=>s.id===state.activeSectionId);
      const raw=currentSections().find(s=>s.key===active?.key);
      pending=chapter(raw)||"unknown";
      key="profile";
    }
    history.replaceState(null,"","#research/"+key);
    switchView("research");
  });
  window.addEventListener("hashchange",()=>{
    if(/^#research(\/|$)/.test(location.hash)) switchView("research");
    else if(location.hash==="#overview") switchView("overview");
  });
  return async function(){
    const id=++generation;
    const key=location.hash.split("/")[1], ref=pending;
    pending="";
    if(Object.hasOwn(tabs,key)) tab=key;
    const request=async url=>{
      const res=await fetch(url,{cache:"no-store",headers:{"X-SPV-Token":LIVE.csrf_token}});
      if(!res.ok) throw Error();
      return res.json();
    };
    db=null;
    split.innerHTML=brief("正在读取项目记录…");
    try {
      const [data,library]=await Promise.all([request("/api/research"),request("/api/learning").catch(()=>null)]);
      if(id!==generation || state.view!=="research") return;
      db=data;lib=library||{cards:[],sections:[]};
      choose(tab,ref);
    } catch (_) {
      if(id===generation) split.innerHTML=brief("无法读取研究记录，请刷新实时看板。");
    }
  };
})();
