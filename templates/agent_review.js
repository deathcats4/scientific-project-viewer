// One explicitly selected paragraph. Nothing leaves the page until the author copies it.
if (LIVE && !DATA.share_mode) (function () {
  const dialog = document.createElement("dialog");
  dialog.id = "agent-review";
  dialog.className = "modal";
  dialog.innerHTML = `
    <div class="modal-head"><strong>单条批注交接</strong><button class="btn-ghost" id="ar-close">收起</button></div>
    <div class="modal-body">
      <div id="ar-scope"></div>
      <div class="comparison">
        <div><strong>原文</strong><pre id="ar-original"></pre></div>
        <div><strong>Agent 建议</strong><pre id="ar-suggestion">尚未收到</pre></div>
        <div><strong>磁盘正文</strong><pre id="ar-actual">尚未核对</pre></div>
      </div>
      <div role="status" id="ar-status"></div>
      <pre id="ar-extra" hidden></pre>
      <details open><summary>给 Agent 的完整请求，仅请求建议</summary><pre id="ar-request"></pre></details>
      <div class="actions"><button class="btn-primary" id="ar-copy">复制请求</button></div>
      <label>粘贴 Agent 返回的 JSON<textarea id="ar-reply" maxlength="64000"></textarea></label>
      <div class="actions">
        <button class="btn-primary" id="ar-import">核对回复</button>
        <button class="btn-ghost" id="ar-check">重新读取文件</button>
        <button class="btn-ghost" id="ar-keep">保留建议</button>
        <button class="btn-ghost" id="ar-return">退回建议</button>
        <button class="btn-ghost" id="ar-cancel">取消任务</button>
      </div>
      <div id="ar-choice"></div>
      <small>仅在本页保留。刷新、关闭或切换项目会清除任务。看板不发送请求、不改稿。文件核对仅比较当前主稿可读正文，格式、图件和其他文件须另查。</small>
    </div>`;
  document.body.append(dialog);
  const el = name => dialog.querySelector("#ar-" + name);
  const message = text => el("status").textContent = text;
  const resume = document.createElement("button");
  resume.className = "btn-ghost";
  resume.textContent = "查看交接";
  resume.hidden = true;
  document.getElementById("btn-open-export").before(resume);
  let task = null;

  function projection(ms) {
    const rows = [];
    for (const s of ms.sections) {
      rows.push([s.heading, null, ""]);
      for (const p of s.paragraphs) {
        if (p.target_idx != null && p.target_idx >= 0 && p.kind !== "delete")
          rows.push([s.heading, p.target_idx, p.plain]);
      }
    }
    return rows;
  }

  function start(c) {
    const ms = DATA.manuscripts.find(m => m.curr_rel === c.file);
    if (!ms || !ms.content_hash || !pendingComment(c) || exportAnchor(c).needs_review ||
        state.syncPending || state.syncInFlight || state.syncError) {
      alert("请先完成批注同步，并核对原文位置。");
      return;
    }
    const section = ms.sections.find(s => s.id === c.section_id);
    const rows = projection(ms);
    const indexes = rows.flatMap(([h, i], n) => h === section?.heading && i === c.para_index ? [n] : []);
    const index = indexes[0];
    const paragraph = rows[index]?.[2];
    // Whole-paragraph annotations keep only a short preview in the inbox.
    const selected = c.char_end > c.char_start;
    const original = selected ? c.quote : paragraph;
    if (indexes.length !== 1 || !original || !paragraph?.includes(original) ||
        (!selected && c.quote && !paragraph.startsWith(c.quote)) ||
        paragraph.indexOf(original) !== paragraph.lastIndexOf(original)) {
      alert("原文无法唯一定位。请重新选取一段连续正文并批注。");
      return;
    }
    const request = {
      task_id: crypto.randomUUID(), project_id: DATA.project_id, file: c.file,
      content_hash: ms.content_hash, comment_id: c.comment_id,
      section_id: c.section_id, para_index: c.para_index, original, comment: c.body,
      allowed_action: "suggest_only", selected_experiences: []
    };
    task = {request, rows, index, paragraph, reply:null, blocked:false};
    el("scope").textContent = c.file + " · " + scopeLabel(c) + " · " + ms.content_hash;
    el("original").textContent = original;
    el("suggestion").textContent = "尚未收到";
    el("actual").textContent = "尚未核对";
    el("extra").hidden = true;
    el("request").textContent = "只为 original 提供一条替换建议，不读写文件。仅回复 JSON，原样回传 task_id、comment_id，另填 source（来源）和 suggestion（完整替换文本）。\n" + JSON.stringify(request, null, 2);
    el("reply").value = el("choice").textContent = "";
    el("copy").disabled = el("import").disabled = el("reply").disabled = false;
    el("keep").disabled = el("return").disabled = true;
    message("等待手动交接。未收到回复时可取消。");
    resume.hidden = false;
    dialog.showModal();
  }

  function block(t, reason) {
    t.blocked = true;
    el("copy").disabled = el("import").disabled = el("keep").disabled = el("return").disabled = true;
    message(reason + " 请核对后重新发起。");
  }

  async function check(reply) {
    const t = task;
    if (!t || t.busy || (reply && (t.blocked || t.reply))) return;
    const r = t.request;
    t.busy = true;
    try {
      const response = await fetch("/api/state?force=1", {cache:"no-store", signal:AbortSignal.timeout(15000)});
      if (!response.ok) throw Error();
      const fresh = await response.json();
      const inbox = await fetch("/api/comments", {cache:"no-store", signal:AbortSignal.timeout(5000)});
      if (!inbox.ok) throw Error();
      const stored = (await inbox.json()).comments.find(item => item.comment_id === r.comment_id);
      if (task !== t) return;
      const ms = fresh.manuscripts.find(m => m.curr_rel === r.file);
      if (fresh.project_id !== r.project_id || !ms || currentMs()?.curr_rel !== r.file || currentMs().is_readonly)
        return block(t, "项目或主稿已切换，结果未关联。");
      const rows = projection(ms);
      const row = rows[t.index];
      const originalRow = t.rows[t.index];
      const aligned = row && row[0] === originalRow[0] && row[1] === originalRow[1];
      const same = ms.content_hash === r.content_hash && JSON.stringify(rows) === JSON.stringify(t.rows);
      const at = t.paragraph.indexOf(r.original);
      const prefix = t.paragraph.slice(0, at);
      const suffix = t.paragraph.slice(at + r.original.length);
      const inPlace = aligned && row[2].startsWith(prefix) && row[2].endsWith(suffix) &&
        row[2].length >= prefix.length + suffix.length;
      el("actual").textContent = !aligned ? "原段落无法定位" :
        inPlace ? row[2].slice(at, row[2].length - suffix.length) || "（已删除）" : row[2];
      if (!t.reply) {
        const c = state.comments.find(item => item.comment_id === r.comment_id);
        const resolution = fresh.comment_results?.[r.comment_id]?.resolution;
        if (!same || !stored || stored.body !== r.comment || stored.file !== r.file ||
            stored.section_id !== r.section_id || stored.para_index !== r.para_index ||
            (stored.char_end > stored.char_start ? stored.quote : t.paragraph) !== r.original ||
            !c || c.body !== r.comment || c.file !== r.file || c.section_id !== r.section_id ||
            c.para_index !== r.para_index || (resolution && resolution !== "partial"))
          return block(t, "原文、批注或回执已变化，未接收回复。");
        if (t.blocked) return;
        if (!reply) return message("主稿未变，尚未收到回复。");
        t.reply = reply;
        el("suggestion").textContent = reply.source + "\n" + reply.suggestion;
        el("import").disabled = el("reply").disabled = el("copy").disabled = true;
        el("keep").disabled = el("return").disabled = false;
      }
      if (t.blocked) return;
      const expected = t.paragraph.replace(r.original, () => t.reply.suggestion);
      const extra = [];
      for (let i = 0; i < Math.max(rows.length, t.rows.length); i++) {
        if (i === t.index && inPlace) continue;
        const oldRow = t.rows[i], newRow = rows[i];
        if (JSON.stringify(oldRow) === JSON.stringify(newRow)) continue;
        const describe = line => line ? line[2] || line[0] : "（无）";
        extra.push("原文  " + describe(oldRow) + "\n现在  " + describe(newRow));
      }
      el("extra").hidden = !extra.length;
      el("extra").textContent = "范围外或未对齐的段落（按原顺序对照）\n" + extra.join("\n\n");
      const outside = extra.length > 0;
      const receipt = fresh.comment_results?.[r.comment_id]?.resolution;
      const result = same ? "已收到建议，主稿尚未改变。" :
        outside || !aligned ? "范围外正文或章节发生变化，请核对全文差异。" :
        row[2] === expected && expected !== t.paragraph ? "所选正文已按建议修改，其余可读正文一致。" :
        "实际改动与建议不一致，请核对是否多改了内容。";
      message(result + (receipt ? " 台账回执 " + receipt : " 尚无台账回执。"));
    } catch (_) {
      if (task === t) message("读取失败或超时，未确认文件变化，请重试。");
    } finally {
      t.busy = false;
    }
  }

  document.addEventListener("click", event => {
    const button = event.target.closest("[data-review-one]");
    if (!button) return;
    event.stopPropagation();
    if (task) {
      dialog.showModal();
      if (task.request.comment_id !== button.dataset.reviewOne)
        message("已有交接任务，请先取消当前任务再选择其他批注。");
      return;
    }
    const c = state.comments.find(item => item.comment_id === button.dataset.reviewOne);
    if (c) start(c);
  }, true);
  resume.onclick = () => dialog.showModal();
  el("close").onclick = () => dialog.close();
  el("cancel").onclick = () => {
    task = null;
    for (const name of ["original","request","scope","suggestion","actual","extra","choice"]) el(name).textContent = "";
    el("reply").value = "";
    resume.hidden = true;
    dialog.close();
  };
  el("copy").onclick = () => copyText(el("request").textContent, el("copy"));
  el("check").onclick = () => check(null);
  el("import").onclick = () => {
    let reply;
    try { reply = JSON.parse(el("reply").value); } catch (_) {}
    if (reply?.task_id !== task.request.task_id || reply.comment_id !== task.request.comment_id ||
        ![reply.source, reply.suggestion].every(v => typeof v === "string" && v.trim()))
      return message("回复格式或任务编号不匹配，未接收。");
    check(reply);
  };
  el("keep").onclick = () => el("choice").textContent = "本页已保留建议，尚未授权写稿。";
  el("return").onclick = () => el("choice").textContent = "本页已标为退回，请将意见反馈给 Agent。";
})();
