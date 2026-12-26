// Model selection stays on /model so that history-sharing checks cannot be skipped.
(() => {
  const {register,close,edit,save,request,ask,actionBar,footer,button,group,wrap,spacer,
    fields,chip,tip,symbol,info,card,text,select,field,check,more,dirty} = preferences;
  const names = {
    openai:"OpenAI", responses:"OpenAI Responses", anthropic:"Anthropic", gemini:"Google Gemini",
    ollama:"Ollama", bedrock:"Amazon Bedrock", vertex:"Google Vertex AI", foundry:"Microsoft Foundry",
    demo:"オフラインデモ", compatible:"OpenAI 互換", studio:"LM Studio",
  };
  const sources = {
    ".env":".env", environment:"環境変数", "local file":"ローカル認証ファイル", none:"キーなし",
  };
  const cloud = ["bedrock","vertex","foundry"];
  const servers = [
    ["openai","Chat Completions"],["anthropic","Claude"],["gemini","Gemini API"],
    ["ollama","localhost · 11434"],["studio","localhost · 1234"],["compatible","独自の URL"],
  ];
  function use(name) {
    close();
    return act("model",{profile:name});
  }
  async function remove(row) {
    const ok = await ask("「"+row.name+"」を削除しますか？",
      "個人設定から接続先を削除します。会話履歴と共有の認証情報は残ります。",
      "削除", true, row.removableKey ? ".env からこの接続専用のキーも削除する" : "");
    if (ok) await save("delete", {name:row.name, confirmed:true, deleteKey:ok.checked}, "接続先を削除しました");
  }
  function render(root, rows, data) {
    if (data.override) root.append(tip("起動時の環境変数が既定の設定より優先されます。"));
    if (data.localOnly) root.append(tip("ローカル限定モードです。接続先には 127.0.0.1 または [::1] を指定できます。"));
    for (const row of rows) {
      const tags = [];
      if (row.active) tags.push(chip("使用中","good"));
      if (row.default) tags.push(chip("既定"));
      if (row.changed) tags.push(chip("未反映"));
      if (row.missing) tags.push(chip("要認証","bad"));
      if (row.unavailable) tags.push(chip("利用制限・設定エラー","bad"));
      const label = row.builtin ? names[row.backend] || row.name : row.name;
      const details = info(label, [row.builtin ? null : names[row.backend], row.model].filter(Boolean).join(" · "), tags,
        [row.baseUrl, row.backend !== "demo" && (sources[row.source] || "認証設定あり")].filter(Boolean).join("　"));
      if (row.changed) details.append(el("small","現在の接続　" + data.current.name + "　" + data.current.baseUrl));
      const actions = group();
      if (data.writable && row.form) {
        if (row.editable) actions.append(button("編集", () => form(data,row)));
        else actions.append(button("複製", () => form(data,row,true)));
      }
      if (data.writable && row.owned && !row.editable)
        actions.append(button("削除", () => remove(row), "pref-danger"));
      if (data.writable && !row.default && row.selectable && !row.missing && (row.owned || row.builtin)) {
        actions.append(button("既定にする", () => save("default", {name:row.name},
          "次回起動時の既定を「"+row.name+"」に変更しました"), "pref-text"));
      }
      if ((!row.active || row.changed) && row.selectable && !row.missing)
        actions.append(button(row.changed ? "変更を反映" : "使う", () => use(row.name), "primary"));
      const node = card(row.name,symbol("prefServer"),details,actions);
      node.classList.toggle("is-current",row.active);
      root.append(node);
    }
    if (data.writable) root.append(tip("「使う」はこの会話の送信先を切り替えます。「既定にする」は次回の起動から有効です。"));
  }

  function form(data, row = null, copy = false) {
    const original = row?.form || {};
    const updating = !!row && !copy;
    const shareable = copy && row.shareable;
    const presets = Object.fromEntries(data.presets.map(p=>[p.backend,p]));
    presets.compatible = {...presets.openai, baseUrl:"", model:"", keyEnv:""};
    presets.studio = {...presets.openai, baseUrl:"http://127.0.0.1:1234/v1", model:"", keyEnv:""};
    const source = original.backend || (data.localOnly ? "ollama" : "openai");
    const initial = source === "openai" && original.baseUrl && original.baseUrl !== presets.openai.baseUrl
        ? (original.baseUrl === presets.studio.baseUrl ? "studio" : "compatible") : source;
    const root = edit(updating ? "接続先を編集" : copy ? "接続先を複製" : "接続先を追加",
      updating ? "保存後に「変更を反映」を選ぶと、使用中の接続先も更新されます。" :
        "サービスを選び、接続名とモデルを設定してください。");
    const name = text("connName",copy ? row.name+"-copy" : row?.name || "", "例　work, local-ai");
    name.disabled = updating;
    let suggestion = "";
    function suggestName(service) {
      if (updating || (name.value.trim() && name.value !== suggestion)) return;
      const used = new Set(data.items.map(item=>item.name));
      const base = ({compatible:"my-api",studio:"lm-studio"})[service] || service+"-main";
      let value = base, i = 2;
      while (used.has(value)) value = base+"-"+i++;
      suggestion = name.value = value;
    }
    const backend = select("connType",Object.keys(presets).map(k=>[k,names[k]]),initial);
    backend.disabled = updating;
    const choices = wrap("pref-provider");
    for (const [id,caption] of servers) {
      const b = button(names[id], () => {
        if (backend.value === id) return;
        backend.value = id;
        dirty(); reset();
      });
      b.dataset.kind = id;
      b.append(el("small",caption));
      choices.append(b);
    }
    if (!updating) root.append(choices);
    root.append(fields(
      field("接続名", name, "半角英数字、ハイフン、_、. が使えます。", false),
      field("API 形式",backend,"",false),
    ));
    const base = text("connBase","","https://example.com/v1","url");
    const baseField = field("ベース URL",base,"");
    const baseHint = el("small");
    baseField.append(baseHint);
    const region = text("connRegion",original.region,"例　us-east-1");
    const project = text("connProject",original.project,"my-project");
    const resource = text("connResource",original.resource,"リソース名");
    const regionField = field("リージョン",region,"",false);
    const projectField = field("プロジェクト ID",project,"",false);
    const resourceField = field("リソース名",resource);
    const endpoint = fields(baseField,regionField,projectField,resourceField);
    root.append(endpoint);
    const model = text("connModel", "", "モデル ID を入力、または一覧から選択");
    const apiKey = text("connKey","","キーを入力","password");
    const auth = select("connAuth",[
      ...(updating ? [["keep","現在の認証を維持"]] : []),
      ...(shareable ? [["source","複製元の専用キーを共有"]] : []),
      ["auto","標準の認証情報を利用"], ["key","新しいキーを入力"], ["none","キーなし"],
    ]);
    const authLabel = field("認証方法", auth, "", false);
    const keyControl = field("APIキー", apiKey, "", false);
    const tokenHelp = el("small", "", "wide");
    const authBox = fields(authLabel,keyControl,tokenHelp);
    const list = wrap("pref-choices"), infoText = tip(""), results = wrap("pref-box");
    results.hidden = true;
    const probe = button("接続確認・モデルを取得", test, "", "connProbe");
    const tool = select("connTool",[
      ["native","標準（ネイティブ）"],["hermes","Hermes"],["json","JSON"],["qwen","Qwen"],["schema","Schema"],
    ],original.toolFormat || "native");
    const numeric = {};
    const extra = fields(field("ツールの形式", tool, "", false));
    for (const [k,label,placeholder,min,max] of [
      ["contextWindow","コンテキスト長","128000",1024,100000000],
      ["maxTokens","最大出力トークン","8192",1,100000000],
      ["temperature","Temperature","モデルに任せる",0,2],
      ["timeout","タイムアウト（秒）","120",0.01,86400],["retries","再試行回数","2",0,10],
    ]) {
      const node = text("conn-"+k,original[k],placeholder,"number");
      node.min = min; node.max = max;
      if (["temperature","timeout"].includes(k)) node.step="any";
      numeric[k] = node;
      extra.append(field(label,node,"",false));
    }
    const plan = text("connPlan", original.planModel, "使用中のモデルと同じ");
    const account = text("connAccount", original.accountId, "任意の識別名");
    extra.append(field("計画時のモデル",plan,"",false),field("アカウント識別子",account,"秘密情報を入力しないでください。",false),
      check("connStream","回答を順次表示",original.stream !== false),
      check("connStrip","思考ブロックを除外",original.stripThinking));
    const moreOptions = more("詳細設定",extra);
    const defaultCheck = check("connDefault","次回起動時の既定にする",updating && row.default);
    const modelRow = wrap("pref-line pref-model", field("モデル ID",model), probe);
    root.append(authBox,modelRow,
      infoText,results,moreOptions,defaultCheck);
    if (updating && row.default) $("connDefault").disabled = true;
    if (updating) actionBar(button("複製", async () => {
      if (await ask("保存済みの接続先を複製しますか？","保存済みの内容から新しい接続先を作ります。編集中の内容は破棄されます。","複製"))
        form(data,row,true);
    }, "pref-text"));
    const kind = () => presets[backend.value].backend;
    function normalizedBase() {
      // Accept both API roots and complete inference URLs copied from a provider.
      const tails = {openai:"/chat/completions", responses:"/responses", anthropic:"/messages", ollama:"/api/chat"};
      const tail = tails[kind()];
      const raw = base.value.trim().replace(/\/+$/,"");
      if (!tail || !raw.endsWith(tail) || raw.indexOf("/",raw.indexOf("://")+3)<0) return raw;
      const root = raw.slice(0,-tail.length);
      if (kind()==="anthropic" && root===presets.anthropic.baseUrl+"/v1") return presets.anthropic.baseUrl;
      return root;
    }
    function clearTest() {
      results.hidden = true;
      results.replaceChildren();
      infoText.textContent = "";
    }
    function authHint() {
      const key = presets[backend.value].keyEnv;
      const custom = !cloud.includes(kind()) && normalizedBase() !== presets[kind()].baseUrl;
      auth.querySelector('[value="auto"]').disabled = custom;
      auth.querySelector('[value="key"]').disabled = !data.envFile;
      if (shareable) {
        const same = kind() === row.backend && (cloud.includes(kind()) || normalizedBase() === row.baseUrl)
          && account.value.trim() === (original.accountId || "")
          && (!cloud.includes(kind()) || [[region,"region"],[project,"project"],[resource,"resource"]]
            .every(([input,key])=>!original[key] || input.value.trim()===original[key]));
        auth.querySelector('[value="source"]').disabled = !same;
        if (!same && auth.value==="source") auth.value = "key";
      }
      if (auth.value === "auto" && custom) auth.value = "none";
      const own = auth.value === "key";
      apiKey.disabled = !data.envFile;
      apiKey.placeholder = !data.envFile ? ".env 無効" : own ? "新しいキーを入力" : "入力すると専用キーを設定";
      tokenHelp.textContent = own
        ? "専用の変数で " + data.envFile + " に保存します。Git への追加やファイルの共有に注意してください。"
        : auth.value === "source" ? "「"+row.name+"」のキーを共有します。API 形式・URL・アカウントが同じ場合だけ利用できます。"
        : auth.value === "keep" ? (row.keyEnv || "現在の設定") + " · " + (sources[row.source] || "認証設定あり") + "。保存済みのキーは表示しません。"
        : auth.value === "auto" ? (key ? key + " など既存の認証情報を使用します。" : "標準の接続にはキーが不要です。")
        : "APIキーを付けずに接続します。";
    }
    function reset(first = false) {
      const preset = presets[backend.value];
      const hosted = cloud.includes(kind());
      suggestName(backend.value);
      for (const b of choices.children) b.setAttribute("aria-pressed",String(b.dataset.kind===backend.value));
      base.value = (first && original.baseUrl) || preset.baseUrl;
      baseHint.textContent = kind()==="openai" || kind()==="responses" ?
        "通常は /v1 までを指定します。/chat/completions や /responses は不要です。" :
        kind()==="ollama" ? "通常は http://127.0.0.1:11434 です。" : "API の基点を指定してください。";
      model.value = (first && original.model) || preset.model;
      baseField.hidden = hosted;
      regionField.hidden = !["vertex","bedrock"].includes(kind());
      projectField.hidden = kind() !== "vertex";
      resourceField.hidden = kind() !== "foundry";
      if (!first || !original.region) region.value = kind()==="vertex" ? "global" : "us-east-1";
      endpoint.hidden = authBox.hidden = moreOptions.hidden = kind()==="demo";
      probe.hidden = hosted || kind()==="demo";
      apiKey.value = "";
      auth.value = updating ? "keep" : first && shareable ? "source" : preset.keyEnv ? "auto" : "none";
      clearTest(); authHint();
    }
    backend.onchange = () => reset();
    for (const node of [base,project,region,resource,account]) node.oninput = () => { clearTest(); authHint(); };
    auth.onchange = () => { apiKey.value = ""; clearTest(); authHint(); };
    apiKey.oninput = () => { auth.value = "key"; clearTest(); authHint(); };
    reset(true);
    function values() {
      if (!baseField.hidden && !endpoint.hidden) {
        base.value = normalizedBase();
        if (!base.value) { base.focus(); throw Error("ベース URL を入力してください。"); }
      }
      const obj = {
        name:name.value.trim(), backend:kind(), baseUrl:base.value.trim(), model:model.value.trim(),
        create:!updating, auth:auth.value, apiKey:apiKey.value, project:project.value, region:region.value,
        sourceProfile:shareable ? row.name : undefined,
        resource:resource.value, stream:$("connStream").checked, stripThinking:$("connStrip").checked,
        toolFormat:tool.value, planModel:plan.value, accountId:account.value, default:$("connDefault").checked,
      };
      for (const [key,node] of Object.entries(numeric)) {
        if (!node.validity.valid) {
          moreOptions.open = true; node.reportValidity(); throw Error("詳細設定の数値を確認してください。");
        }
        if (node.value !== "") obj[key] = node.value;
      }
      return obj;
    }
    async function test() {
      clearTest();
      const args = values();
      if (!await ask("モデル一覧を取得しますか？",
          "接続先　" + args.baseUrl + "\n選択した認証情報を使って、モデル一覧だけを取得します。設定は保存しません。","取得")) return;
      const result = await request("probe", args, "接続を確認しています…");
      const ids = result.models;
      infoText.className = "pref-tip good";
      infoText.textContent = "接続できました。利用可能なモデル " + ids.length + " 件" + (result.truncated ? "（一部）" : "");
      const find = text("connFind","","モデル ID を検索","search");
      find.setAttribute("aria-label","モデル ID を検索");
      function draw() {
        list.replaceChildren();
        for (const id of ids.filter(i=>i.toLowerCase().includes(find.value.toLowerCase()))) {
          const pick = button(id, () => {
            model.value = id; results.hidden = true; dirty();
            infoText.textContent = id + " を選択しました。";
            model.focus();
          });
          pick.setAttribute("aria-pressed",String(id===model.value));
          list.append(pick);
        }
        if (!list.childElementCount) list.append(el("small","該当するモデルはありません。"));
      }
      find.oninput = draw;
      draw();
      if (ids.length) {
        if (ids.length>6) results.append(find);
        results.append(list);
        results.hidden = false;
        results.scrollIntoView({block:"nearest"});
      }
    }
    async function submit(switchNow) {
      const args = values();
      if (!args.name) { name.focus(); throw Error("接続名を入力してください。"); }
      if (!args.model) { model.focus(); throw Error("モデル ID を入力するか、一覧から選んでください。"); }
      const writes = args.auth === "key";
      const moved = cloud.includes(kind()) ?
        ["project","region","resource"].some(key=>original[key] && original[key]!==args[key]) :
        args.baseUrl.replace(/\/+$/,"")!==row?.baseUrl;
      const detached = updating && row.removableKey && args.auth !== "keep" && (!writes || moved);
      if (writes || detached) {
        if (writes && !args.apiKey.trim()) { apiKey.focus(); throw Error("APIキーを入力してください。"); }
        const ok = await ask(writes ? "専用のキーを保存しますか？" : "認証方法を変更しますか？",
          "接続先　"+(cloud.includes(kind()) ? names[kind()] : args.baseUrl)+
          "\n保存先　"+data.envFile+"\nこのファイルはほかの人に共有しないでください。","保存",false,
          detached ? ".env から以前の専用キーも削除する" : "");
        if (!ok) return;
        args.confirmed = true;
        args.deleteKey = ok.checked;
      }
      const result = await save("save",args,r=>r.missing ? "保存しました。利用するには認証情報を設定してください。" : "「"+r.name+"」を保存しました。");
      if (switchNow && !result.missing) await use(result.name);
    }
    footer(updating && button("削除", () => remove(row), "pref-danger"),spacer(),
      button("保存", () => submit(false),"","connSave"),
      button("保存して使う", () => submit(true),"primary","connUse"));
  }
  register("connections",{
    title:"接続先", icon:"prefServer", intro:"モデルと認証情報を管理し、会話の送信先を切り替えます。",
    filters:[["","すべて"],["own","個人設定"],["builtin","標準"],["active","使用中"]],
    key:r=>[r.name,r.model,names[r.backend],r.baseUrl].join(" "),
    matches:(r,f)=>!f || (f==="own" ? r.owned : r[f]), render, create:data=>form(data),
  });
})();
