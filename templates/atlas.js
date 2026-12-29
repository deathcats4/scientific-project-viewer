// Injected only by the localhost server. No personal reference-atlas records in offline/share HTML.
// Clean 3-pane Reference Learning Knowledge Base (Eagle / Mobbin / Readwise Reader progressive disclosure):
// Single compact top bar + Left faceted rail + Clean visual center + On-demand right inspector.
if (LIVE && !DATA.share_mode) openAtlas = (function () {
  const area = document.createElement("section");
  area.id = "view-atlas";
  area.className = "view-pane";
  const anchor = document.getElementById("view-learning") || document.getElementById("view-files");
  if (anchor) anchor.after(area);

  const css = document.createElement("style");
  css.textContent = [
    "#view-atlas{display:none;flex-direction:column;height:100%;overflow:hidden;background:var(--bg-app);color:var(--ink)}",
    "#view-atlas.is-active{display:flex}",
    "#view-atlas [hidden]{display:none!important}",
    ".kb-bar{flex:none;height:48px;padding:0 16px;background:var(--bg-paper);border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;gap:12px}",
    ".kb-seg{display:inline-flex;background:var(--bg-subtle);padding:3px;border-radius:7px;gap:2px;flex:none}",
    ".kb-seg button{border:0;background:transparent;color:var(--ink-2);padding:4px 12px;border-radius:5px;font-size:12.5px;font-weight:600;cursor:pointer;white-space:nowrap}",
    ".kb-seg button.is-active{background:var(--bg-paper);color:var(--accent);box-shadow:0 1px 2px rgba(18,38,56,.08)}",
    ".kb-search{flex:1;max-width:360px;min-width:140px;border:1px solid var(--line-strong);border-radius:6px;background:var(--bg-rail);padding:5px 10px;font:inherit;font-size:12.5px;color:var(--ink)}",
    ".kb-search:focus{outline:2px solid #9ab3c7;background:var(--bg-paper)}",
    ".kb-right-tools{display:flex;align-items:center;gap:8px;flex:none}",
    ".kb-body{flex:1;min-height:0;display:flex;overflow:hidden}",
    /* Left facet rail (Mobbin-style live counts) */
    ".kb-rail{width:212px;flex:none;background:var(--bg-rail);border-right:1px solid var(--line);overflow-y:auto;padding:12px 10px 24px;display:flex;flex-direction:column;gap:14px}",
    ".kb-rail-title{font-size:11px;font-weight:700;letter-spacing:.4px;color:var(--ink-3);padding:0 8px 4px;display:flex;justify-content:space-between;align-items:center}",
    ".kb-facet{display:flex;align-items:center;justify-content:space-between;gap:6px;width:100%;padding:6px 8px;border:0;border-radius:6px;background:transparent;color:var(--ink-2);font-size:12.5px;cursor:pointer;text-align:left}",
    ".kb-facet:hover{background:var(--bg-subtle);color:var(--ink)}",
    ".kb-facet.is-active{background:var(--accent-soft);color:var(--accent);font-weight:600}",
    ".kb-facet.is-zero{opacity:.42}",
    ".kb-facet-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}",
    ".kb-facet-cnt{font-family:var(--font-mono);font-size:11px;color:var(--ink-3);flex:none}",
    ".kb-facet.is-active .kb-facet-cnt{color:var(--accent)}",
    ".kb-rail details summary{list-style:none;cursor:pointer;font-size:11px;font-weight:700;letter-spacing:.4px;color:var(--ink-3);padding:4px 8px;user-select:none}",
    ".kb-rail details summary::-webkit-details-marker{display:none}",
    /* Center main canvas (Eagle-style minimal cards / Readwise-style text stream) */
    ".kb-main{flex:1;min-width:0;overflow-y:auto;padding:16px 20px 44px}",
    ".kb-status-line{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px;font-size:12px;color:var(--ink-3)}",
    ".kb-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}",
    ".kb-card{background:var(--bg-paper);border:1.5px solid var(--line);border-radius:8px;overflow:hidden;cursor:pointer;transition:border-color .12s,box-shadow .12s;display:flex;flex-direction:column}",
    ".kb-card:hover{border-color:#9ab3c7;box-shadow:0 4px 12px rgba(18,38,56,.06)}",
    ".kb-card.is-selected{border-color:var(--accent);box-shadow:0 0 0 2px rgba(30,58,95,.14)}",
    ".kb-thumb{height:178px;background:#fcfcfd;display:flex;align-items:center;justify-content:center;padding:8px;overflow:hidden}",
    ".kb-thumb img{max-width:100%;max-height:100%;object-fit:contain;display:block}",
    ".kb-card-foot{padding:7px 10px;border-top:1px solid #f0eeea;display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:12px;background:var(--bg-paper)}",
    ".kb-card-lbl{font-weight:600;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}",
    ".kb-card-venue{font-size:11px;color:var(--ink-3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:52%}",
    ".kb-star{color:#c07a00}",
    ".kb-empty{grid-column:1/-1;padding:44px 20px;text-align:center;background:var(--bg-paper);border:1px dashed var(--line-strong);border-radius:8px;color:var(--ink-3);font-size:13px}",
    /* Text hits (clean reading stream) */
    ".kb-hit-list{display:flex;flex-direction:column;gap:10px;max-width:860px}",
    ".kb-hit{background:var(--bg-paper);border:1px solid var(--line);border-radius:8px;padding:14px 16px}",
    ".kb-hit-head{display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:12px;color:var(--ink-3);margin-bottom:6px;flex-wrap:wrap}",
    ".kb-hit-head strong{color:var(--ink)}",
    ".kb-hit-text{font-size:13.5px;line-height:1.78;color:var(--ink);white-space:pre-wrap;overflow-wrap:anywhere}",
    ".kb-hit mark{background:#fef3c7;color:inherit;padding:0 2px;border-radius:2px}",
    /* Right inspector drawer (progressive disclosure) */
    ".kb-insp{width:350px;flex:none;background:var(--bg-paper);border-left:1px solid var(--line);overflow-y:auto;padding:14px 16px 32px;display:flex;flex-direction:column;gap:12px}",
    ".kb-insp-head{display:flex;align-items:center;justify-content:space-between;gap:8px;padding-bottom:8px;border-bottom:1px solid var(--line)}",
    ".kb-insp-img{background:#fafbfd;border:1px solid var(--line);border-radius:6px;padding:8px;text-align:center;cursor:zoom-in}",
    ".kb-insp-img img{max-width:100%;max-height:230px;object-fit:contain;display:block;margin:0 auto}",
    ".kb-meta-row{font-size:12px;color:var(--ink-3);line-height:1.55}",
    ".kb-cap-box{font-size:12.5px;color:var(--ink-2);line-height:1.6;background:var(--bg-rail);border:1px solid var(--line);border-radius:6px;padding:9px 10px;max-height:130px;overflow-y:auto}",
    ".kb-form label{display:block;font-size:12px;color:var(--ink-2);margin:8px 0}",
    ".kb-form select,.kb-form textarea,.kb-form input[type=text]{width:100%;margin-top:3px;font:inherit;font-size:12.5px;border:1px solid var(--line-strong);border-radius:5px;padding:5px 8px;background:var(--bg-paper);color:var(--ink)}",
    ".kb-qbox{border:1px solid var(--line);border-radius:7px;padding:9px 10px;background:var(--bg-rail);margin:8px 0}",
    ".kb-qbox.is-flagged{border-color:#e5b982;background:#fef6e4}",
    ".kb-qpills{display:flex;gap:5px;flex-wrap:wrap;margin-top:6px}",
    ".kb-qpills button{border:1px solid var(--line-strong);background:var(--bg-paper);color:var(--ink-2);border-radius:5px;padding:3px 8px;font-size:11.5px;cursor:pointer}",
    ".kb-qpills button.is-active{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}",
    ".kb-qpills button.is-warn.is-active{background:#b45309;border-color:#b45309;color:#fff}",
    ".kb-flag-tag{font-size:10.5px;padding:1px 5px;border-radius:4px;background:#fef6e4;color:#92400e;border:1px solid #f0c987}",
    ".kb-note-card{padding:10px 0;border-bottom:1px solid var(--line)}",
    ".kb-note-card:last-child{border-bottom:0}",
    "#at-zoom-dlg{width:min(92vw,1120px);max-height:92vh;padding:16px;border:1px solid var(--line);border-radius:10px;background:var(--bg-paper)}",
    "#at-zoom-dlg::backdrop{background:rgba(16,32,48,.52)}",
    "#at-zoom-dlg img{max-width:100%;max-height:80vh;display:block;margin:10px auto 0;object-fit:contain}",
    "#at-note-dlg{width:min(500px,94vw);padding:20px;border:1px solid var(--line);border-radius:9px}",
    "#at-note-dlg::backdrop{background:rgba(16,32,48,.42)}",
    "@media(max-width:960px){.kb-rail{width:176px}.kb-insp{width:290px}}",
    "@media(max-width:740px){.kb-body{flex-direction:column}.kb-rail{width:100%;max-height:130px;border-right:0;border-bottom:1px solid var(--line)}.kb-insp{width:100%;border-left:0;border-top:1px solid var(--line)}}"
  ].join("\n");
  document.head.append(css);

  area.innerHTML = [
    '<div class="kb-bar">',
    '  <div class="kb-seg" id="at-mode-seg">',
    '    <button type="button" data-sub="figures" class="is-active">参考图鉴</button>',
    '    <button type="button" data-sub="text">样刊写法与原句</button>',
    '  </div>',
    '  <input id="at-q" class="kb-search" type="search" placeholder="筛选图题、画法要点或文献名…">',
    '  <div class="kb-right-tools">',
    '    <div class="kb-seg" id="at-scope-seg" hidden>',
    '      <button type="button" data-scope="venue" id="at-scope-venue" class="is-active">本刊</button>',
    '      <button type="button" data-scope="all">全部知识库</button>',
    '    </div>',
    '    <button type="button" class="toggle-pill" id="at-star-btn">★ 精选</button>',
    '    <button type="button" class="btn-ghost" id="at-goto-profile" title="查看本稿 VENUE-PROFILE.md 样刊统计">本稿样刊统计</button>',
    '    <button type="button" class="btn-ghost" id="at-reload" title="刷新参考知识库">↻</button>',
    '  </div>',
    '</div>',
    '<div class="kb-body">',
    '  <aside class="kb-rail" id="at-rail"></aside>',
    '  <section class="kb-main" id="at-main">',
    '    <div class="kb-status-line"><span id="at-status-left">正在加载参考知识库…</span><span id="at-status-right"></span></div>',
    '    <div class="kb-grid" id="at-grid"></div>',
    '    <div class="kb-hit-list" id="at-hits" hidden></div>',
    '  </section>',
    '  <aside class="kb-insp" id="at-insp" hidden></aside>',
    '</div>'
  ].join("\n");

  const zoomDlg = document.createElement("dialog");
  zoomDlg.id = "at-zoom-dlg";
  zoomDlg.innerHTML = '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px"><strong id="at-z-title"></strong><button type="button" class="btn-ghost" id="at-z-close">关闭</button></div><img id="at-z-img" alt="原图放大">';
  document.body.append(zoomDlg);

  const noteDlg = document.createElement("dialog");
  noteDlg.id = "at-note-dlg";
  noteDlg.innerHTML = [
    '<form class="kb-form" id="at-n-form"><h3 style="margin:0 0 8px;font-size:15px">沉淀一条期刊写法结论</h3>',
    '<label>期刊名<input type="text" id="at-n-venue" required placeholder="如：古地理学报 或 Ore Geology Reviews"></label>',
    '<label>适用章节<select id="at-n-sec"></select></label>',
    '<label>核查的问题<input type="text" id="at-n-q" required placeholder="如：讨论中如何给出古气候指标范围？"></label>',
    '<label>查证结论<textarea id="at-n-find" required rows="3" placeholder="用一句实话写清样刊做法与适用条件"></textarea></label>',
    '<label>原文依据（每行一条）<textarea id="at-n-ev" rows="2" placeholder="如：E10_Zhang_2022 p10 5.1 Paleoclimate"></textarea></label>',
    '<p id="at-n-msg" style="font-size:12px;color:var(--del-ink)" role="alert"></p>',
    '<div style="display:flex;gap:8px;margin-top:12px"><button type="submit" class="btn-primary">保存</button><button type="button" class="btn-ghost" id="at-n-close">取消</button></div></form>'
  ].join("\n");
  document.body.append(noteDlg);

  const $ = id => document.getElementById(id);
  let stateData = null;
  let activeSub = "figures"; // "figures" | "text"
  let selectedFam = "";
  let selectedVenue = "";
  let selectedSection = "";
  let starOnly = false;
  let showFlaggedOnly = false;
  let matchedProjectVenue = "";
  let scopeMode = "venue"; // "venue" | "all"
  let scopeInited = false;
  let selectedFigId = "";
  let textHits = [];
  let textSearched = false;
  let textTimer = null;
  const imgCache = new Map();

  function cleanVenue(raw) {
    return String(raw || "").replace(/[《》<>「」『』\[\]()（）]/g, "").trim();
  }

  function matchProjectVenue(venues) {
    const target = cleanVenue(DATA && DATA.venue);
    if (!target || !venues.length) return "";
    const low = target.toLowerCase();
    return venues.find(v => cleanVenue(v).toLowerCase() === low)
      || venues.find(v => {
        const cv = cleanVenue(v).toLowerCase();
        return cv && (cv.includes(low) || low.includes(cv));
      }) || "";
  }

  function effectiveVenue() {
    if (scopeMode === "venue" && matchedProjectVenue) return matchedProjectVenue;
    return selectedVenue;
  }

  async function loadImgUrl(url) {
    if (!url) return "";
    if (imgCache.has(url)) return imgCache.get(url);
    const res = await fetch(url, { headers: { "X-SPV-Token": LIVE.csrf_token } });
    if (!res.ok) return "";
    const blob = await res.blob();
    const obj = URL.createObjectURL(blob);
    imgCache.set(url, obj);
    return obj;
  }

  function filteredFigures(ignoreFam) {
    if (!stateData) return [];
    const venue = effectiveVenue();
    const q = $("at-q").value.trim().toLowerCase();
    const terms = q ? q.split(/\s+/).filter(Boolean) : [];
    return (stateData.figures || []).filter(f => {
      const qs = f.quality_status || "ok";
      if (showFlaggedOnly) {
        if (qs === "ok") return false;
      } else {
        if (qs !== "ok") return false;
      }
      if (venue && f.venue !== venue) return false;
      if (!ignoreFam && !showFlaggedOnly && selectedFam && f.family !== selectedFam) return false;
      if (starOnly && !f.starred) return false;
      if (terms.length) {
        const blob = [f.label, f.caption, f.summary, f.good_for, f.avoid, f.quality_note, f.source_filename, f.venue, f.family].join(" ").toLowerCase();
        if (!terms.every(t => blob.includes(t))) return false;
      }
      return true;
    });
  }

  function flaggedInScopeCount() {
    if (!stateData) return 0;
    const venue = effectiveVenue();
    return (stateData.figures || []).filter(f => (f.quality_status || "ok") !== "ok" && (!venue || f.venue === venue)).length;
  }

  function renderRail() {
    if (!stateData) return;
    const rail = $("at-rail");
    const venues = Object.keys(stateData.venue_counts || {}).sort();
    const curVenue = effectiveVenue();

    if (activeSub === "figures") {
      const fams = stateData.families || {};
      const wasFlagged = showFlaggedOnly;
      showFlaggedOnly = false;
      const baseFigs = filteredFigures(true);
      showFlaggedOnly = wasFlagged;
      const counts = {};
      baseFigs.forEach(f => { counts[f.family || "unclassified"] = (counts[f.family || "unclassified"] || 0) + 1; });

      let html = '<div><div class="kb-rail-title"><span>图型分类</span><span>' + baseFigs.length + '</span></div>';
      html += '<button type="button" class="kb-facet' + (!showFlaggedOnly && !selectedFam ? ' is-active' : '') + '" data-fam=""><span class="kb-facet-name">全部图型</span><span class="kb-facet-cnt">' + baseFigs.length + '</span></button>';
      Object.entries(fams).forEach(([k, lbl]) => {
        const n = counts[k] || 0;
        if (!n && (selectedFam !== k || showFlaggedOnly)) return;
        html += '<button type="button" class="kb-facet' + (!showFlaggedOnly && selectedFam === k ? ' is-active' : '') + (n === 0 ? ' is-zero' : '') + '" data-fam="' + esc(k) + '"><span class="kb-facet-name">' + esc(lbl) + '</span><span class="kb-facet-cnt">' + n + '</span></button>';
      });
      html += '</div>';

      const flagCnt = flaggedInScopeCount();
      html += '<div style="border-top:1px solid var(--line);padding-top:10px"><div class="kb-rail-title"><span>质量核查</span></div>';
      html += '<button type="button" class="kb-facet' + (showFlaggedOnly ? ' is-active' : '') + (flagCnt === 0 && !showFlaggedOnly ? ' is-zero' : '') + '" data-flagged="1"><span class="kb-facet-name">⚠ 待重裁 / 已隐藏</span><span class="kb-facet-cnt">' + flagCnt + '</span></button>';
      html += '</div>';

      if (scopeMode === "all" || !matchedProjectVenue) {
        html += '<details open><summary>按期刊筛选 (' + venues.length + ')</summary>';
        html += '<button type="button" class="kb-facet' + (!selectedVenue ? ' is-active' : '') + '" data-venue=""><span class="kb-facet-name">全部期刊</span><span class="kb-facet-cnt">' + stateData.paper_count + '</span></button>';
        venues.forEach(v => {
          html += '<button type="button" class="kb-facet' + (selectedVenue === v ? ' is-active' : '') + '" data-venue="' + esc(v) + '"><span class="kb-facet-name">' + esc(v) + '</span><span class="kb-facet-cnt">' + (stateData.venue_counts[v] || 0) + '</span></button>';
        });
        html += '</details>';
      }
      rail.innerHTML = html;
    } else {
      const secs = stateData.sections || {};
      let html = '<div><div class="kb-rail-title"><span>按章节浏览</span></div>';
      html += '<button type="button" class="kb-facet' + (!selectedSection ? ' is-active' : '') + '" data-sec=""><span class="kb-facet-name">全部章节</span></button>';
      Object.entries(secs).forEach(([k, lbl]) => {
        html += '<button type="button" class="kb-facet' + (selectedSection === k ? ' is-active' : '') + '" data-sec="' + esc(k) + '"><span class="kb-facet-name">' + esc(lbl) + '</span></button>';
      });
      html += '</div>';

      if (scopeMode === "all" || !matchedProjectVenue) {
        html += '<details open><summary>按期刊筛选 (' + venues.length + ')</summary>';
        html += '<button type="button" class="kb-facet' + (!curVenue ? ' is-active' : '') + '" data-venue=""><span class="kb-facet-name">全部期刊</span><span class="kb-facet-cnt">' + stateData.paper_count + '</span></button>';
        venues.forEach(v => {
          html += '<button type="button" class="kb-facet' + (curVenue === v ? ' is-active' : '') + '" data-venue="' + esc(v) + '"><span class="kb-facet-name">' + esc(v) + '</span><span class="kb-facet-cnt">' + (stateData.venue_counts[v] || 0) + '</span></button>';
        });
        html += '</details>';
      }
      rail.innerHTML = html;
    }
  }

  function renderFigureGrid() {
    const list = filteredFigures(false);
    const curVenue = effectiveVenue();
    const qLabels = { cropped_short: "裁缺", cropped_extra: "裁多", hidden: "隐藏" };
    $("at-grid").hidden = false;
    $("at-hits").hidden = true;
    $("at-status-left").textContent = (showFlaggedOnly ? "待重裁 / 已隐藏 · " : (curVenue ? ("期刊：" + curVenue + " · ") : "全部知识库 · ")) + list.length + " 张图件";
    $("at-status-right").textContent = showFlaggedOnly ? "以下图件已从默认画廊与 Agent 检索中排除，可点击恢复或复制重裁任务" : (selectedFigId ? "点击其他图卡可原地切换右侧详情" : "点击任意图卡在右侧查看完整图题、标注或反馈裁剪问题");

    const grid = $("at-grid");
    grid.innerHTML = "";
    if (!list.length) {
      grid.innerHTML = '<div class="kb-empty">' + (showFlaggedOnly ? "当前没有标记为待重裁或已隐藏的图件。" : "当前筛选下没有图件。可切换右上角「全部知识库」或放宽左侧图型筛选。") + '</div>';
      return;
    }

    list.slice(0, 80).forEach(fig => {
      const card = document.createElement("article");
      card.className = "kb-card" + (fig.figure_id === selectedFigId ? " is-selected" : "");
      card.dataset.figId = fig.figure_id;
      const qBadge = (fig.quality_status && fig.quality_status !== "ok")
        ? ('<span class="kb-flag-tag">' + esc(qLabels[fig.quality_status] || fig.quality_status) + '</span>')
        : ('<span class="kb-card-venue">' + esc(fig.venue || "") + '</span>');
      card.innerHTML = [
        '<div class="kb-thumb"><span style="font-size:11.5px;color:var(--ink-3)">加载中…</span></div>',
        '<div class="kb-card-foot">',
        '  <span class="kb-card-lbl">' + (fig.starred ? '<span class="kb-star">★ </span>' : '') + esc(fig.label || "图") + '</span>',
        '  ' + qBadge,
        '</div>'
      ].join("");
      card.onclick = () => selectFigure(fig);
      grid.append(card);

      if (fig.image_url) {
        loadImgUrl(fig.image_url).then(obj => {
          const box = card.querySelector(".kb-thumb");
          if (!box || !box.isConnected) return;
          if (obj) {
            const img = document.createElement("img");
            img.src = obj;
            img.alt = fig.label || "figure";
            box.replaceChildren(img);
          } else {
            box.innerHTML = '<span style="font-size:11.5px;color:var(--ink-3)">不可预览</span>';
          }
        });
      }
    });
  }

  async function selectFigure(fig) {
    selectedFigId = fig ? fig.figure_id : "";
    $("at-grid").querySelectorAll(".kb-card").forEach(c => c.classList.toggle("is-selected", c.dataset.figId === selectedFigId));
    const insp = $("at-insp");
    if (!fig) {
      insp.hidden = true;
      insp.innerHTML = "";
      return;
    }
    const fams = stateData.families || {};
    const famOpts = Object.entries(fams).map(([k, lbl]) => '<option value="' + esc(k) + '"' + (k === (fig.family || "unclassified") ? ' selected' : '') + '>' + esc(lbl) + '</option>').join("");
    let curQuality = fig.quality_status || "ok";
    const qDefs = [
      ["ok", "正常可用", false],
      ["cropped_short", "裁缺", true],
      ["cropped_extra", "裁多", true],
      ["hidden", "隐藏", true]
    ];
    const qPills = qDefs.map(([k, lbl, warn]) =>
      '<button type="button" data-qstatus="' + k + '" class="' + (warn ? 'is-warn ' : '') + (curQuality === k ? 'is-active' : '') + '">' + lbl + '</button>'
    ).join("");
    insp.hidden = false;
    insp.innerHTML = [
      '<div class="kb-insp-head">',
      '  <strong style="font-size:13.5px">' + esc(fig.label || "图") + ' · p' + esc(String(fig.pdf_page || "?")) + '</strong>',
      '  <div style="display:flex;gap:6px"><button type="button" class="btn-ghost btn-xs" id="at-i-copy">复制路径</button><button type="button" class="btn-ghost btn-xs" id="at-i-close">✕</button></div>',
      '</div>',
      '<div class="kb-insp-img" id="at-i-img-box" title="点击放大查看原图"><img id="at-i-img" alt="图件预览"></div>',
      '<div class="kb-meta-row"><strong>' + esc(fig.venue || "未标期刊") + '</strong><br>' + esc(fig.source_filename || "") + '</div>',
      '<div class="kb-cap-box">' + esc((fig.caption || "无图题记录").replace(/\s+/g, " ")) + '</div>',
      '<form class="kb-form" id="at-i-form">',
      '  <div class="kb-qbox' + (curQuality !== "ok" ? ' is-flagged' : '') + '" id="at-i-qbox">',
      '    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px"><span style="font-size:12px;font-weight:600;color:var(--ink)">裁剪质量反馈</span><button type="button" class="btn-ghost btn-xs" id="at-i-recrop"' + (curQuality === "ok" ? ' hidden' : '') + '>复制重裁任务</button></div>',
      '    <div class="kb-qpills" id="at-i-qpills">' + qPills + '</div>',
      '    <input type="text" id="at-i-qnote" value="' + esc(fig.quality_note || "") + '" placeholder="可选备注：如顶部漏图例、多裁正文4行、含页眉…" style="margin-top:6px"' + (curQuality === "ok" && !fig.quality_note ? ' hidden' : '') + '>',
      '  </div>',
      '  <label>图型归类<select id="at-i-fam">' + famOpts + '</select></label>',
      '  <label style="display:flex;align-items:center;gap:6px"><input type="checkbox" id="at-i-star"' + (fig.starred ? ' checked' : '') + '> 标为精选范例</label>',
      '  <label>结构简述<textarea id="at-i-sum" rows="2" placeholder="如：2×2 散点判别图，顶部共用图例">' + esc(fig.summary || "") + '</textarea></label>',
      '  <label>借鉴要点<textarea id="at-i-good" rows="2" placeholder="如：顶底交替刻度、无框图例">' + esc(fig.good_for || "") + '</textarea></label>',
      '  <label>避坑提醒<textarea id="at-i-avoid" rows="2" placeholder="如：避免旧版外框或过密字号">' + esc(fig.avoid || "") + '</textarea></label>',
      '  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:8px"><button type="submit" class="btn-primary">保存标注</button><span id="at-i-msg" style="font-size:11.5px;color:var(--ink-3)"></span></div>',
      '</form>'
    ].join("");

    $("at-i-qpills").onclick = e => {
      const b = e.target.closest("button[data-qstatus]");
      if (!b) return;
      curQuality = b.dataset.qstatus;
      $("at-i-qpills").querySelectorAll("button").forEach(x => x.classList.toggle("is-active", x === b));
      $("at-i-qbox").classList.toggle("is-flagged", curQuality !== "ok");
      $("at-i-recrop").hidden = curQuality === "ok";
      $("at-i-qnote").hidden = curQuality === "ok" && !$("at-i-qnote").value.trim();
    };
    $("at-i-recrop").onclick = () => {
      const qMap = (stateData && stateData.quality_statuses) || {};
      const lines = [
        "[参考知识库 · 图件重裁反馈]",
        "- figure_id: " + (fig.figure_id || ""),
        "- paper_id: " + (fig.paper_id || ""),
        "- 期刊/文献: " + (fig.venue || "-") + " · " + (fig.source_filename || ""),
        "- PDF 路径: " + (fig.source_pdf || "(未知)"),
        "- 页码/图号: p" + (fig.pdf_page || "?") + " · " + (fig.label || ""),
        "- 问题类型: " + (qMap[curQuality] || curQuality),
        "- 补充说明: " + ($("at-i-qnote").value.trim() || "请核对原页重新裁切该图，确保图例/边框完整且不含正文或页眉。")
      ];
      navigator.clipboard?.writeText(lines.join("\n")).then(() => { $("at-i-msg").textContent = "已复制重裁任务，可直接发给 Agent 处理"; });
    };
    $("at-i-close").onclick = () => selectFigure(null);
    $("at-i-copy").onclick = () => {
      if (!fig.abs_path) return;
      navigator.clipboard?.writeText(fig.abs_path).then(() => { $("at-i-msg").textContent = "已复制 PNG 路径"; });
    };
    $("at-i-img-box").onclick = () => {
      const src = $("at-i-img").src;
      if (!src) return;
      $("at-z-title").textContent = (fig.venue ? fig.venue + " · " : "") + (fig.label || "") + " (p" + (fig.pdf_page || "?") + ")";
      $("at-z-img").src = src;
      zoomDlg.showModal();
    };
    $("at-i-form").onsubmit = async e => {
      e.preventDefault();
      $("at-i-msg").textContent = "保存中…";
      const res = await fetch("/api/atlas", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-SPV-Token": LIVE.csrf_token },
        body: JSON.stringify({
          action: "annotate_figure",
          paper_id: fig.paper_id,
          figure_id: fig.figure_id,
          family: $("at-i-fam").value,
          starred: $("at-i-star").checked,
          summary: $("at-i-sum").value,
          good_for: $("at-i-good").value,
          avoid: $("at-i-avoid").value,
          quality_status: curQuality,
          quality_note: $("at-i-qnote").value
        })
      });
      if (!res.ok) { $("at-i-msg").textContent = "保存失败"; return; }
      $("at-i-msg").textContent = curQuality === "ok" ? "已保存" : "已标记并从默认画廊排除";
      if (!showFlaggedOnly && curQuality !== "ok") selectedFigId = "";
      await refresh();
    };

    if (fig.image_url) {
      const obj = await loadImgUrl(fig.image_url);
      if (obj && selectedFigId === fig.figure_id && $("at-i-img")) {
        $("at-i-img").src = obj;
      }
    }
  }

  function highlightText(raw, query) {
    let out = esc(raw || "");
    const terms = (query || "").trim().split(/\s+/).filter(t => t.length >= 2);
    terms.forEach(t => {
      const safe = t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      out = out.replace(new RegExp(safe, "gi"), m => "<mark>" + m + "</mark>");
    });
    return out;
  }

  function renderVenueNotesInspector() {
    const insp = $("at-insp");
    const curVenue = effectiveVenue();
    const notes = (stateData && stateData.venue_notes || []).filter(n => {
      if (curVenue && n.venue !== curVenue) return false;
      if (selectedSection && n.section !== selectedSection) return false;
      return true;
    });
    insp.hidden = false;
    let html = '<div class="kb-insp-head"><strong style="font-size:13.5px">已沉淀写法对照 (' + notes.length + ')</strong><button type="button" class="btn-ghost btn-xs" id="at-add-note">＋ 记一条</button></div>';
    if (!notes.length) {
      html += '<p style="font-size:12.5px;color:var(--ink-3);line-height:1.6">当前筛选下还没有沉淀写法笔记。在中间找到样刊原句后，点「＋ 记入写法本」即可沉淀下来长期复用。</p>';
    } else {
      const secs = stateData.sections || {};
      notes.forEach(n => {
        html += '<div class="kb-note-card">' +
          '<div style="font-size:11.5px;color:var(--ink-3)">' + esc(n.venue) + ' · ' + esc(secs[n.section] || n.section) + '</div>' +
          '<div style="font-weight:600;font-size:13px;margin:3px 0">' + esc(n.question) + '</div>' +
          '<div style="font-size:12.5px;color:var(--ink-2);line-height:1.6">' + esc(n.finding) + '</div>' +
          (n.evidence && n.evidence.length ? '<div style="font-size:11.5px;color:var(--ink-3);margin-top:4px">依据：' + esc(n.evidence.join("；")) + '</div>' : '') +
          '</div>';
      });
    }
    insp.innerHTML = html;
    $("at-add-note").onclick = () => openNoteDialog({ venue: curVenue || matchedProjectVenue || "", section: selectedSection || "discussion" });
  }

  function openNoteDialog(prefill) {
    const secs = (stateData && stateData.sections) || {};
    $("at-n-sec").innerHTML = Object.entries(secs).map(([k, lbl]) => '<option value="' + esc(k) + '">' + esc(lbl) + '</option>').join("");
    $("at-n-venue").value = prefill.venue || "";
    $("at-n-sec").value = prefill.section || "discussion";
    $("at-n-q").value = prefill.question || "";
    $("at-n-find").value = "";
    $("at-n-ev").value = prefill.evidence || "";
    $("at-n-msg").textContent = "";
    noteDlg.showModal();
  }

  async function runTextSearch() {
    if (!stateData) return;
    const venue = effectiveVenue();
    const q = $("at-q").value.trim();
    $("at-grid").hidden = true;
    $("at-hits").hidden = false;
    $("at-status-left").textContent = "检索样刊原文中…";
    $("at-status-right").textContent = "";
    renderVenueNotesInspector();

    const params = new URLSearchParams({ venue, section: selectedSection, q, limit: "25" });
    const res = await fetch("/api/atlas/text?" + params.toString(), { headers: { "X-SPV-Token": LIVE.csrf_token } });
    if (!res.ok) {
      $("at-status-left").textContent = "原文检索失败";
      return;
    }
    const data = await res.json();
    textHits = data.hits || [];
    textSearched = true;
    $("at-status-left").textContent = (venue ? ("期刊：" + venue + " · ") : "全部期刊 · ") + "检索 " + data.papers_searched + " 篇 → 命中 " + data.hit_count + " 段";
    $("at-status-right").textContent = "点左侧章节或输入关键词即时筛选";

    const box = $("at-hits");
    box.innerHTML = "";
    if (!textHits.length) {
      box.innerHTML = '<div class="kb-empty">未命中样刊段落。可切回“全部章节”、切换「全部知识库」或换个关键词。</div>';
      return;
    }
    textHits.forEach(h => {
      const card = document.createElement("article");
      card.className = "kb-hit";
      card.innerHTML = [
        '<div class="kb-hit-head">',
        '  <span><strong>' + esc(h.venue || "未标期刊") + '</strong> · ' + esc(h.source_filename) + ' · p' + esc(String(h.pdf_page)) + '</span>',
        '  <div style="display:flex;align-items:center;gap:8px"><span>' + esc(h.heading || h.section_key) + '</span><button type="button" class="btn-ghost btn-xs">＋ 记入写法本</button></div>',
        '</div>',
        '<div class="kb-hit-text">' + highlightText(h.text, q) + '</div>'
      ].join("");
      card.querySelector("button").onclick = () => openNoteDialog({
        venue: h.venue || venue,
        section: h.section_key || selectedSection || "other",
        question: q ? ("关于“" + q + "”的写法") : "",
        evidence: (h.source_filename || "") + " p" + h.pdf_page + " (" + (h.heading || h.section_key) + ")"
      });
      box.append(card);
    });
  }

  function renderAll() {
    if (!stateData) return;
    $("at-star-btn").hidden = activeSub !== "figures";
    $("at-star-btn").classList.toggle("is-active", starOnly);
    $("at-q").placeholder = activeSub === "figures" ? "筛选图题、画法要点或文献名…" : "输入关键词搜样刊原话（如：气候、TIMA、检出限）…";

    const scopeSeg = $("at-scope-seg");
    if (matchedProjectVenue) {
      scopeSeg.hidden = false;
      $("at-scope-venue").textContent = "本刊（" + matchedProjectVenue + "）";
      scopeSeg.querySelectorAll("button").forEach(b => b.classList.toggle("is-active", b.dataset.scope === scopeMode));
    } else {
      scopeSeg.hidden = true;
    }

    renderRail();
    if (activeSub === "figures") {
      renderFigureGrid();
      const found = selectedFigId ? (stateData.figures || []).find(f => f.figure_id === selectedFigId) : null;
      if (found) selectFigure(found);
      else selectFigure(null);
    } else {
      runTextSearch();
    }
  }

  async function refresh() {
    $("at-status-left").textContent = "正在读取参考知识库…";
    const res = await fetch("/api/atlas", { headers: { "X-SPV-Token": LIVE.csrf_token } });
    if (!res.ok) {
      $("at-status-left").textContent = "无法读取本地参考知识库";
      return;
    }
    stateData = await res.json();
    const venues = Object.keys(stateData.venue_counts || {}).sort();
    matchedProjectVenue = matchProjectVenue(venues);
    if (!scopeInited) {
      scopeInited = true;
      scopeMode = matchedProjectVenue ? "venue" : "all";
    }
    renderAll();
  }

  $("at-mode-seg").onclick = e => {
    const btn = e.target.closest("button[data-sub]");
    if (!btn || btn.dataset.sub === activeSub) return;
    activeSub = btn.dataset.sub;
    $("at-mode-seg").querySelectorAll("button").forEach(b => b.classList.toggle("is-active", b === btn));
    $("at-q").value = "";
    renderAll();
  };

  $("at-scope-seg").onclick = e => {
    const btn = e.target.closest("button[data-scope]");
    if (!btn || btn.dataset.scope === scopeMode) return;
    scopeMode = btn.dataset.scope;
    selectedVenue = "";
    selectedFigId = "";
    renderAll();
  };

  $("at-star-btn").onclick = () => {
    starOnly = !starOnly;
    renderAll();
  };

  $("at-goto-profile").onclick = () => {
    if (typeof openResearch === "function") {
      location.hash = "#research/profile";
      switchView("research");
    }
  };

  $("at-reload").onclick = refresh;

  $("at-rail").onclick = e => {
    const btn = e.target.closest(".kb-facet");
    if (!btn) return;
    if (btn.dataset.flagged !== undefined) {
      showFlaggedOnly = true;
      selectedFigId = "";
      renderAll();
    } else if (btn.dataset.fam !== undefined) {
      showFlaggedOnly = false;
      selectedFam = btn.dataset.fam;
      renderAll();
    } else if (btn.dataset.venue !== undefined) {
      selectedVenue = btn.dataset.venue;
      renderAll();
    } else if (btn.dataset.sec !== undefined) {
      selectedSection = btn.dataset.sec;
      renderAll();
    }
  };

  $("at-q").oninput = () => {
    if (activeSub === "figures") {
      renderRail();
      renderFigureGrid();
    } else {
      clearTimeout(textTimer);
      textTimer = setTimeout(runTextSearch, 260);
    }
  };
  $("at-q").onkeydown = e => {
    if (e.key === "Enter" && activeSub === "text") {
      e.preventDefault();
      clearTimeout(textTimer);
      runTextSearch();
    }
  };

  $("at-z-close").onclick = () => zoomDlg.close();
  $("at-n-close").onclick = () => noteDlg.close();
  $("at-n-form").onsubmit = async e => {
    e.preventDefault();
    const res = await fetch("/api/atlas", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-SPV-Token": LIVE.csrf_token },
      body: JSON.stringify({
        action: "save_venue_note",
        venue: $("at-n-venue").value,
        section: $("at-n-sec").value,
        question: $("at-n-q").value,
        finding: $("at-n-find").value,
        evidence: $("at-n-ev").value
      })
    });
    if (!res.ok) { $("at-n-msg").textContent = "保存失败，请检查必填项。"; return; }
    noteDlg.close();
    await refresh();
  };

  return function open() {
    if (location.hash !== "#atlas") history.replaceState(null, "", "#atlas");
    if (!stateData) refresh();
    else if (activeSub === "text" && !textSearched) runTextSearch();
  };
})();
