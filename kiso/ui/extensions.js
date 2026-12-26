// Skill documents and exact tool controls. Buttons never execute a prompt directly.
(() => {
  const {register,edit,save,request,ask,actionBar,footer,button,group,wrap,spacer,fields,box,heading,
    chip,tip,toggle,info,text,area,select,field,check,upload,dirty,close,safe} = preferences;
  const origin = {user:"個人",plugin:"プラグイン",project:"プロジェクト",bundled:"組み込み"};
  function insert(row) {
    close();
    addDraft("/" + row.name + " ");
  }
  function exportFile(name,source) {
    markdown.save(new Blob([source],{type:"text/markdown;charset=utf-8"}),markdown.fileName(name)+".md");
  }
  async function detail(row,data) {
    const doc = await request("detail",{name:row.name});
    const root = edit(row.title, "/"+row.name+"　·　"+origin[row.origin]);
    const bar = [];
    if (data.writable) {
      if (row.editable) bar.push(button("編集",()=>form(row,doc), "", "skillEdit"));
      bar.push(button("複製",()=>form(row,doc,true)));
    }
    bar.push(button("書き出す",()=>exportFile(row.name,doc.source)));
    actionBar(...bar);
    if (doc.location) root.append(el("small",doc.location,"mono"));
    if (!row.trusted) root.append(tip("このプロジェクトは未信頼です。複製前に指示の内容を確認してください。","bad"));
    root.append(heading("説明"),el("p",doc.description),heading("スキルの内容"));
    const preview = wrap("pref-preview");
    root.append(preview,preferences.more("SKILL.md 全文",el("pre",doc.source,"pref-read")));
    markdown.show(preview,doc.body);
    footer(row.editable && data.writable && button("削除",()=>remove(row,doc),"pref-danger"),
      spacer(), row.manual && button("会話で使う",()=>insert(row),"primary"));
  }
  async function remove(row,doc) {
    if (!await ask("「"+row.name+"」を削除しますか？",
        "スキルの定義ファイルだけを削除します。同じフォルダーの補助ファイルは残ります。","削除",true)) return;
    await save("delete",{name:row.name,version:doc.version,confirmed:true},"スキルを削除しました");
  }
  function form(row = null, doc = null, copy = false) {
    const updating = !!row && !copy;
    const root = edit(updating ? "スキルを編集" : copy ? "スキルを複製" : "スキルを作成",
      "個人用の SKILL.md として保存します。$ARGUMENTS に依頼文が入ります。");
    const id = text("skillId",copy ? row.name.replace(/[^\p{L}\p{N}_-]/gu,"-")+"-copy" : row?.name, "例　weekly-report");
    id.disabled = updating;
    const desc = text("skillDescription",updating ? doc.summary : doc?.description,"例　今週のメモから上司向けの週報を作る");
    const prompt = area("skillPrompt",doc?.body,"例　今週の成果・課題・来週の予定の順にまとめてください。\n\n$ARGUMENTS",8);
    prompt.classList.add("pref-editor");
    const source = area("skillSource",doc?.source,"---\ndescription: 週報を作成\n---\n次のメモを週報にしてください。\n$ARGUMENTS",12);
    source.classList.add("pref-editor");
    const advanced = field("SKILL.md 全文",source,"name を指定する場合は、上のスキル名と同じ名前にします。");
    const simple = fields(field("説明",desc),field("指示文",prompt),
      check("skillAuto","モデルが必要に応じて呼び出せるようにする",updating && doc.automatic));
    const format = select("skillFormat",[["simple","フォーム"],["source","SKILL.md 全文"]],updating && !doc.simple ? "source" : "simple");
    format.disabled = updating && !doc.simple;
    const nameBox = fields(field("スキル名",id,"日本語・英数字・_・-・. が使えます。",false),field("編集方法",format,"",false));
    root.append(nameBox,simple,advanced);
    const update = () => {
      simple.hidden = format.value !== "simple";
      advanced.hidden = !simple.hidden;
    };
    update();
    function build() {
      const config = [];
      if (desc.value.trim()) config.push("description: "+JSON.stringify(desc.value.trim()));
      if (!$("skillAuto").checked) config.push("disable-model-invocation: true");
      return (config.length ? "---\n"+config.join("\n")+"\n---\n" : "")+prompt.value.trim()+"\n";
    }
    format.onchange = safe(async () => {
      if (format.value === "source") source.value = build();
      else if (!await ask("フォームに戻りますか？","全文エディターで追加した設定は引き継がれません。","戻る")) format.value = "source";
      update();
    });
    if (!updating) root.append(upload("Markdown を読み込む","SKILL.md または .md をドロップ（UTF-8、256 KB まで）",".md,text/markdown",async file=>{
      if (!/\.md$/i.test(file.name) || file.size>256000) throw Error("256 KB 以内の Markdown ファイルを選んでください。");
      const raw = new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
      const front = raw.match(/^---\s*\r?\n([\s\S]*?)\r?\n---(?:\s|$)/)?.[1];
      const specified = front?.match(/^name:\s*['"]?([\p{L}\p{N}_.-]+)['"]?\s*$/mu)?.[1];
      if (specified) id.value = specified;
      else if (!id.value && !/^SKILL\.md$/i.test(file.name)) id.value = file.name.slice(0,-3);
      format.value = "source"; source.value = raw; update(); dirty();
      source.focus();
    }));
    if (copy) root.append(tip("複製には説明と指示文を使います。フックや元のツール許可は引き継ぎません。"));
    footer(updating && button("削除",()=>remove(row,doc),"pref-danger"),spacer(),
      button("保存", async ()=>{
        const name = id.value.trim(), raw = format.value === "source" ? source.value : build();
        if (!name) { id.focus(); throw Error("スキル名を入力してください。"); }
        if (format.value==="simple" && !prompt.value.trim()) { prompt.focus(); throw Error("指示文を入力してください。"); }
        if (!await ask("「/"+name+"」を保存しますか？",
          "個人スキルはほかの作業フォルダーでも使えます。指示文やフックでコマンドを実行できるため、信頼できる内容だけ保存してください。","保存")) return;
        await save("save",{name,source:raw,version:doc?.version,create:!updating,confirmed:true},"「/"+name+"」を保存しました");
      },"primary","skillSave"));
  }

  register("skills",{
    title:"スキル",icon:"tiles",add:"作成",intro:"内容を確認して、使いたいスキルを選びます。組み込みスキルは複製して編集できます。",
    filters:[["","すべて"],["work","業務スキル"],["user","個人"],["bundled","組み込み"],["plugin","プラグイン"],
      ["project","プロジェクト"],["auto","自動呼び出し可"],["off","無効"]],
    key:r=>[r.name,r.title,r.description,r.group,origin[r.origin]].join(" "),
    matches:(r,f)=>!f || f===r.origin || (f==="work" && r.group) || (f==="off" && !r.enabled) || (f==="auto" && r.automatic),
    reload:()=>save("reload",{},r=>r.warnings ? "一部のファイルを読み込めませんでした。" : "スキルを再読み込みしました"),
    create:()=>form(),
    render:(root,rows,data)=>{
      if (data.toolDisabled) root.append(tip("Skill ツールの制限により、現在はスキルを呼び出せません。"));
      const ordered = [...rows].sort((a,b)=>rank(a)-rank(b));
      function rank(row) { return row.origin==="user" ? 0 : row.group ? 1 : row.origin!=="bundled" ? 2 : 3; }
      const list = wrap("pref-rows");
      for (const row of ordered) {
        const tags=[chip(row.group || origin[row.origin])];
        if (!row.enabled) tags.push(chip("無効"));
        else if (row.automatic) tags.push(chip("自動呼出可","good"));
        else if (!row.manual) tags.push(chip("利用制限"));
        const see = button("詳細",()=>detail(row,data),"pref-text");
        see.setAttribute("aria-label",row.title+" の詳細");
        const control = toggle(row.title,row.enabled,async enabled=>{
          const active = office.active()?.name === row.name;
          if (!enabled && active && !await ask("選択中のスキルを外しますか？","下書きと添付資料は残ります。","無効にする")) return;
          await save("toggle",{name:row.name,enabled},row.title+" を"+(enabled?"有効":"無効")+"にしました");
          if (!enabled && active) office.choose(null);
        });
        control.disabled = !data.writable;
        const item = wrap("pref-row",info(row.title,row.description,tags,row.group ? "/"+row.name : ""),
          group(see,control));
        item.dataset.key = row.name;
        list.append(item);
      }
      root.append(list);
    },
  });

  register("tools",{
    title:"ツール",icon:"prefTool",intro:"ツールごとに利用方法を設定します。既存の禁止ルールや実行モードによる制限は優先されます。",
    create:()=>{
      const root = edit("ツールを追加","連携したサービスのツールは、自動的にツール一覧に表示されます。");
      async function add(name) {
        await preferences.load(name);
        const add = $("prefAddButton");
        if (!add) throw Error("この起動設定では追加できません。");
        add.click();
      }
      root.append(
        box(heading("MCP サーバーを登録"),el("p","連携先の URL またはプログラムを指定して、ツールを追加します。"),
          group(button("MCP から追加",()=>add("mcp"),"primary"))),
        box(heading("プラグインを追加"),el("p","スキルやツールをまとめて登録します。追加前に内容を確認できます。"),
          group(button("プラグインから追加",()=>add("plugins")))));
    },
    filters:[["","すべて"],["available","現在利用可"],["builtin","組み込み"],["mcp","MCP"],["custom","追加ツール"],
      ["ask","毎回確認"],["deny","無効"],["limited","利用不可"]],
    key:r=>[r.name,r.description,r.server].join(" "),
    matches:(r,f)=>!f || f===r.origin || f===r.mode || (f==="available" && r.available) || (f==="limited" && !r.available && r.mode!=="deny"),
    render:(root,rows,data)=>{
      const modes = [["default","標準"],["ask","毎回確認"],["deny","無効"]];
      const list = wrap("pref-rows");
      if (data.writable && rows.length > 1) {
        const bulk = select("toolsBulk",[["","一括変更…"],...modes],"");
        bulk.setAttribute("aria-label","表示中のツールを一括変更");
        const apply = button("適用", async ()=>{
          if (!bulk.value) return;
          const mode = bulk.value, changed = rows.filter(r=>r.mode!==mode);
          if (!changed.length) return;
          if (!await ask(changed.length+" 件のツールを変更しますか？",
            "絞り込み中のツールを「"+bulk.selectedOptions[0].text+"」に変更します。\n"+changed.map(r=>r.name).join("、"),"適用")) return;
          await save("set",{changes:Object.fromEntries(changed.map(r=>[r.name,mode]))},"ツールの設定を変更しました");
        });
        apply.disabled = true;
        bulk.onchange = () => {apply.disabled = !bulk.value;};
        root.append(wrap("pref-line pref-bulk",el("small",rows.length+" 件を表示中"),spacer(),bulk,apply));
      }
      const sorted = [...rows].sort((a,b)=>Number(b.available)-Number(a.available));
      for (const row of sorted) {
        const mode = select("",modes,row.mode);
        mode.disabled = !data.writable;
        mode.setAttribute("aria-label",row.name+" の権限");
        mode.onchange = safe(async ()=>{
          const next = mode.value; mode.value = row.mode;
          await save("set",{changes:{[row.name]:next}},row.name+" の設定を変更しました");
        });
        const tags=[];
        if (row.server) tags.push(chip(row.server));
        if (row.rule==="deny") tags.push(chip("サーバーで禁止","bad"));
        else if (row.rule==="ask") tags.push(chip("確認必須"));
        else if (!row.registered) tags.push(chip("未接続"));
        else if (!row.available && row.mode!=="deny") tags.push(chip("現在利用不可"));
        if (row.mode==="deny") tags.push(chip("無効"));
        const item = wrap("pref-row",info(row.name,row.description,tags),mode);
        item.dataset.key = row.name;
        list.append(item);
      }
      root.append(list);
    },
  });
})();
