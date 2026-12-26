// The Qt host calls this fixed interface in its own tab. No filesystem, shell,
// URL launcher or Python object is exposed to page scripts.
window.kisoDesktop = (() => {
  let exportId = 0, pendingExport = null;
  const dialogs = () => [...document.querySelectorAll("dialog[open]")];
  const dialog = () => document.querySelector("dialog[open]:focus-within") || dialogs().at(-1);
  const settings = ["connections","skills","tools","mcp","plugins"];
  let pendingClose;
  function closeTop(top) {
    clearTimeout(pendingClose);
    if (top!==dialog() || document.hidden) return;
    // The settings panel ignores cancel while loading. Honor one close
    // request after the operation, but never close a subsequent dialog.
    if (top.id==="settingsDialog" && preferences.working()) {
      pendingClose=setTimeout(()=>closeTop(top),80);
      return;
    }
    if (top.dispatchEvent(new Event("cancel",{cancelable:true}))) top.close();
  }
  const blocked = () => !state.session_id || sending || importing || exiting || preferences.working();
  const lastReply = () => [...$("messages").querySelectorAll(".md-actions")].at(-1);
  const modelOptions = () => [...$("profile").options].filter(o=>o.value).map(o=>[o.value,o.text]);
  const pick = (id,value) => {
    const box = $(id);
    if (box.disabled || !value || ![...box.options].some(o=>o.value===value && !o.disabled)) return false;
    box.value = value;
    box.dispatchEvent(new Event("change"));
    return true;
  };
  function status() {
    const d = dialog(), doc = office.current();
    const draft = !!input.value || !!files.length;
    const otherDirty = draft || preferences.unsaved() || !!$("pasteMarkdown").value;
    return {
      ready:!!state.session_id && !$("busy").classList.contains("offline"),
      busy:!!state.busy, blocked:blocked(), waiting:!!state.pending?.length,
      dialog:d?.id || "", page, draft, material:!!files.length, doc,
      section:d?.id==="settingsDialog" ? $("prefTabs").querySelector("[aria-pressed=true]")?.dataset.section : "",
      dirty:otherDirty || !!doc?.dirty, otherDirty,
      exportId:pendingExport?.id || 0,
      canSave:!!doc && !$("docSave").disabled,
      canReset:!!doc && !$("undoText").disabled,
      canAttachDoc:!!doc && !$("docAttach").disabled && $("docAttach").textContent!=="閉じる",
      canMention:!!state.file_mentions && !$("mention").disabled,
      canProject:!$("projectOpen").hidden && !$("projectOpen").disabled,
      canFix:!$("verifyFix").disabled && !!state.slash,
      editing:!!doc && !$("docEdit").hidden,
      canSend:!!draft && !$("send").disabled && (!!input.value.trim() || !!files.length),
      canAttach:!$("attach").disabled, canBrowse:!$("browse").hidden && !$("browse").disabled,
      canWork:!$("workOpen").hidden, canVerify:!$("verifyOnly").disabled && !!state.slash,
      messages:!!$("messages").querySelector(".bubble"), reply:!!lastReply(), slash:!!state.slash,
      model:state.model || "", active:$("activeModel").textContent, profiles:modelOptions(),
      mode:state.mode, modes:[...$("mode").options].map(o=>[o.value,o.text]),
      usage:$("tokens").textContent, cost:$("cost").textContent,
      status:$("busy").textContent, name:state.name || "", changes:state.changes_count || 0,
      session:state.session_id, elapsed:$("elapsed").hidden?"":$("elapsed").textContent,
      project:state.project, side:$("sidebar").classList.contains("show")
    };
  }
  function execute(key, data) {
    if (key==="theme") {
      document.documentElement.dataset.theme=data==="dark"?"dark":"light";
      return true;
    }
    if (key==="export") {
      if (pendingExport?.id!==data) return null;
      return pendingExport.documentId ? {documentId:pendingExport.documentId, closing:!!pendingExport.closing}
        : [pendingExport.name,pendingExport.value];
    }
    if (key==="exportDone") {
      if (pendingExport?.id===data.id) {
        pendingExport.finish(data.ok);
        pendingExport = null;
      }
      return;
    }
    if (key==="saved") return office.markSaved(data.id,data.text,data.name);
    if (key==="dismissDoc") {
      if (office.current()?.id===data) $("documentDialog").close();
      return;
    }
    if (key==="status") return status();
    if (key==="draft") return input.value;
    if (key==="replyText") return lastReply()?.closest(".bubble")?.querySelector(".body")?.innerText;
    if (key==="document") return office.read(data);
    if (key==="stop" && state.busy) { $("stop").click(); return true; }
    if (key==="close") {
      const top = dialog();
      if (!top) { sidebar(false); return false; }
      closeTop(top);
      return true;
    }
    if (blocked()) return false;
    const top = dialog();
    if (top?.id==="settingsDialog" && settings.includes(key)) {
      const section = [...$("prefTabs").children].find(b=>b.dataset.section===key);
      if (!section) return false;
      if (section.getAttribute("aria-pressed")!=="true") section.click();
      return true;
    }
    if (top && top.id!=="documentDialog") return false;
    if (key==="open" || key==="newDoc") {
      if (state.busy) return false;
      sidebar(false);hideHints();
      if (!office.openDoc(data)) return false;
      if (key==="newDoc") $("docSource").click();
      return office.current();
    }
    if (top) {
      if (!office.current()) return false;
      if ((key==="csv" || key==="excel") && office.current().kind==="table") {
        $("tableData").querySelector(key==="csv"?".sheetCsv":".sheetExcel")?.click();
        return true;
      }
      const actions = {source:"docSource", preview:"docDisplay", word:"docWord", attachDoc:"docAttach",
        copyDoc:"docCopy", original:"undoText", saveDoc:"docSave"};
      const target = $(actions[key]);
      if (target && !target.disabled && !target.hidden) { target.click(); return true; }
      return false;
    }
    if (key==="session") { sidebar(!$("sidebar").classList.contains("show")); return true; }
    sidebar(false);
    if (key==="chat" || key==="diff" || key==="test") { navigate(key); return true; }
    if (key==="find") { openFind(); return true; }
    if (key==="focus") { navigate("chat"); input.focus(); return true; }
    if (key==="restoreDraft") { if (!input.value) fill(data); return true; }
    if (key==="attach") {
      navigate("chat");
      const entries = data.map(item=>new File(
        [Uint8Array.from(atob(item.data),c=>c.charCodeAt(0))],item.name,{type:item.mime}));
      addFiles(entries);
      return true;
    }
    if (key==="copyReply") { lastReply()?.querySelector(".copyText")?.click(); return true; }
    if (state.busy) return false;
    if (settings.includes(key)) { preferences.open(key); return true; }
    if (key==="profile" || key==="mode") return pick(key,data);
    if (key==="openReply") { lastReply()?.querySelectorAll("button")[1]?.click(); return true; }
    if (key==="git") { diffMode="git";navigate("diff");return true; }
    if (key==="undoFile") { if (state.slash && state.changes_count) quick("/undo"); return true; }
    if (key==="verify" || key==="fix") {
      navigate("test");
      if (state.slash) $(key==="verify"?"verifyOnly":"verifyFix").click();
      return true;
    }
    const actions = {send:"send", work:"workOpen", project:"projectOpen", browse:"browse",
      palette:"paletteOpen", pin:"pinButton", pasteDoc:"docOpen", mention:"mention"};
    if (actions[key]) {
      navigate("chat");
      const button = $(actions[key]);
      if (button.disabled || button.hidden) return false;
      button.click();
      return true;
    }
    return false;
  }
  // The host always asks for a destination. An export counts as saved only
  // after QSaveFile.commit() succeeds; cancellation keeps the edit dirty.
  function download(blob,name) {
    if (pendingExport || blob.size>24*1024*1024) {
      toast("保存処理中か、ファイルが大きすぎます。"); return false;
    }
    return new Promise(finish=>{
      const reader = new FileReader();
      pendingExport = {id:0,name,finish};
      reader.onload = () => {
        pendingExport.value = reader.result.split(",")[1];
        pendingExport.id = ++exportId;
      };
      reader.onerror = () => { pendingExport=null;finish(false);toast("書き出しに失敗しました。"); };
      reader.readAsDataURL(blob);
    });
  }
  // A document's text button performs the same Save As as the native menu.
  // Only the native file picker can choose or change a save destination.
  $("docSave").onclick=()=>{
    const doc = office.current();
    if (doc && !pendingExport) pendingExport = {id:++exportId, documentId:doc.id, finish(){}};
  };
  $("docSave").title="名前を付けて保存";
  const viewer = $("documentDialog");
  viewer.oncancel = $("docClose").onclick = e=>{
    e.preventDefault();
    const doc=office.current();
    if (!doc?.dirty) { viewer.close(); return; }
    if (!pendingExport) pendingExport = {id:++exportId,documentId:doc.id,closing:true,finish(){}};
  };
  $("projectOpen").title="ファイルや定義を検索  Ctrl + Shift + P";
  $("docEdit").querySelector("small").textContent="「ファイル」→「保存」で編集した本文を保存します。";
  $("toggle").setAttribute("aria-label","接続・タスク・メモ");
  $("activeModel").before($("toggle"));
  $("toggle").title="接続・タスク・メモ";
  // Pagination is a viewing aid. Print the entire selected sheet, then
  // release the extra DOM nodes even when the print dialog is cancelled.
  const printSheet = document.createElement("article");
  printSheet.id = "printSheet";
  $("docContent").append(printSheet);
  window.addEventListener("beforeprint",()=>{
    printSheet.replaceChildren();
    office.printSheet(printSheet);
  });
  window.addEventListener("afterprint",()=>printSheet.replaceChildren());
  document.addEventListener("keydown",e=>{
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase()==="p" && !e.shiftKey) {
      e.preventDefault(); e.stopImmediatePropagation();
    }
  },true);
  return Object.freeze({execute,status,download});
})();
