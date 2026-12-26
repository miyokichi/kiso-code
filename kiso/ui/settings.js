// Dialog state is local to this browser tab. Never persist drafts or credential inputs.
const preferences = (() => {
  const dialog = $("settingsDialog"), body = $("prefBody"), scroller = $("prefScroll");
  const search = $("prefSearch"), filter = $("prefFilter"), foot = $("prefFoot");
  const views = new Map();
  let section, data, editing = false, dirty = false, working = false, offset = 0;
  const view = () => views.get(section);
  const notice = msg => { $("prefMessage").textContent = msg || ""; };
  function fail(error) {
    notice("");
    $("prefError").textContent = error?.message || String(error || "");
  }
  function safe(fn) {
    return async (...args) => {
      if (working) return;
      try { fail(""); await fn(...args); } catch (err) { fail(err); }
    };
  }
  function icon(id) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const use = document.createElementNS(svg.namespaceURI, "use");
    use.setAttribute("href", "#" + id);
    svg.setAttribute("aria-hidden", "true");
    svg.append(use);
    return svg;
  }
  function wrap(cls, ...items) {
    const node = el("div", null, cls);
    node.append(...items.filter(Boolean));
    return node;
  }
  const spacer = () => el("span", null, "spacer");
  const group = (...items) => wrap("pref-buttons", ...items);
  const fields = (...items) => wrap("pref-fields", ...items);
  const box = (...items) => wrap("pref-box", ...items);
  const heading = text => el("h3", text, "pref-heading");
  const chip = (text, tone = "") => el("span", text, "pref-chip " + tone);
  const tip = (text, tone = "") => el("p", text, "pref-tip " + tone);
  const symbol = id => wrap("pref-symbol", icon(id));
  function button(label, fn, cls = "", id = "") {
    const btn = el("button", label, cls);
    btn.type = "button";
    if (id) btn.id = id;
    btn.onclick = safe(fn);
    return btn;
  }
  function glyph(name, label, fn) {
    const btn = button("", fn, "icon");
    btn.title = label;
    btn.setAttribute("aria-label", label);
    btn.append(icon(name));
    return btn;
  }
  function toggle(label, value, fn) {
    const btn = button("", () => fn(!value), "pref-switch");
    btn.setAttribute("role", "switch");
    btn.setAttribute("aria-label", label);
    btn.setAttribute("aria-checked", String(value));
    btn.title = label + (value ? " を無効化" : " を有効化");
    return btn;
  }
  function info(title, description, tags = [], extra = "") {
    return wrap("pref-detail", wrap("pref-tags", el("b", title), ...tags),
      description && el("p", description), extra && el("small", extra));
  }
  function card(key, ...items) {
    const node = wrap("pref-card", ...items);
    node.dataset.key = key;
    return node;
  }
  function empty(label, help, ...actions) {
    return wrap("pref-empty", symbol(view().icon), el("h3", label), el("p", help), group(...actions));
  }
  function text(id, value = "", placeholder = "", type = "text") {
    const node = el("input");
    node.type = type;
    node.id = id;
    node.placeholder = placeholder;
    node.autocomplete = type === "password" ? "new-password" : "off";
    node.spellcheck = false;
    node.value = value ?? "";
    return node;
  }
  function area(id, value, placeholder, rows = 4) {
    return Object.assign(el("textarea", "", "mono"), {
      id, value: value || "", placeholder: placeholder || "", rows, spellcheck: false,
    });
  }
  function select(id, options, value) {
    const node = el("select");
    if (id) node.id = id;
    for (const [key,label] of options) node.add(new Option(label,key));
    if (value != null) node.value = value;
    return node;
  }
  function field(label, input, help = "", wide = true) {
    const root = el("div", null, "pref-field" + (wide ? " wide" : ""));
    const caption = el("label", label);
    caption.htmlFor = input.id;
    root.append(caption, input);
    if (help) {
      const hint = el("small", help);
      hint.id = input.id + "-hint";
      input.setAttribute("aria-describedby", hint.id);
      root.append(hint);
    }
    return root;
  }
  function check(id, label, active = false) {
    const root = el("label", "", "pref-check");
    const input = Object.assign(el("input"), {type:"checkbox", id, checked:active});
    root.append(input, el("span", label));
    return root;
  }
  function more(label, ...items) {
    const root = el("details");
    root.append(el("summary", label), ...items);
    return root;
  }
  function upload(title, help, accept, fn) {
    const pick = Object.assign(el("input"), {type:"file", accept, hidden:true});
    const root = wrap("pref-upload", pick, button(title, () => pick.click()), el("p", help));
    const choose = safe(async files => {
      if (!files?.length) return;
      if (files.length !== 1) throw Error("ファイルを1つ選んでください。");
      try { await fn(files[0]); } finally { pick.value = ""; }
    });
    pick.onchange = () => choose(pick.files);
    root.ondragover = e => { e.preventDefault(); root.classList.add("drag"); };
    root.ondragleave = () => root.classList.remove("drag");
    root.ondrop = e => {
      e.stopPropagation(); e.preventDefault(); root.classList.remove("drag");
      choose(e.dataTransfer.files);
    };
    return root;
  }
  function ask(title, msg, label = "続行", danger = false, option = "") {
    const dlg = $("prefConfirm"), yes = $("prefYes"), no = $("prefNo");
    $("prefConfirmTitle").textContent = title;
    $("prefConfirmText").textContent = msg;
    $("prefOption").hidden = !option;
    $("prefOptionLabel").textContent = option;
    $("prefOptionValue").checked = false;
    yes.textContent = label;
    yes.className = danger ? "destructive" : "primary";
    return new Promise(resolve => {
      const done = accepted => {
        dlg.close();
        resolve(accepted ? {checked:$("prefOptionValue").checked} : null);
      };
      dlg.oncancel = e => { e.preventDefault(); done(false); };
      no.onclick = () => done(false);
      yes.onclick = () => done(true);
      dlg.showModal();
    });
  }
  const discard = async () => !dirty || await ask("編集を終了しますか？",
    "保存していない入力内容は破棄されます。", "破棄して戻る", true);
  function busy(value, message) {
    working = value;
    dialog.setAttribute("aria-busy", String(value));
    for (const part of [$("prefTabs"), $("prefHead"), body, foot]) part.inert = value;
    notice(value ? message : "");
  }
  async function request(op, args = {}, message = "") {
    if (working) throw Error("処理中です。");
    busy(true, message);
    try {
      return await api("settings", {...args, section, op, revision:data?.revision});
    } finally { busy(false); }
  }
  function resetForm() {
    for (const p of body.querySelectorAll('input[type="password"]')) p.value = "";
    body.replaceChildren();
    foot.replaceChildren();
    foot.hidden = true;
    $("prefActions").replaceChildren();
    $("prefError").textContent = "";
    notice("");
    dirty = false;
  }
  function actionBar(...items) {
    $("prefActions").replaceChildren(...items.filter(Boolean));
  }
  function footer(...items) {
    foot.replaceChildren(...items.filter(Boolean));
    foot.hidden = !foot.childElementCount;
  }
  function edit(title, intro = "") {
    if (!editing) offset = scroller.scrollTop;
    resetForm();
    editing = true;
    $("prefHeading").textContent = title;
    $("prefIntro").textContent = intro;
    $("prefToolbar").hidden = true;
    $("prefBackButton").hidden = false;
    $("prefHeading").focus({preventScroll:true});
    scroller.scrollTop = 0;
    return body;
  }
  function draw() {
    const config = view(), q = search.value.toLowerCase().trim();
    const selected = filter.value;
    const match = item => (config.matches?.(item, selected) ?? true)
      && (!q || config.key(item).toLowerCase().includes(q));
    const rows = data.items.filter(match);
    $("prefCount").textContent = rows.length + " / " + data.items.length + " 件";
    body.replaceChildren();
    footer();
    if (!data.writable) body.append(tip("現在の起動設定では閲覧のみです。"));
    if (!rows.length && data.items.length) {
      body.append(empty("該当する項目はありません", "検索語や絞り込み条件を変えてください。",
        button("絞り込みを解除", () => { search.value = filter.value = ""; draw(); })));
    } else config.render(body, rows, data);
  }
  function list(restore = false) {
    const config = view();
    resetForm();
    editing = false;
    $("prefHeading").textContent = config.title;
    $("prefIntro").textContent = config.intro;
    $("prefToolbar").hidden = !data.items.length;
    $("prefBackButton").hidden = true;
    search.placeholder = config.title + "を検索";
    const selected = restore ? filter.value : "";
    if (!restore) search.value = "";
    filter.replaceChildren(...config.filters.map(([key,label]) => new Option(label,key)));
    if (config.filters.some(([key]) => key === selected)) filter.value = selected;
    const actions = [];
    if (data.writable && config.extra) actions.push(...config.extra(data));
    const reload = config.reload && data.writable ? config.reload : null;
    actions.push(glyph("prefReload", reload ? "スキルを再読み込み" : "一覧を更新", reload || (() => load(section,true))));
    if (data.writable && config.create) {
      const add = button(config.add || "追加", () => config.create(data), "primary", "prefAddButton");
      add.prepend(icon("prefAdd"));
      actions.push(add);
    }
    actionBar(...actions);
    draw();
    scroller.scrollTop = restore ? offset : 0;
  }
  async function load(name, restore = false) {
    if (restore && !editing) offset = scroller.scrollTop;
    section = name;
    for (const b of $("prefTabs").children)
      b.setAttribute("aria-pressed",String(b.dataset.section === name));
    resetForm();
    data = null;
    editing = false;
    $("prefBackButton").hidden = $("prefToolbar").hidden = true;
    $("prefHeading").textContent = view().title;
    $("prefIntro").textContent = "";
    try {
      data = await request("list");
      list(restore);
    } catch (err) {
      fail(err);
      body.append(button("再読み込み", () => load(name)));
    }
  }
  async function save(op, args, success = "保存しました", message = "保存しています…") {
    const result = await request(op, args, message);
    dirty = false;
    cache = null;
    hideHints();
    // Keep the form inert until the saved settings and the new session
    // state agree. load() synchronously takes over the busy indicator.
    busy(true, "設定を反映しています…");
    try { await refresh(); } finally { busy(false); }
    await load(section, true);
    if (success) notice(typeof success === "function" ? success(result) : success);
    return result;
  }
  async function back() {
    if (await discard()) {
      list(true);
      $("prefHeading").focus({preventScroll:true});
    }
  }
  function register(name, options) {
    views.set(name, options);
    const tab = button(options.title, async () => {
      if (await discard()) await load(name);
    });
    tab.dataset.section = name;
    tab.prepend(icon(options.icon));
    $("prefTabs").append(tab);
  }
  const open = safe(async (name = "connections") => {
    if (state.busy || sending || exiting || dialog.open) return;
    sidebar(false); hideHints();
    if ($("workDialog").open) $("workDialog").close();
    dialog.showModal();
    await load(name);
    $("prefHeading").focus({preventScroll:true});
  });
  function close() {
    resetForm();
    dialog.close();
    data = null;
    section = null;
    editing = false;
    search.value = "";
  }
  const leave = safe(async () => { if (await discard()) close(); });
  $("settingsOpen").onclick = $("connectionsOpen").onclick = () => open();
  $("manageSkills").onclick = () => open("skills");
  $("settingsClose").onclick = leave;
  $("prefBackButton").onclick = safe(back);
  dialog.oncancel = e => { e.preventDefault(); if (editing) safe(back)(); else leave(); };
  body.addEventListener("input", e => {
    if (editing && !e.target.matches('[type="search"],[type="file"]')) dirty = true;
  });
  search.oninput = filter.onchange = safe(() => { draw(); scroller.scrollTop = 0; });
  return {register,open,close,back,edit,list,load,save,request,ask,notice,fail,safe,actionBar,footer,
    unsaved:()=>dialog.open && dirty, working:()=>working,
    button,glyph,icon,wrap,spacer,group,fields,box,heading,chip,tip,symbol,toggle,info,card,empty,
    text,area,select,field,check,more,upload, dirty:() => { dirty = true; }};
})();
