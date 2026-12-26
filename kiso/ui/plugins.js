// A plugin registration is separate from its inert, single-use preview.
(() => {
  const {register,edit,save,request,ask,actionBar,footer,button,group,wrap,spacer,
    box,heading,chip,tip,symbol,toggle,info,card,empty,text,field,check,upload} = preferences;
  const reloadHint = "変更時にプラグインを再読み込みし、登録済みの MCP サーバーを再接続します。";
  const warning = "フックや MCP、言語サーバーがこの端末でコマンドを実行することがあります。信頼できる提供元だけ有効にしてください。";
  const done = message => r => message + (r.errors ? "　未接続の MCP があります。MCP の状態を確認してください。" : "");
  function entries(items) {
    return items.map(item=>{
      const list = box(wrap("pref-tags",heading(item.name),chip(item.version)),item.description && el("p",item.description));
      for (const [key,label] of [["skills","スキル"],["agents","エージェント"],["mcp","MCP"]]) {
        if (item[key].length) list.append(el("small",label),wrap("pref-tags",...item[key].map(n=>chip(n))));
      }
      return list;
    });
  }
  async function remove(row) {
    if (!await ask("「"+row.title+"」の登録を解除しますか？",
      "個人設定と Kiso が保管した ZIP を削除します。元のフォルダーや ZIP は残ります。\n"+reloadHint,"登録を解除",true)) return;
    await save("delete",{id:row.id,confirmed:true},done("登録を解除しました。"),"登録を解除しています…");
  }
  async function change(row,enabled) {
    const label = enabled ? "有効化" : "無効化";
    if (!await ask("「"+row.title+"」を"+label+"しますか？",
        [row.source,enabled && warning,reloadHint].filter(Boolean).join("\n"),label)) return;
    await save("toggle",{id:row.id,confirmed:true,enabled},done(label+"しました。"),"再読み込みしています…");
  }
  function showReport(root,report) {
    root.append(...entries(report.entries));
    const groups = [["hooks","フック"],["languages","言語サーバー"],["workflows","ワークフロー"],["servers","MCP"]];
    for (const [key,label] of groups)
      if (report[key].length) root.append(info(label,report[key].join("、")));
    if (report.sha256) root.append(tip("SHA-256　"+report.sha256));
  }
  async function detail(row) {
    const root = edit("プラグインの詳細",row.title);
    root.append(tip(row.source));
    if (!row.owned) root.append(tip("起動時の指定またはプロジェクトから読み込まれています。元の設定で管理します。"));
    if (!row.enabled) root.append(tip("現在は無効です。ここで内容を確認してもプラグインは実行されません。"));
    if (row.owned && !/^https?:\/\//.test(row.source)) {
      try {
        const report = await request("detail",{id:row.id},"登録先の内容を確認しています…");
        showReport(root,report);
      } catch (error) {
        root.append(tip("登録先の内容を確認できませんでした。"+error.message,"bad"),...entries(row.entries));
      }
    } else root.append(...entries(row.entries));
    if (row.owned) footer(button("登録を解除",()=>remove(row),"pref-danger"),spacer(),
      button(row.enabled?"無効化":"有効化",()=>change(row,!row.enabled),"primary"));
  }
  async function inspect(params) {
    if (params.source?.startsWith("https://")) {
      if (!await ask("ZIP を取得しますか？",params.source+"\nこの段階ではプラグインを実行しません。","取得")) return;
      params.confirmed = true;
    }
    const report = await request("inspect",params,"プラグインの内容を確認しています…");
    const root = edit("追加する内容の確認","プラグインはまだ保存・実行されていません。");
    const replacing = !!report.replaces;
    if (replacing) root.append(tip("登録済みのプラグインを置き換えます。\n現在の登録先　"+report.replaces));
    showReport(root,report);
    root.append(tip("登録先　"+report.source),
      tip(warning,"bad"),check("pluginEnable",replacing?"更新後に有効にする":"追加と同時に有効にする",report.wasEnabled));
    footer(button("選び直す",()=>create()),spacer(),button(replacing ? "更新" : "追加", async ()=>{
      const enabled = $("pluginEnable").checked;
      if (replacing) {
        if (!await ask("プラグインを置き換えますか？","前の登録と保管 ZIP を置き換えます。\n"+warning+"\n"+reloadHint,"更新",true)) return;
      } else if (enabled && !await ask("プラグインを有効にしますか？",warning+"\n"+reloadHint,"有効化して追加")) return;
      await save("install",{enabled,preview:report.preview,replace:replacing,confirmed:true},
        done(replacing ? "プラグインを更新しました。" : enabled?"有効にしました。":"無効な状態で追加しました。"),"登録しています…");
    },"primary","pluginInstall"));
  }
  function create() {
    const root = edit("プラグインを追加","追加するスキルやプログラムを、登録前に確認できます。");
    const source = text("pluginSource","","フォルダーのパス、ZIP のパス、または https://…");
    const file = upload("ZIP を選択","またはここにドロップ（5 MB まで）",".zip,application/zip",async f=>{
      if (f.size>5000000 || !f.name.toLowerCase().endsWith(".zip")) throw Error("5 MB 以内の ZIP を選んでください。");
      const bytes = await new Promise((resolve,reject)=>{
        const reader = new FileReader();
        reader.onerror = () => reject(Error("ファイルを読み込めませんでした。"));
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.readAsDataURL(f);
      });
      await inspect({archive:bytes});
    });
    root.append(file,heading("または保存場所を指定"),
      field("フォルダー・ZIP・URL",source,"plugin.json を含むフォルダーか、公開 HTTPS の ZIP に対応しています。"),
      group(button("内容を確認",()=>inspect({source:source.value.trim()}),"primary","pluginInspect")),
      tip("フォルダーは元の場所を参照します。ZIP は個人設定にコピーし、次回からは保存したファイルを使います。"));
    actionBar(button("マーケット",markets,"pref-text"));
  }
  async function markets() {
    const {markets:catalogs} = await request("catalog",{},"登録済みのカタログを読み込んでいます…");
    const root = edit("マーケットプレイス","ローカルのカタログからプラグインを選んで登録できます。");
    const folder = text("marketPath","","marketplace.json があるフォルダーのパス");
    root.append(box(field("カタログのフォルダー",folder),group(button("登録",async ()=>{
      if (!folder.value.trim()) throw Error("フォルダーのパスを指定してください。");
      if (!await ask("カタログを登録しますか？",folder.value+"\n登録後もプラグインは個別に追加するまで動作しません。","登録")) return;
      await save("addMarket",{source:folder.value,confirmed:true},"カタログを登録しました。");
      await markets();
    },"primary"))));
    for (const market of catalogs) {
      const head = wrap("pref-line",heading(market.name),spacer(),
        market.owned && button("解除",async ()=>{
          if (!await ask("カタログを解除しますか？","追加済みのプラグインは残ります。","解除",true)) return;
          await save("removeMarket",{name:market.name,confirmed:true},"カタログの登録を解除しました。");
        },"pref-danger"));
      root.append(head);
      if (market.error) root.append(tip("カタログを読み込めませんでした。","bad"));
      for (const item of market.plugins)
        root.append(card(item.name,info(item.name,item.description),button("確認",()=>inspect({source:item.name}))));
    }
  }
  register("plugins",{
    title:"プラグイン",icon:"prefBox",intro:"スキルや外部ツールをまとめて追加し、提供元ごとに管理します。",
    filters:[["","すべて"],["on","有効"],["off","無効"],["own","個人設定"]],
    extra:()=>[button("マーケット",markets,"pref-text")],
    key:r=>[r.title,r.source,...r.entries.flatMap(e=>[e.description,...e.skills,...e.mcp])].join(" "),
    matches:(r,f)=>!f || (f==="own" ? r.owned : f==="on" ? r.enabled : !r.enabled),
    create,render:(root,rows,data)=>{
      if (!rows.length) root.append(empty("プラグインは未登録です",
        "ローカルのフォルダーや ZIP、マーケットプレイスから追加できます。内容を確認してから有効にしましょう。",
        data.writable && button("プラグインを追加",create,"primary")));
      for (const row of rows) {
        const tags=[chip(row.enabled?"有効":"無効",row.enabled?"good":""),chip(row.owned?"個人":"外部設定")];
        const control = toggle(row.title,row.enabled,enabled=>change(row,enabled));
        control.disabled = !row.owned || !data.writable;
        root.append(card(row.title,symbol("prefBox"),info(row.title,row.entries.map(e=>e.description).filter(Boolean).join("　"),tags,row.source),
          group(button("詳細",()=>detail(row)),control)));
      }
      if (data.writable && rows.length) footer(el("small","元のフォルダーを変更したときに再読み込みします。"),button("再読み込み",async ()=>{
        if (await ask("再読み込みしますか？",reloadHint+"\n"+warning,"再読み込み"))
          await save("reload",{confirmed:true},done("再読み込みしました。"),"再読み込みしています…");
      }));
    },
  });
})();
