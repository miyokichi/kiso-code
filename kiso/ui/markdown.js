// Marked is used as a lexer only. Every visible element is constructed here.
// One pending parse per view keeps streaming answers and long transcripts responsive.
const markdown = (() => {
  const queue = new Map(), versions = new WeakMap();
  let worker, active = false;
  function next() {
    if (active) return;
    for (const [box, job] of queue) {
      queue.delete(box);
      if (!box.isConnected) continue;
      active = true;
      let settled = false;
      const done = tokens => {
        if (settled) return;
        settled = true;
        clearTimeout(timeout);
        active = false;
        if (box.isConnected && versions.get(box) === job) paint(box, job, tokens);
        next();
      };
      const failed = () => {
        if (settled) return;
        worker?.terminate();
        worker = null;
        done(null);
      };
      const timeout = setTimeout(failed, 3500);
      try {
        if (!worker) {
          const blob = new Blob([$("markdownLexer").textContent], {type:"text/javascript"});
          const url = URL.createObjectURL(blob);
          try { worker = new Worker(url); } finally { URL.revokeObjectURL(url); }
        }
        worker.onerror = failed;
        worker.onmessage = e => done(e.data);
        worker.postMessage(job.text);
      } catch { failed(); }
      return;
    }
  }
  function show(box, text, context = {}) {
    const job = {text, context};
    versions.set(box, job);
    box.classList.add("markdown");
    box.setAttribute("aria-busy", "true");
    queue.set(box, job);
    next();
  }
  function clear(box) {
    versions.delete(box);
    queue.delete(box);
    box.removeAttribute("aria-busy");
    box.replaceChildren();
  }
  function paint(box, {text, context}, tokens) {
    const stick = scrollArea.contains(box) && $("chatFind").hidden &&
      scrollArea.scrollHeight - scrollArea.scrollTop - scrollArea.clientHeight < 140;
    const fragment = document.createDocumentFragment();
    const ctx = {...context, root:box, anchors:new Map(), count:0};
    try {
      if (!tokens) throw Error();
      render(fragment, tokens, ctx, 0);
      box.replaceChildren(fragment);
    } catch {
      box.replaceChildren(el("small", "整形できないため原文を表示しています。"), el("pre", text, "md-raw"));
    }
    box.setAttribute("aria-busy", "false");
    if (stick) scrollArea.scrollTop = scrollArea.scrollHeight;
    if (!$("chatFind").hidden && scrollArea.contains(box)) searchChat(false);
  }
  function button(label, run, cls = "") {
    const b = el("button", label, cls);
    b.type = "button";
    b.onclick = run;
    return b;
  }
  function save(blob, filename) {
    if (window.kisoDesktop) return window.kisoDesktop.download(blob, filename);
    const url = URL.createObjectURL(blob), a = el("a");
    a.href = url;
    a.download = filename;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    return true;
  }
  function fileName(title) {
    return (title || "").replace(/[\\/:*?"<>|\p{C}]/gu, "-").replace(/^[. ]+|[. ]+$/g, "").slice(0, 70) || "Kiso";
  }
  // Decode plain text entities without parsing HTML, even in a disconnected document.
  const entities = {amp:"&",lt:"<",gt:">",quot:'"',apos:"'",nbsp:"\u00a0",copy:"©",reg:"®",
    hellip:"…",mdash:"—",ndash:"–",times:"×",yen:"¥",rarr:"→",bull:"•"};
  function decode(value) {
    return value.replace(/&(#x[\da-f]{1,6}|#\d{1,7}|[a-z]{2,10});/gi, (raw, key) => {
      if (key[0] !== "#") return Object.hasOwn(entities, key) ? entities[key] : raw;
      const n = key[1].toLowerCase() === "x" ? parseInt(key.slice(2),16) : Number(key.slice(1));
      return n >= 32 && n <= 0x10ffff && !(0xd800 <= n && n <= 0xdfff) ? String.fromCodePoint(n) : raw;
    });
  }
  function linkTarget(href) {
    if (/[\p{Cc}\p{Cf}\\]/u.test(href)) return;
    try {
      const url = new URL(href);
      if (["https:", "http:"].includes(url.protocol) && !url.username && !url.password) return url;
      if (/^mailto:[^\s?#%]+@[^\s?#%]+$/i.test(href)) return url;
    } catch { /* Relative paths are handled inside the workspace. */ }
  }
  function external(url) {
    const anchor = el("a");
    anchor.href = url.href;
    anchor.title = url.href;
    anchor.rel = "noopener noreferrer nofollow";
    anchor.target = "_blank";
    anchor.referrerPolicy = "no-referrer";
    return anchor;
  }
  function anchorKey(label) {
    return label.toLowerCase().trim().replace(/[^\p{L}\p{N}\p{M}_\s-]/gu, "").replace(/\s+/g, "-");
  }
  function showImage(box, label, src) {
    // Raster bytes only. Do not interpret SVG or issue network requests.
    const m = /^data:(image\/(?:png|jpeg|gif|webp));base64,([\dA-Za-z+/]+=*)$/i.exec(src);
    if (!m || m[2].length > 7000000) throw Error("画像を表示できません");
    const bytes = Uint8Array.from(atob(m[2]), c => c.charCodeAt(0));
    const fig = el("img", null, "md-image");
    const url = URL.createObjectURL(new Blob([bytes], {type:m[1]}));
    fig.alt = label;
    fig.onload = () => URL.revokeObjectURL(url);
    fig.onerror = () => { URL.revokeObjectURL(url); fig.replaceWith(el("span", label + "（画像を表示できません）")); };
    fig.src = url;
    box.replaceChildren(fig);
  }
  function reference(t, ctx, depth) {
    const href = decode(t.href || "").trim();
    const url = linkTarget(href);
    if (t.type === "image") {
      const span = el("span", null, "md-media"), alt = decode(t.text) || "画像";
      if (url && url.protocol !== "mailto:") {
        const a = external(url);
        a.textContent = alt + " ↗ " + url.hostname;
        span.append(a);
      } else if (href.startsWith("data:image/") && !ctx.live) {
        try { showImage(span, alt, href); } catch { span.textContent = alt; }
      } else if (ctx.resolve && !ctx.live && !/^(?:[a-z]+:|\/)/i.test(href)) {
        span.append(button(alt + " を表示", async e => {
          const b = e.currentTarget;
          b.disabled = true;
          try { showImage(span, alt, await ctx.resolve(href, true)); }
          catch (err) { b.textContent = err.message; }
        }, "md-link"));
      } else span.textContent = "〔画像　" + alt + "〕";
      return span;
    }
    let a;
    if (url) a = external(url);
    else if (href.startsWith("#")) {
      a = button("", () => {
        let key = href.slice(1);
        try { key = decodeURIComponent(key); } catch { /* keep literal fragment */ }
        ctx.anchors.get(anchorKey(key))?.scrollIntoView({block:"start"});
      }, "md-link");
    } else if (ctx.resolve && /^[^:/\\][^:]*\.(?:md|markdown)(?:#.*)?$/i.test(href)) {
      a = button("", () => ctx.resolve(href, false).catch(e => {a.textContent = e.message;}), "md-link");
    } else a = el("span");
    render(a, t.tokens, ctx, depth+1);
    return a;
  }
  const keywords = new Set(("async await def function class const let var if else elif then fi for of in while do done "+
    "try except catch throw finally yield from import export as return pass break continue new this self super "+
    "match case switch default extends implements enum interface public protected private static void int string bool "+
    "package func fn impl struct use pub mod type with not and or is lambda print echo select where group order by "+
    "update insert into values having limit join left right inner outer union on create table distinct null true false none").split(" "));
  function highlight(pre, code, lang) {
    if (!/^(?:js|jsx|javascript|typescript|ts|tsx|json|python|py|rb|ruby|java|go|rust|rs|c|cpp|c\+\+|cs|csharp|swift|php|kotlin|scala|sql|bash|sh|zsh|shell|powershell|toml|yaml|yml|diff|css|html|xml|vue)$/i.test(lang) || code.length > 50000) {
      pre.textContent = code;
      return;
    }
    let n = 0;
    const lines = code.split("\n");
    for (const [i, line] of lines.entries()) {
      if (i) pre.append("\n");
      if (lang === "diff") {
        pre.append(el("span",line, line.startsWith("+") ? "tok-string" : line.startsWith("-") ? "tok-del" : "tok-comment"));
        continue;
      }
      if (++n > 7000 || line.length > 4096) { pre.append(line); continue; }
      const re = /(?:\/\/|-- |#).*|\/\*.*?\*\/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\b(?:0x[\da-f]+|\d+(?:\.\d+)?)\b|[a-z_]\w*/gi;
      let pos = 0;
      for (const match of line.matchAll(re)) {
        const word = match[0], end = match.index + word.length;
        const kind = /^[/#-]/.test(word) ? "comment" : /^["'`]/.test(word) ? "string" :
          /^\d/.test(word) ? "number" : keywords.has(word.toLowerCase()) ? "keyword" :
          line[end] === "(" ? "call" : "";
        if (!kind || ++n > 7000) continue;
        pre.append(line.slice(pos,match.index),el("span",word,"tok-"+kind));
        pos = end;
      }
      pre.append(line.slice(pos));
    }
  }
  function snippet(t, live) {
    const lang = (t.lang || "").trim().split(/\s+/)[0].slice(0,40).toLowerCase();
    const code = t.text || "";
    const wrap = el("section", null, "snippet"), bar = el("div", null, "row"), pre = el("pre");
    pre.tabIndex = 0;
    bar.append(el("span", lang || "code"), el("span",null,"spacer"));
    const copy = button("コピー", () => copyText(code));
    copy.setAttribute("aria-label","コードをコピー");
    if (lang === "mermaid" || lang === "math" || lang === "latex") {
      const figure = lang === "mermaid" ? diagrams.draw(code) : equations.draw(code, true);
      if (figure) {
        wrap.classList.add("md-diagram");
        const view = el("div",null,"md-figure");
        view.append(figure);
        pre.hidden = true;
        const toggle = button("原文", () => {
          pre.hidden = !pre.hidden;
          view.hidden = !pre.hidden;
          toggle.textContent = pre.hidden ? "原文" : "表示";
        });
        bar.append(toggle);
        wrap.append(view);
      }
    }
    if (!live) bar.append(copy);
    highlight(pre,code,lang);
    wrap.prepend(bar);
    wrap.append(pre);
    return wrap;
  }

  function cellValue(cell) {
    const node = cell.cloneNode(true);
    for (const br of node.querySelectorAll("br")) br.replaceWith("\n");
    for (const math of node.querySelectorAll("math")) math.replaceWith(math.getAttribute("aria-label") || math.textContent);
    return node.textContent.trim();
  }
  // Spreadsheet programs can interpret pasted strings as formulas.
  function safeCell(text) {
    return /^\s*[=+\-@＝＋－＠]/u.test(text) && !/^[+-]?\d+(?:\.\d+)?$/.test(text) ? "'" + text : text;
  }
  function asText(rows) {
    return rows.map(row => row.map(v => safeCell(v.replace(/[\t\r\n]+/g," "))).join("\t")).join("\n");
  }
  function copyCells(rows) { return copyText(asText(rows)); }
  function csv(rows) {
    const text = rows.map(row => row.map(v => '"' + safeCell(v).replaceAll('"','""') + '"').join(",")).join("\r\n");
    save(new Blob(["\ufeff",text,"\r\n"],{type:"text/csv;charset=utf-8"}),"表.csv");
  }
  function table(source, ctx, depth) {
    ctx.cells = (ctx.cells || 0) + (source.rows.length+1)*source.header.length;
    if (ctx.cells > 25000 || source.header.length > 128) throw Error("Table size limit");
    const section = el("div",null,"md-grid"), scroll = el("div",null,"md-scroll");
    const grid = el("table"), header = grid.createTHead(), body = grid.createTBody();
    function addRow(target, cells, heading) {
      const tr = target.insertRow();
      for (const cell of cells) {
        const td = el(heading ? "th" : "td");
        if (heading) td.scope = "col";
        if (cell.align === "center" || cell.align === "right") td.className = "align-" + cell.align;
        render(td,cell.tokens,ctx,depth+1);
        tr.append(td);
      }
    }
    addRow(header,source.header,true);
    for (const row of source.rows) addRow(body,row,false);
    scroll.setAttribute("role","region");
    scroll.setAttribute("aria-label","表　横にスクロールできます");
    scroll.tabIndex = 0;
    scroll.append(grid);
    section.append(scroll);
    if (!ctx.live) {
      const rows = () => Array.from(grid.rows, r => Array.from(r.cells, cellValue));
      const bar = el("div",null,"md-table-actions");
      bar.append(el("small",source.rows.length+" 行"),el("span",null,"spacer"),
        button("表をコピー",() => copyCells(rows())), button("CSV",() => csv(rows())),
        button("Excel",e => office.exportTable(rows(),e.currentTarget)));
      section.append(bar);
    }
    return section;
  }
  function render(parent, tokens, ctx, depth) {
    if (depth > 48) throw Error("Nesting limit");
    for (const t of tokens || []) {
      if (++ctx.count > 36000) throw Error("Token limit");
      let node;
      switch (t.type) {
        case "space": continue;
        case "text":
          if (t.tokens) render(parent,t.tokens,ctx,depth+1);
          else parent.append(decode(t.text));
          continue;
        case "escape": parent.append(t.text); continue;
        case "html":
          if (/^<br\s*\/?>$/i.test(t.raw.trim())) parent.append(el("br"));
          else if (t.block) parent.append(el("pre",t.raw,"md-raw"));
          else parent.append(t.raw);
          continue;
        case "br": case "hr": parent.append(el(t.type)); continue;
        case "codespan": parent.append(el("code",t.text)); continue;
        case "code": parent.append(snippet(t,ctx.live)); continue;
        case "math": case "equation":
          parent.append(equations.draw(t.text,t.type==="equation") || el("code",t.raw));
          continue;
        case "table": parent.append(table(t,ctx,depth)); continue;
        case "image": case "link": parent.append(reference(t,ctx,depth)); continue;
        case "checkbox": {
          const check = el("input");
          check.type = "checkbox";
          check.checked = t.checked;
          check.disabled = true;
          check.setAttribute("aria-label",t.checked ? "完了" : "未完了");
          parent.append(check);
          continue;
        }
        case "list":
          node = el(t.ordered ? "ol" : "ul");
          if (t.ordered && Number.isInteger(t.start)) node.start = t.start;
          render(node,t.items,ctx,depth+1);
          parent.append(node);
          continue;
        case "list_item": node = el("li",null,t.task ? "md-task" : ""); break;
        case "heading": node = el("h"+t.depth); break;
        case "paragraph": node = el("p"); break;
        case "strong": case "em": case "del": case "blockquote": node = el(t.type); break;
        default: parent.append(t.raw || ""); continue;
      }
      render(node,t.tokens,ctx,depth+1);
      if (t.type === "heading") {
        const slug = anchorKey(node.textContent);
        if (!ctx.anchors.has(slug)) ctx.anchors.set(slug,node);
      }
      parent.append(node);
    }
  }
  return {show,clear,button,save,fileName,cellValue,copyCells,csv,asText};
})();
