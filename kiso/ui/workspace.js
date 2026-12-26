// The panel holds unsent drafts in memory. Only the explicit submit path uses /query.
const office = (() => {
  const {button,show,clear,save,fileName} = markdown;
  const work = $("workDialog"), viewer = $("documentDialog");
  const groups = ["会議・進行","文章・連絡","資料・報告","集計・表計算"];
  const symbols = ["meeting","letter","document","grid"];
  let activeSkill, group = "", signature, workIndex = 0;
  let original = null, stored = null, item = null, docVersion = 0, sheetPage = 0, totalVersion = 0;
  const all = () => state.work_skills || [];
  const find = name => all().find(skill => skill.name === name);
  function icon(id) {
    const node = document.createElementNS("http://www.w3.org/2000/svg","svg");
    const use = document.createElementNS(node.namespaceURI,"use");
    use.setAttribute("href","#"+id);
    node.setAttribute("aria-hidden","true");
    node.append(use);
    return node;
  }
  function skillButton(skill, compact) {
    const b = button("",()=>choose(skill),"work-card");
    b.dataset.skill = skill.name;
    const groupIndex = groups.indexOf(skill.group);
    const content = el("span");
    content.append(el("b",skill.title),el("small",compact ? ({
      minutes:"決定事項と次の行動を整理",email:"要点から丁寧な文面に",summary:"長い資料の要点を抽出",
      "data-summary":"表の数字を読み解く"
    })[skill.name] || skill.group : skill.description));
    b.append(icon(symbols[groupIndex] || "document"),content,icon("arrow"));
    b.dataset.group = groupIndex;
    return b;
  }
  function populate() {
    const query = norm($("workSearch").value).trim().split(/\s+/).filter(Boolean);
    const matches = all().filter(s => (!group || s.group === group) &&
      query.every(q => norm([s.title,s.group,s.description,s.name,s.example].join(" ")).includes(q)));
    for (const tab of $("workTabs").children)
      tab.setAttribute("aria-pressed",tab.dataset.group === group);
    const list = $("workList");
    list.replaceChildren(...matches.map(s=>skillButton(s,false)));
    $("workMatches").textContent = matches.length ? matches.length+" 件のスキル" : "一致するスキルがありません。別の語句でお試しください。";
    list.scrollTop = 0;
    workIndex = 0;
    list.firstChild?.classList.add("selected");
  }
  function browse() {
    hideHints();sidebar(false);
    group = "";
    $("workTabs").replaceChildren();
    for (const name of ["",...new Set(all().map(x=>x.group))]) {
      const b = button(name || "すべて",()=>{group=name;populate()});
      b.dataset.group = name;
      $("workTabs").append(b);
    }
    $("workSearch").value = "";
    populate();
    work.showModal();
    $("workSearch").focus();
  }
  $("workSearch").oninput = populate;
  $("workSearch").onkeydown = e => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "Enter") { e.preventDefault(); $("workList").children[workIndex]?.click(); }
    if (["ArrowDown","ArrowUp"].includes(e.key)) {
      e.preventDefault();
      workIndex = selectIndex($("workList"),workIndex+(e.key==="ArrowDown"?1:-1));
    }
  };
  $("workOpen").onclick = browse;
  $("workClose").onclick = () => work.close();
  $("skillName").onclick = browse;
  $("skillClear").onclick = () => choose(null);
  $("skillExample").onclick = () => {
    if (activeSkill && !input.value.trim()) fill(activeSkill.example);
    update();
  };
  function choose(skill) {
    if (work.open) work.close();
    if (skill && (/^\s*[!/]/.test(input.value) && !activeSkill)) {
      say("コマンドの下書きを送信または消去してから選択してください。");
      return;
    }
    activeSkill = skill;
    $("notice").textContent = "";
    hideHints();
    navigate("chat");
    update();
    input.focus();
  }
  function update() {
    const current = JSON.stringify(all().map(x=>x.name));
    if (current !== signature) {
      signature = current;
      const starter = $("ideas");
      starter.replaceChildren();
      for (const s of ["minutes","email","summary"].map(find).filter(Boolean))
        starter.append(skillButton(s,true));
      for (const s of all()) {
        if (starter.childElementCount >= 3) break;
        if (![...starter.children].some(b=>b.dataset.skill === s.name)) starter.append(skillButton(s,true));
      }
      if (!starter.childElementCount) {
        for (const name of ["会議メモの要点を整理してください。","取引先への返信文を下書きしてください。","添付資料を3行で要約してください。"]) {
          const b = button(name,()=>addDraft(name));
          starter.append(b);
        }
      }
      $("workOpen").hidden = !all().length;
      $("welcomeHint").textContent = all().length ? "資料を添付するか、業務スキルを選んでください。" : "資料やメモを添えて、必要なことを依頼できます。";
    }
    $("skillBar").hidden = !activeSkill;
    $("ideas").hidden = !!activeSkill || files.length>0 || !!input.value.trim();
    $("skillName").textContent = activeSkill?.title || "";
    $("skillExample").hidden = !!input.value.trim() || files.length>0;
    $("workOpen").disabled = sending || !!state.busy;
    $("skillExample").disabled = $("skillName").disabled = $("skillClear").disabled = sending;
    $("skillBar").title = activeSkill?.description || "";
    $("docOpen").disabled = sending;
    $("browseProject").disabled = !!state.busy;
    input.placeholder = activeSkill?.hint || (files.length ? "この資料について依頼する…" : "質問や依頼を入力、または資料をドロップ…");
    input.setAttribute("aria-label",activeSkill ? activeSkill.title+" の依頼" : "メッセージ");
    $("compose").classList.toggle("with-files",files.length>0);
  }
  input.addEventListener("input",update);
  function query(draft, documents) {
    if (activeSkill && !find(activeSkill.name)) throw Error("業務スキルを選び直してください。");
    const value = {prompt:draft,documents};
    if (activeSkill) {
      value.work_skill = activeSkill.name;
      value.prompt = "/"+activeSkill.name+" "+draft;
    }
    return value;
  }
  function afterSend() { activeSkill = null; update(); }
  function reuse(draft) {
    const command = /^\/(\S+)(?: |$)/.exec(draft);
    const skill = command && find(command[1]);
    if (skill) choose(skill);
    fill(skill ? draft.slice(command[0].length) : draft);
  }

  function actions(text, body, partial) {
    const bar = el("div",null,"md-actions");
    if (partial) bar.append(el("small","途中の回答"));
    const name = () => fileName(body.querySelector("h1,h2,h3")?.textContent || "回答");
    const copy = button("本文をコピー",()=>{
      if (body.getAttribute("aria-busy")==="true") return copyText(text);
      const plain = blocks(body).map(([kind, value]) => kind==="table" ? markdown.asText(value) : value);
      copyText(plain.join("\n") || text);
    },"copyText");
    copy.title = "Markdownの記号を除いてコピー";
    copy.prepend(icon("copyIcon"));
    const read = button("文書で開く",()=>openDoc({name:name()+".md",text,kind:"markdown",answer:true}));
    read.prepend(icon("document"));
    const download = button("Markdown",()=>saveMd(text,name()));
    download.prepend(icon("downIcon"));
    const word = button("Word",e=>exportWord(body,name(),e.currentTarget));
    word.prepend(icon("downIcon"));
    bar.append(copy,read,download,word);
    return bar;
  }
  function saveMd(text,name) {
    return save(new Blob([text],{type:"text/markdown;charset=utf-8"}),fileName(name)+".md");
  }
  function blocks(node) {
    const result = [];
    function walk(root,level=0) {
      for (const part of root.childNodes) {
        if (part.nodeType === Node.TEXT_NODE) {
          if (part.textContent.trim()) result.push(["text",part.textContent]);
          continue;
        }
        if (part.matches(".md-grid")) {
          const rows = Array.from(part.querySelector("table").rows, r=>Array.from(r.cells,markdown.cellValue));
          result.push(["table",rows]);
        } else if (part.matches("ol,ul")) {
          let n = part.start || 1;
          for (const li of part.children) {
            const copy = li.cloneNode(true);
            for (const sub of copy.querySelectorAll("ol,ul")) sub.remove();
            const check = li.querySelector(":scope > input[type=checkbox]");
            const prefix = check ? (check.checked?"☑ ":"☐ ") : part.matches("ol") ? (n++)+". " : "• ";
            result.push(["text","　".repeat(level)+prefix+markdown.cellValue(copy)]);
            for (const sub of li.querySelectorAll(":scope > ol,:scope > ul")) walk({childNodes:[sub]},level+1);
          }
        } else if (part.matches(".snippet")) result.push(["code",part.querySelector("pre").textContent]);
        else if (part.matches("blockquote")) walk(part,level);
        else if (part.matches("math")) result.push(["text",part.getAttribute("aria-label") || part.textContent]);
        else if (!part.matches("hr,button,small")) result.push([part.matches("h1,h2,h3,h4,h5,h6") ? part.localName : "text",markdown.cellValue(part)]);
      }
    }
    walk(node);
    return result;
  }
  async function download(format, data, title, button) {
    button.disabled = true;
    const before = item?.text, source = item;
    try {
      const result = await api("export",{format,data});
      const bytes = Uint8Array.from(atob(result.data), c=>c.charCodeAt(0));
      const saved = await save(new Blob([bytes],{type:result.mime}), fileName(title)+"."+format);
      if (saved && !window.kisoDesktop && button === $("docWord") && item === source) stored = before;
    } catch (e) {
      if (viewer.open) $("docError").textContent = e.message;
      else say(e);
    } finally { button.disabled = false; }
  }
  function exportTable(rows,btn) { return download("xlsx",rows,"表",btn); }
  function exportWord(node,title,btn) {
    if (node.getAttribute("aria-busy")==="true") {
      const message = "整形が完了してから保存してください";
      if (viewer.open) $("docError").textContent = message;
      else toast(message);
      return;
    }
    return download("docx",blocks(node),title,btn);
  }

  function grid(target,rows) {
    const shell = el("div",null,"md-scroll"), table = el("table");
    const header = table.createTHead(), body = table.createTBody(), count = Math.max(...rows.map(r=>r.length));
    const totals = target === $("totals");
    const numeric = v=>/^[+\-−]?[￥¥$€]?\d[,\d.]*円?$/.test(norm(v || "").trim());
    const numbers = Array.from({length:count},(_,j)=>{
      if (totals) return j>0;
      const present = rows.slice(1,26).map(row=>row[j]).filter(Boolean);
      return present.length && present.filter(numeric).length > present.length/2;
    });
    rows.forEach((row,i) => {
      const tr = (i?body:header).insertRow();
      if (totals && i===rows.length-1) tr.className = "md-total";
      for (let j=0; j<count; j++) {
        const cell = el(i?"td":"th",row[j] || "");
        if (!i) cell.scope = "col";
        if (numbers[j] && (!i || numeric(row[j]))) cell.className = "align-right";
        tr.append(cell);
      }
    });
    shell.tabIndex = 0;
    shell.append(table);
    target.append(shell);
  }
  function sheet() { return item.tables[$("docSheets").selectedIndex]; }
  function paginate(offset) {
    const rows = sheet().rows;
    sheetPage = Math.max(0,sheetPage+offset);
    const first = 1+sheetPage*40, last = Math.min(first+40,rows.length);
    $("tableData").replaceChildren();
    grid($("tableData"),[rows[0], ...rows.slice(first,last)]);
    $("pageCount").textContent = rows.length<2 ? "見出しのみ" : first+"〜"+(last-1)+" 件 / "+(rows.length-1)+" 件";
    $("prevRows").disabled = first<=1;
    $("nextRows").disabled = last>=rows.length;
    const controls = el("div",null,"md-table-actions");
    controls.append(el("small","シート全体"),el("span",null,"spacer"),
      button("表をコピー",()=>markdown.copyCells(rows)),button("CSV",()=>markdown.csv(rows),"sheetCsv"),
      button("Excel",e=>exportTable(rows,e.currentTarget),"sheetExcel"));
    if (item.tables.length > 1) controls.append(button("このシートだけを使う",()=>{
      const table = sheet();
      const name = fileName(item.name.replace(/\.[^.]+$/,"")+"-"+table.title)+".tsv";
      attachDoc({name,kind:"table",tables:[table],text:table.tsv},original);
    },"useSheet"));
    $("tableData").append(controls);
  }
  function resetTotals() {
    totalVersion++;
    $("totals").hidden = true;
    $("totals").replaceChildren();
    $("docError").textContent = "";
    $("sumTable").disabled = false;
  }
  function showSheet() {
    resetTotals();
    const rows = sheet().rows, numeric = $("sumColumn"), group = $("groupColumn");
    group.replaceChildren(new Option("分類なし",""));
    numeric.replaceChildren();
    let pick = -1, score = -1;
    rows[0].forEach((header,i) => {
      const label = header || i+1+"列目";
      numeric.add(new Option(label,i)); group.add(new Option(label,i));
      const sample = rows.slice(1,26).filter(row=>/^[￥¥$€+\-\d]+[,\d.]*円?$/.test(norm(row[i]||"")));
      const rank = sample.length+(/金額|売上|費用|数量|価格|amount|price/i.test(header)?26:0);
      if (rank>score) {score=rank;pick=i;}
    });
    numeric.selectedIndex = pick;
    sheetPage=0;
    paginate(0);
  }
  $("docSheets").onchange = showSheet;
  $("prevRows").onclick = ()=>paginate(-1);
  $("nextRows").onclick = ()=>paginate(1);
  $("sumColumn").onchange = $("groupColumn").onchange = resetTotals;
  $("sumTable").onclick = async () => {
    resetTotals();
    const version = totalVersion, name = sheet().title, group = $("groupColumn").value;
    $("sumTable").disabled = true;
    try {
      const result = await api("aggregate",{rows:sheet().rows, value:Number($("sumColumn").value),group:group===""?null:Number(group)});
      if (version !== totalVersion) return;
      const area = $("totals");
      area.append(el("p",result.note,"hint"));
      grid(area,result.rows);
      const controls = el("div",null,"md-table-actions");
      controls.append(button("表をコピー",()=>markdown.copyCells(result.rows)),
        button("CSV",()=>markdown.csv(result.rows)),button("Excel",e=>exportTable(result.rows,e.currentTarget)),el("span",null,"spacer"));
      const attach = button("集計だけを使う",()=>{
        // Replaces this document's pending raw attachment, never the other files.
        const summary = {name:fileName(name)+"-集計.txt",kind:"text",text:name+"\n"+result.text};
        attachDoc(summary,original);
      },"useTotals");
      controls.append(attach);
      area.append(controls);
      area.hidden = false;
    } catch (err) { if (version===totalVersion) $("docError").textContent=err.message; }
    finally { if (version===totalVersion) $("sumTable").disabled=false; }
  };
  function attachDoc(doc,replace) {
    if (sending || !doc) return;
    try {
      const others = files.filter(f=>!replace || f.doc!==replace);
      if (others.some(f=>f.doc===doc)) { viewer.close(); return; }
      addPending([...others,{doc}]);
      viewer.close();
      if ($("projectDialog").open) $("projectDialog").close();
      navigate("chat");
      input.focus();
    } catch (err) { $("docError").textContent = err.message; }
  }
  function clearDocument() {
    docVersion++;
    resetTotals();
    clear($("docArticle"));
    $("docOriginal").textContent = $("docEditor").value = "";
    original = stored = null;
    $("tableData").replaceChildren();
    $("docSheets").replaceChildren();
    $("docNotes").textContent = "";
    $("docError").textContent = "";
    item = null;
  }
  function display(mode) {
    const source = mode==="source", table = item?.kind==="table";
    $("docDisplay").setAttribute("aria-pressed",!source);
    $("docSource").setAttribute("aria-pressed",source);
    $("docArticle").hidden = source || table;
    $("docOriginal").hidden = !source || !table;
    $("docEdit").hidden = !source || table;
    if (source && !table) $("docEditor").focus();
    $("docSheetView").hidden = source || !table;
    $("docSheets").hidden = source || !table || item.tables.length<2;
    $("docContent").scrollTop = 0;
  }
  function discard() {
    return !item || item.text===stored || (!window.kisoDesktop && item.text===original.text) ||
      confirm("未保存の編集があります。この編集を破棄しますか？");
  }
  function leave() { if (discard()) viewer.close(); }
  function documentBody() {
    const changed = item.text !== original.text, attached = files.some(f=>f.doc===original);
    const button = $("docAttach"), table = item.kind==="table";
    const count = [...item.text].length, invalid = !item.text.trim() || count>100000;
    $("undoText").disabled = !changed;
    $("docStatus").textContent = formatNumber(count)+" 文字　"+(changed ? "編集中" : item.answer ? "回答の保存" : "ローカルプレビュー");
    const multi = table && item.tables.length>1;
    $("docHint").textContent = multi ? "シートを選んで個別に添付できます。" :
      table ? "「集計だけを使う」で明細を除外できます。" :
      changed ? "編集した内容を保存できます。" : attached ? "送信前に添付を外せます。" :
      window.kisoDesktop ? "開くだけではモデルに送信しません。" : "元のファイルは変更されません。";
    const justClose = !changed && (attached || item.answer);
    button.textContent = justClose ? "閉じる" : multi ? "全シートを添付" : changed && attached ? "添付を更新" : "下書きに添付";
    button.disabled = !justClose && invalid;
    button.onclick = justClose ? leave : ()=>{
      const edited = changed ? {
        name: fileName(item.name.replace(/\.[^.]+$/,""))+(item.kind==="markdown"?".md":".txt"),
        text:item.text, kind:item.kind
      } : original;
      attachDoc(edited,original);
    };
    $("docError").textContent = count>100000 ? "本文は10万文字以内にしてください。" : "";
    $("docSave").disabled = $("docWord").disabled = $("docCopy").disabled = invalid;
    if (!table) {
      const body = $("docArticle");
      if (item.kind==="markdown") show(body,item.text,{resolve:item.resolve});
      else body.replaceChildren(el("pre",item.text,"md-raw"));
    }
  }
  $("docEditor").oninput = e=>{item.text=e.target.value;documentBody()};
  $("undoText").onclick = ()=>{
    item.text = $("docEditor").value = original.text;
    documentBody();
    $("docEditor").focus();
  };
  function openDoc(doc) {
    if (!discard()) return false;
    clearDocument();
    original = doc || null;
    item = doc ? {...doc} : null;
    stored = item?.unsaved ? null : item?.text;
    const start = !item;
    $("docStart").hidden = !start;
    $("docControls").hidden = $("docContent").hidden = $("docFooter").hidden = start;
    $("documentTitle").textContent = item?.name || "資料を開く";
    if (start) $("docStatus").textContent = "開くだけではモデルに送信しません。";
    if (!viewer.open) viewer.showModal();
    viewer.scrollTop = 0;
    if (start) {
      $("viewPaste").disabled = !$("pasteMarkdown").value.trim();
      $("chooseDocument").focus();
      return;
    }
    const table = doc.kind==="table", md = doc.kind==="markdown";
    $("docSave").textContent = md ? "Markdown" : "TXT";
    $("docWord").hidden = table;
    $("docSource").textContent = table ? "抽出テキスト" : md ? "原文を編集" : "編集";
    $("docCopy").title = md ? "Markdownの記号を含めてコピー" : "全文をコピー";
    $("docNotes").textContent = (doc.notes||[]).join(" ");
    if (table) $("docOriginal").textContent = doc.text;
    else $("docEditor").value = doc.text;
    if (table) {
      for (const [i,t] of doc.tables.entries()) $("docSheets").add(new Option(t.title,i));
      showSheet();
    }
    documentBody();
    $("docBack").textContent = doc.previous ? "前の資料" : "別の資料";
    display("preview");
    $("docClose").focus();
    return true;
  }
  function openProjectDoc(row, catalog, previous=null) {
    const version = ++docVersion;
    const path = row.path;
    async function resolve(href,image) {
      const rel = decodeURIComponent(href.split("#")[0]), parts = path.split("/").slice(0,-1);
      if (/^(?:[a-z]+:|\/)/i.test(rel) || rel.includes("\\")) throw Error("対象外のパスです。");
      for (const segment of rel.split("/")) {
        if (segment==="..") {
          if (!parts.length) throw Error("作業フォルダの外です。");
          parts.pop();
        } else if (segment && segment!==".") parts.push(segment);
      }
      const target = catalog.items.find(r=>!r.name && r.path===parts.join("/"));
      if (!target) throw Error("表示できるファイルがありません。");
      if (!image) return openProjectDoc(target,catalog,item);
      const result = await api("preview",{path:target.path,catalog:catalog.catalog});
      if (!result.src) throw Error("画像を開けません。");
      return result.src;
    }
    return api("preview",{path,catalog:catalog.catalog}).then(doc=>{
      if (version !== docVersion || !$("projectDialog").open) return;
      if (!doc.text) throw Error("資料を表示できません。");
      openDoc({...doc,resolve,previous});
    });
  }
  $("docClose").onclick = leave;
  viewer.oncancel = e=>{if (!discard()) e.preventDefault()};
  $("docBack").onclick = ()=>openDoc(item?.previous);
  viewer.onclose = clearDocument;
  $("docDisplay").onclick = ()=>display("preview");
  $("docSource").onclick = ()=>display("source");
  $("docSave").onclick = async ()=>{
    const before = item.text, source = item;
    const name = fileName(item.name.replace(/\.[^.]+$/,""));
    const saved = await (item.kind==="markdown" ? saveMd(before,name)
      : save(new Blob([before],{type:"text/plain;charset=utf-8"}),name+".txt"));
    if (saved && item===source) stored = before;
  };
  $("docWord").onclick = e=>exportWord($("docArticle"),item.name.replace(/\.[^.]+$/,""),e.currentTarget);
  $("docCopy").onclick = async () => {
    try {
      const data = item.text, source = item;
      await navigator.clipboard.writeText(data);
      if (item!==source || item.text!==data) return;
      if (!window.kisoDesktop) stored = data;
      $("docStatus").textContent = "原文をコピーしました";
    } catch { $("docError").textContent = "コピーできません。テキストを選択してください。"; }
  };
  $("docOpen").onclick = ()=>{sidebar(false);hideHints();openDoc()};
  $("browseProject").onclick = ()=>{viewer.close();openProject()};
  $("chooseDocument").onclick = ()=>$("documentFiles").click();
  $("pasteMarkdown").oninput = e=>{$("viewPaste").disabled=!e.target.value.trim()};
  $("sampleMarkdown").onclick = ()=>{
    if ($("pasteMarkdown").value.trim()) {
      $("docError").textContent = "入力した文章を消去してから記入例をお試しください。";return;
    }
    $("pasteMarkdown").value = "# 展示会の準備メモ\n\n**開催日**　5月20日\n\n## 次の予定\n\n- [x] 会場の予約\n- [ ] 招待状の最終確認\n\n| 項目 | 担当 | 期限 |\n|:---|:---|---:|\n| 受付手順 | 営業部 | 5/12 |\n| 看板の発注 | 総務部 | 5/14 |\n\n> 変更点は金曜の会議で確認します。";
    $("pasteMarkdown").dispatchEvent(new Event("input"));
  };
  $("viewPaste").onclick = ()=>{
    const text = $("pasteMarkdown").value;
    if (text.trim() && openDoc({name:"メモ.md",kind:"markdown",text,unsaved:!!window.kisoDesktop})
        && window.kisoDesktop) $("pasteMarkdown").value="";
  };
  $("documentFiles").onchange = async e=>{
    const selected = Array.from(e.target.files);
    e.target.value = "";
    if (selected.length) openFiles(selected);
  };
  async function openFiles(selected) {
    if (selected.length!==1) {
      $("docError").textContent = "プレビューする資料を1件ずつ選んでください。";
      return;
    }
    const file = selected[0];
    const version = ++docVersion;
    $("chooseDocument").disabled = true;
    $("docError").textContent = "";
    try {
      const doc = await importFile(file);
      if (docVersion===version && viewer.open) openDoc(doc);
    } catch (e) { if (docVersion===version) $("docError").textContent=e.message; }
    finally { $("chooseDocument").disabled=false; }
  }
  return {actions,exportTable,query,afterSend,update,choose,reuse,openDoc,openFiles,openProjectDoc,find,
    current:()=>item && {id:docVersion,name:item.name,kind:item.kind,dirty:item.text!==stored},
    printSheet:target=>{
      if (item?.kind==="table") {
        const selected=sheet();
        if (item.tables.length>1) target.append(el("h2",selected.title));
        grid(target,selected.rows);
      }
    },
    read:id=>item && id===docVersion ? item.text : null,
    markSaved:(id,text,name)=>{
      if (!item || id!==docVersion || item.text!==text) return;
      stored = text;
      if (name) item.name = $("documentTitle").textContent = name;
      $("docStatus").textContent = "保存しました";
      return true;
    },
    active:()=>activeSkill, match:()=>all().map(s=>s.name)};
})();
