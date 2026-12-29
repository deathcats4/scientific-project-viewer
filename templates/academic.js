// Only injected into local, private viewers.
if (LIVE && !DATA.share_mode) openAcademic = (function(){
  const nav=document.getElementById("main-nav");
  nav.insertAdjacentHTML("beforeend",'<button class="nav-tab" data-view="academic">学术工具</button>');
  const pane=document.createElement("section");
  pane.id="view-academic"; pane.className="view-pane";
  document.getElementById("view-review").after(pane);
  const styles=document.createElement("style");
  styles.textContent=`
    #view-academic{overflow:auto;background:var(--bg-app);color:var(--ink);display:none}
    #view-academic.is-active{display:block}
    .aw{max-width:1230px;margin:auto;padding:25px 32px 70px;font-size:14px;line-height:1.7;overflow-wrap:anywhere}
    .aw h1,.aw h2,.aw h3,.aw p{margin:0}.aw h1{font-size:23px}.aw h2{font-size:17px;color:var(--accent)}.aw h3{font-size:14px}
    .aw small,.aw-muted{font-size:12.5px;color:var(--ink-3)}
    .aw-flex{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}
    .aw-main{display:grid;grid-template-columns:206px minmax(0,1fr) 292px;align-items:start;gap:22px;margin-top:22px}
    .aw-box{background:white;padding:19px 21px;border:1px solid var(--line);border-radius:7px}
    .aw button,.aw select,.aw textarea{font:inherit;color:inherit}
    .aw button,.aw summary{cursor:pointer}.aw summary{color:var(--accent);font-weight:500}
    .aw button{border:none;background:none;padding:5px 0;color:var(--accent)}
    .aw button:hover,.aw button:focus-visible{background:var(--accent-soft)}
    .aw .aw-pick{display:flex;width:100%;justify-content:space-between;align-items:center;text-align:left;border-bottom:1px solid var(--line);padding:13px 12px}
    .aw .aw-pick[aria-pressed=true]{box-shadow:inset 3px 0 var(--accent);background:var(--accent-soft);font-weight:bold}
    .aw .aw-copy{padding:7px 16px;background:var(--accent);border-radius:5px;color:white}
    .aw .aw-copy:is(:hover,:focus-visible){background:var(--accent);opacity:.89}
    .aw .aw-copy:disabled{opacity:.55;cursor:default}
    .aw .aw-link{padding:5px 10px;border:1px solid var(--line);border-radius:4px;font-size:13px}
    .aw input{accent-color:var(--accent)}.aw label{font-weight:600}
    .aw select,.aw textarea{width:100%;background:white;border:1px solid #cad1d7;padding:10px;border-radius:5px}
    .aw textarea{resize:vertical;min-height:95px;display:block;margin:10px 0}
    .aw select{padding:6px}.aw-tags{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
    .aw-tags span,.aw-tags b{display:inline-block;background:#eaf3ef;color:#285d51;border-radius:4px;padding:3px 7px;font-size:12.5px;font-weight:500}
    .aw-tags b{background:var(--accent-soft);color:var(--accent)}
    .aw-line{border-top:1px solid var(--line);padding-top:13px;margin-top:14px}
    .aw pre{font:inherit;font-size:13px;white-space:pre-wrap;overflow-wrap:anywhere;background:var(--bg-app);padding:12px}
    .aw .aw-tip{padding:12px;background:#f8f6ed;font-size:13px;margin:10px 0;color:#77592d}
    .aw .aw-status{color:#296d5e;font-size:13px}
    .aw .aw-sample{font-size:13px;line-height:1.65;margin-top:8px}.aw-sample strong{color:#296d5e;margin-right:9px}
    @media(max-width:1090px){.aw-main{grid-template-columns:180px minmax(0,1fr)}.aw-aside{grid-column:2}}
    @media(max-width:700px){.aw{padding:16px}.aw-main{display:block}.aw-box{margin:14px 0;padding:14px}.aw-menu{display:flex;overflow:auto}.aw .aw-pick{width:auto;gap:8px;flex:none}.aw .aw-pick[aria-pressed=true]{box-shadow:inset 0 -2px var(--accent)}}
  `;
  document.head.append(styles);
  const tasks={
    write:["写作与润色","重写讨论 4.4 前，先找出原稿要保留的判断和写法。给我修改建议和对照，先不改文件。"],
    review:["独立审稿","独立审稿，按重要性列出影响科学结论的问题，标出原文位置、证据和修改建议。只读。"],
    download:["文献下载","按我提供的 DOI、题录或文献清单下载全文。先核对已有 PDF，只补缺失的正文，列出已核实、待核实和未取得的文献。"],
    figure:["科研绘图","核对当前图件的分图标记、图例、坐标轴和正文引用，列出建议，保留原始数据。"],
    format:["排版与投稿","对照期刊格式和样刊，检查表注、表头、图注和首页位置。区分明确要求和样刊惯例。"],
    slides:["学术汇报","用当前稿件设计 10 分钟答辩汇报提纲，按页列出论点、数据和对应图件。"]
  };
  const aliases={"scansci-svg":"矢量图","easyplot":"数据绘图"};
  const previous={refs:"文献与引文",library:"Zotero 与全文",data:"数据分析"};
  pane.innerHTML='<div class="aw"><div class="aw-flex"><div><h1>学术工具</h1><p class="aw-muted" id="aw-sub"></p></div>'+
    '<div class="aw-flex"><button class="aw-link" data-awgo="learning">写作经验</button><button class="aw-link" data-awgo="research">研究与论证</button><button class="aw-link" id="aw-reload">刷新</button></div></div>'+
    '<div class="aw-main"><div class="aw-menu" id="aw-menu"></div><div class="aw-box"><div class="aw-flex"><h2 id="aw-title">准备任务</h2><button id="aw-reset">使用示例</button></div>'+
    '<textarea id="aw-task" rows="3" maxlength="3000" aria-label="任务说明"></textarea><select id="aw-tool" aria-label="选择本地工具"></select>'+
    '<div id="aw-result"></div><div class="aw-flex aw-line"><span class="aw-status" role="status" id="aw-msg"></span><button class="aw-copy" id="aw-copy">复制给 Agent</button></div></div>'+
    '<aside class="aw-aside"><div class="aw-box"><label><input id="aw-enable" type="checkbox" disabled> 本项目自动补充上下文</label><p class="aw-muted">需客户端加载并信任插件。关闭后仍可手动复制任务。</p>'+
    '<div class="aw-line"><h2>最近的插件记录</h2><div id="aw-log"></div></div></div></aside></div></div>';
  const el=id=>pane.querySelector("#aw-"+id);
  let group="write", data, seq=0, timer, handoff="";
  const cache={};
  async function api(body){
    const res=await fetch("/api/academic",{cache:"no-store",method:body?"POST":"GET",
      headers:{"X-SPV-Token":LIVE.csrf_token,"Content-Type":"application/json"},
      body:body?JSON.stringify(body):undefined});
    if(!res.ok) throw Error();
    return res.json();
  }
  const tags=(list,b="span")=>'<div class="aw-tags">'+list.map(v=>'<'+b+'>'+esc(v)+'</'+b+'>').join("")+'</div>';
  function log(){
    el("log").innerHTML=data.runs.length?data.runs.slice(0,8).map(r=>{
      const version=obj=>Object.values(obj||{}).map(v=>v[0]).sort((a,b)=>b-a)[0];
      const before=version(r.before),after=version(r.after);
      return '<div class="aw-line"><h3>'+esc(r.host==="codex"?"Codex":"Antigravity")+'　'+esc(r.groups.map(k=>tasks[k]?.[0]||previous[k]||"历史任务").join(" · "))+'</h3><small>'+
        esc(new Date(r.start).toLocaleString("zh-CN"))+'</small><p>已返回 '+r.rules.length+' 条参考'+(r.end?" · 本轮结束":"")+'</p>'+
        (before?'<small>主稿 v'+esc(String(before))+(after?' → v'+esc(String(after)):'')+'</small>':'')+tags(r.skills)+
        (r.rules.length?'<details><summary>查看当时提供的要求</summary>'+r.rules.map(t=>'<p class="aw-line">'+
          (t.type==="observed"?"文风参考 · ":"")+esc(t.text)+'</p>').join("")+'</details>':'')+'</div>';
    }).join("")+'<p class="aw-muted">仅记录插件返回和文件版本，不能证明模型采用了每条要求。</p>':
      '<p class="aw-tip">尚未收到客户端事件。这里的任务预览不会产生执行记录。</p>';
  }
  async function preview(){
    const id=++seq;
    const task=el("task").value.trim();
    handoff=""; el("copy").disabled=true; el("msg").textContent="";
    if(!task){el("result").innerHTML="";return;}
    try{
      const result=await api({group,tool:el("tool").value,task});
      if(id!==seq)return;
      if(result.limited){
        el("result").innerHTML='<p class="aw-tip">检测到材料限制，跳过自动补充。仅复制任务原文。</p>';
        handoff=task;
      }else{
        const hints=result.rules.filter(r=>r.type==="observed").length;
        handoff=task+"\n\n"+result.context;
        el("result").innerHTML='<div class="aw-line"><h3>本轮建议使用</h3>'+tags(result.skills)+
          (result.skills.length?"":'<p class="aw-tip">未找到本地入口，请核对工具安装目录。</p>')+
          (group==="download"?
            '<div class="aw-line"><h3>下载前准备</h3><p>在对话中附上 DOI、题录或清单。已有 PDF 时可以一并给出文件夹位置，避免重复下载。</p><small>本任务不附带写作偏好，不自动写入 Zotero。</small></div>':
            '<div class="aw-flex"><span>已选 '+(result.rules.length-hints)+' 条要求 · '+hints+' 条文风参考</span><button data-awgo="learning">调整要求 →</button></div>'+
            result.samples.map(s=>'<p class="aw-sample"><strong>'+esc(s.label)+'</strong>'+esc(s.text)+'</p>').join("")+
            (result.guides.length?'<div class="aw-line"><h3>建议查阅的项目记录</h3>'+tags(result.guides,"b")+
            '<small>仅列出存在的文件。请在对应项目里使用，复制内容包含本机路径和项目偏好。</small></div>':""))+'</div>'+
          '<details class="aw-line"><summary>预览完整任务</summary><pre>'+esc(handoff)+'</pre></details>';
      }
      el("copy").disabled=false;
    }catch(_){if(id===seq)el("msg").textContent="读取失败，请刷新重试。";}
  }
  function choose(key){
    group=key;
    el("menu").innerHTML=data.groups.map(g=>'<button class="aw-pick" data-aw="'+g.key+'" aria-pressed="'+(g.key===key)+'">'+esc(g.title)+'<small>'+g.tools.length+'</small></button>').join("");
    el("title").textContent=tasks[key][0];el("task").value=cache[key]??tasks[key][1];
    const options=data.groups.find(g=>g.key===key).tools;
    el("tool").hidden=options.length<2;
    el("tool").innerHTML='<option value="">根据任务推荐工具</option>'+options.map(n=>
      '<option value="'+esc(n)+'">'+esc((aliases[n]?aliases[n]+"　":"")+n+" · "+data.tools[n].scope)+'</option>').join("");
    preview();
  }
  async function load(){
    history.replaceState(null,"","#academic");
    el("enable").disabled=true;
    try{
      data=await api();
      el("sub").textContent=DATA.project_name+"　/　已找到 "+Object.keys(data.tools).length+" 个本地 Skill 入口 · 可预览任务，不自动改稿";
      el("enable").checked=data.enabled; el("enable").disabled=false;
      log();choose(group);
    }catch(_){el("msg").textContent="未能读取本机工具。";}
  }
  el("enable").onchange=async e=>{
    const input=e.target;input.disabled=true;
    try{data.enabled=(await api({enabled:input.checked})).enabled;}
    catch(_){input.checked=data.enabled;el("msg").textContent="未能保存本项目设置。";}
    finally{input.disabled=false;}
  };
  el("reload").onclick=load;
  el("task").oninput=()=>{cache[group]=el("task").value;seq++;handoff="";el("copy").disabled=true;clearTimeout(timer);timer=setTimeout(preview,220);};
  el("reset").onclick=()=>{delete cache[group];choose(group);};
  el("tool").onchange=preview;
  el("copy").onclick=async()=>{
    if(!handoff)return;
    try{await navigator.clipboard.writeText(handoff);el("msg").textContent="已复制，可粘贴到当前项目对话。";}
    catch(_){el("msg").textContent="请展开预览后手动复制。";}
  };
  pane.addEventListener("click",e=>{
    const button=e.target.closest("button");if(!button)return;
    if(button.dataset.aw)choose(button.dataset.aw);
    if(button.dataset.awgo)switchView(button.dataset.awgo);
  });
  window.addEventListener("hashchange",()=>{if(location.hash==="#academic")switchView("academic");});
  return load;
})();
