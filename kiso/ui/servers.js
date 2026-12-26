// MCP lifecycle. Only a deliberate activation can start a command or connect.
(() => {
  const {register,edit,save,request,ask,notice,actionBar,footer,button,group,wrap,spacer,
    fields,box,heading,chip,tip,symbol,toggle,info,card,empty,text,area,select,field,check,more} = preferences;
  const status = {
    connected:"接続中", disabled:"無効", "needs-auth":"要ログイン", pending:"未接続", error:"接続失敗",
  };
  const origins = {user:"個人", plugin:"プラグイン", external:"外部設定"};
  const resultText = r => ({
    connected:"接続しました。", disabled:"無効な状態で保存しました。", "needs-auth":"認証が必要です。詳細からログインしてください。",
    error:"接続できません。コマンド、URL、認証方法を確認して再接続してください。",
  }[r.status] || "設定を更新しました。");
  async function remove(row) {
    const ok = await ask("「"+row.name+"」を削除しますか？",
      "接続を終了し、個人設定の登録とこのサーバーのローカルログインを解除します。","削除",true,
      row.bearer ? ".env から専用のトークンも削除する" : "");
    if (ok) await save("delete",{name:row.name,deleteKey:ok.checked,confirmed:true},"サーバーを削除しました");
  }
  async function change(row,op,enabled) {
    const label = op==="toggle" ? (enabled ? "有効化" : "無効化") :
      ({reconnect:"再接続",disconnect:"切断",logout:"ログアウト"})[op];
    const start = op==="reconnect" || enabled;
    const warning = start
      ? "信頼できる接続先だけ有効にしてください。ローカルのコマンドはこの端末で実行されます。"
      : op==="logout" ? "端末のログイン情報を消去し、対応している場合は認証先にも失効を依頼します。"
      : op==="disconnect" ? "一時的に切断します。再起動後も停止する場合は「無効化」を選択してください。"
      : row.owned ? "サーバーを停止し、次回も無効のままにします。" : "この会話の間だけ変更します。";
    if (!await ask("「"+row.name+"」を"+label+"しますか？",[row.endpoint,warning].filter(Boolean).join("\n"),label)) return;
    await save(op,{name:row.name,enabled,confirmed:true},r=> r.status ? resultText(r) :
      r.revocation==="failed" ? "端末の情報を削除しました。認証先での失効には失敗しました。" : label+"しました。",label+"しています…");
  }
  async function login(row) {
    if (!await ask("OAuth でログインしますか？",
        row.endpoint+"\n認証先の情報を取得します。表示されたドメインを確認してからログインを続けてください。","認証を開始")) return;
    const panel=$("prefAuth"), link=$("prefLoginLink"), cancel=$("prefCancelLogin");
    let finished = false, pending = false;
    panel.hidden = false; link.hidden = true; cancel.disabled = false;
    $("prefIssuer").textContent = "";
    cancel.onclick = async () => {
      cancel.disabled = true;
      try { await api("oauth",{cancel:true}); } catch { cancel.disabled=false; }
    };
    const timer = setInterval(async () => {
      if (pending || !link.hidden) return;
      pending = true;
      try {
        const result = await api("oauth",{});
        if (!finished && result.link) {
          const target = new URL(result.link);
          if (["http:","https:"].includes(target.protocol)) {
            link.href = target.href;
            $("prefIssuer").textContent = target.origin;
            link.hidden = false;
            link.focus();
          }
        }
      } catch { /* A failed poll is retried while the login request is pending. */ }
      finally { pending=false; }
    },350);
    try {
      await save("login",{name:row.name,confirmed:true},resultText,"ログインを待っています…");
    } finally {
      finished = true;
      clearInterval(timer);
      link.removeAttribute("href");
      panel.hidden = true;
    }
  }
  function detail(row) {
    const root = edit(row.name, [row.type,origins[row.origin],status[row.status]].join("　·　"));
    if (row.editable) actionBar(button("編集",()=>form(row),"","mcpEdit"));
    if (row.endpoint) root.append(tip(row.endpoint));
    if (!row.form && row.owned) root.append(tip("既存の認証情報や特殊な設定を含むため、編集を制限しています。"));
    if (!row.owned) root.append(tip("外部から読み込んだ定義です。接続の操作は今の会話にだけ反映されます。"));
    if (row.status==="error" || row.status==="needs-auth") root.append(tip(resultText(row),"bad"));
    const controls = group();
    if (row.mutable) {
      if (row.enabled) {
        controls.append(button("再接続",()=>change(row,"reconnect")));
        if (row.status==="connected") controls.append(button("切断",()=>change(row,"disconnect")));
      }
      if (row.oauth) {
        if (row.enabled) controls.append(button("ログイン",()=>login(row),row.status==="needs-auth"?"primary":""));
        controls.append(button("ログアウト",()=>change(row,"logout")));
      }
      controls.append(button(row.enabled?"無効化":"有効化",()=>change(row,"toggle",!row.enabled),"pref-text"));
    }
    root.append(controls);
    const available = box(heading("公開ツール · "+row.tools.length));
    if (row.tools.length) {
      const state = wrap("pref-tags",...row.tools.map(t=>chip(t)));
      available.append(state,button("このサーバーのツールを管理",async ()=>{
        await preferences.load("tools");
        $("prefFilter").value = "mcp";
        $("prefSearch").value = "mcp__"+row.name+"__";
        $("prefSearch").dispatchEvent(new Event("input"));
      },"pref-text"));
    } else available.append(el("small",row.status==="connected"?"公開されたツールはありません。":"接続すると利用できるツールが表示されます。"));
    root.append(available);
    if (row.prompts.length) root.append(box(heading("公開プロンプト"),wrap("pref-tags",...row.prompts.map(p=>chip(p)))));
    if (row.owned) footer(button("削除",()=>remove(row),"pref-danger"));
  }
  function form(row = null) {
    const prev = row?.form || {};
    const root = edit(row ? "MCP サーバーを編集" : "MCP サーバーを追加",
      "接続方式に合わせてコマンドまたは URL を指定します。");
    const id = text("mcpName",row?.name,"例　calendar");
    id.disabled = !!row;
    const type = select("mcpType",[
      ["http","HTTP（Streamable HTTP）"],["stdio","ローカルコマンド（stdio）"],["sse","SSE"],
    ],prev.type || "http");
    const url = text("mcpUrl",prev.url,"https://example.com/mcp","url");
    const command = text("mcpCommand",prev.command,"例　python3");
    const args = area("mcpArgs",prev.args?.join("\n"),"例　-m\nmy_mcp_server",3);
    const cwd = text("mcpCwd",prev.cwd,"現在の作業フォルダー");
    const local = fields(field("コマンド",command,"プログラムの名前またはファイルのパスのみ指定します。"),
      field("引数",args,"1 行に 1 つ。引用符や認証情報は入力しないでください。"),field("実行フォルダー",cwd));
    const auth = select("mcpAuth",[
      ...(row?.bearer ? [["keep","保存済みのトークンを維持"]] : []),
      ["auto","なし / OAuth"],["token","Bearer トークンを入力"],
    ]);
    const token = text("mcpToken","","新しいトークン","password");
    const tokenField = field("Bearer トークン",token,"接続先専用の変数で .env に保存します。");
    const client = text("mcpClient",prev.clientId,"自動登録");
    const port = text("mcpPort",prev.callbackPort,"自動","number");
    const oauth = more("OAuth の詳細",fields(field("クライアント ID",client,"",false),field("コールバックポート",port,"",false)));
    const remote = box(field("接続 URL",url,"HTTPS またはローカルの HTTP を指定してください。"),
      field("認証",auth,"OAuth が必要な場合は保存後に「詳細」からログインできます。"),tokenField,oauth);
    const timeout = text("mcpTimeout",prev.timeout ?? 30,"30","number");
    const refs = area("mcpRefs",Object.entries(prev.refs || {}).map(([k,v])=>k+"="+v).join("\n"),"",3);
    const refsField = field("環境変数",refs,"起動時の環境変数を参照します。.env の中身はコマンドに渡しません。");
    const enabled = check("mcpEnable","保存して接続する（次回起動時も自動接続）",row?.enabled ?? true);
    const caution = tip("");
    root.append(fields(field("サーバー名",id,"",false),field("接続方式",type,"",false)),
      remote,local,more("ヘッダー・環境変数・タイムアウト",fields(refsField,field("タイムアウト（秒）",timeout))),
      enabled,caution);
    function update() {
      const isLocal = type.value==="stdio";
      local.hidden = !isLocal;
      remote.hidden = isLocal;
      tokenField.hidden = auth.value!=="token";
      oauth.hidden = auth.value!=="auto";
      refsField.querySelector("label").textContent = isLocal ? "環境変数" : "HTTP ヘッダー";
      refs.placeholder = isLocal ? "SERVICE_KEY=$"+"{SERVICE_KEY}" : "X-Api-Key=$"+"{SERVICE_KEY}";
      caution.textContent = isLocal
        ? "有効にすると、この端末の権限でプログラムが起動します。信頼できるコマンドだけ登録してください。"
        : "接続時にサーバーからツールとプロンプトの一覧を取得します。";
    }
    type.onchange = () => { token.value=""; refs.value=""; update(); };
    auth.onchange = () => { token.value=""; update(); };
    update();
    async function submit() {
      const isLocal = type.value==="stdio", active = $("mcpEnable").checked;
      const mapping = Object.create(null);
      for (const entry of refs.value.split("\n").filter(x=>x.trim())) {
        const split = entry.indexOf("=");
        if (split<1) throw Error("ヘッダーと環境変数は 1 行ごとに 名前=値 の形式で入力してください。");
        mapping[entry.slice(0,split).trim()] = entry.slice(split+1).trim();
      }
      if (!id.value.trim()) {id.focus(); throw Error("サーバー名を入力してください。");}
      const target = isLocal ? command.value.trim() : url.value.trim();
      if (!target) throw Error(isLocal ? "コマンドを指定してください。" : "接続 URL を指定してください。");
      const warning = !active ? "無効な状態で保存します。" : isLocal ?
        "この端末で以下のプログラムを実行します。内容と提供元を確認してください。" : "このサーバーに接続します。";
      const detached = row?.bearer && (isLocal || auth.value==="auto" || url.value.trim()!==prev.url);
      const ok = await ask("「"+id.value.trim()+"」を保存しますか？",warning+"\n"+target+
          (isLocal && args.value ? "\n"+args.value : "")+
          (!isLocal && auth.value==="token" ? "\n専用のトークンを .env に保存します。" : ""),
          active ? "保存して接続" : "保存", false, detached ? ".env から以前の専用トークンも削除する" : "");
      if (!ok) return;
      await save("save",{
        name:id.value.trim(),create:!row,confirmed:true,deleteKey:ok.checked,enabled:active,type:type.value,timeout:timeout.value,
        command:command.value.trim(),args:args.value.split("\n").filter(v=>v.length),cwd:cwd.value,
        url:url.value.trim(),auth:isLocal?"auto":auth.value,token:isLocal?"":token.value,clientId:client.value,
        callbackPort:port.value,refs:mapping,
      },resultText,active?"接続しています…":"保存しています…");
    }
    footer(row && button("削除",()=>remove(row),"pref-danger"),spacer(),button("保存",submit,"primary","mcpSave"));
  }
  register("mcp",{
    title:"MCP",icon:"prefLink",intro:"外部サービスと連携し、サーバーが提供するツールを使えます。",
    filters:[["","すべて"],["connected","接続中"],["error","接続失敗"],["needs-auth","要ログイン"],["disabled","無効"]],
    key:r=>[r.name,r.type,r.endpoint,...r.tools].join(" "),matches:(r,f)=>!f || f===r.status,
    create:()=>form(),
    render:(root,rows,data)=>{
      if (!rows.length) root.append(empty("MCP サーバーは未登録です",
        "お使いのサービスの MCP 用 URL またはローカルのコマンドを登録すると、接続状態と利用できるツールがここに表示されます。",
        data.writable && button("サーバーを追加",()=>form(),"primary")));
      for (const row of rows) {
        const tags = [chip(status[row.status]||row.status,row.status==="connected"?"good":["error","needs-auth"].includes(row.status)?"bad":""),chip(origins[row.origin])];
        const control = toggle(row.name,row.enabled,enabled=>change(row,"toggle",enabled));
        control.disabled = !row.mutable;
        const details = info(row.name,row.endpoint,tags,row.type + "　·　ツール "+row.tools.length+" 件");
        const actions = group(row.editable && button("編集",()=>form(row),"pref-text"),button("詳細",()=>detail(row)),control);
        root.append(card(row.name,symbol("prefLink"),details,actions));
      }
    },
  });
})();
