let importing = false;
function imageStatus(){
  input.required = !files.length;
  $("attach").disabled = sending || importing || files.length>=4;
  $("send").disabled = !!state.busy || sending || importing;
  $("exitApp").disabled = !!state.busy || sending || importing || exiting;
  const message = $("destination");
  message.hidden = !files.length && !importing;
  const to = state.routing && !office.active() ? "自動選択された接続先" : state.model;
  const pdf = files.some(f=>f.mime==="application/pdf");
  message.textContent = importing ? "資料を読み込み中…" : files.length+" 件を "+to+" に送信します。"+
    (pdf ? "PDFはファイル全体を送ります。対応モデルが必要です。" : "");
  office.update();
}
function previews(){
  $("images").replaceChildren();
  for (const entry of files) {
    const title = entry.doc?.name || entry.file.name;
    const remove = () => {
      if (entry.url) URL.revokeObjectURL(entry.url);
      files = files.filter(f=>f!==entry);
      previews();
    };
    const b = markdown.button("",remove);
    b.disabled = sending || importing;
    b.title = title+" を外す";
    b.setAttribute("aria-label",b.title);
    if (entry.url) {
      const img = document.createElement("img");
      img.src = entry.url; img.alt = title;
      b.className = "img-chip";
      b.append(img);
      $("images").append(b);
    } else {
      const chip = el("span",null,"file-chip");
      const label = entry.doc ? markdown.button(title,()=>office.openDoc(entry.doc)) : el("span",title);
      label.title = entry.doc ? title+" を確認" : title;
      b.textContent = "×";
      chip.append(el("b",title.split(".").at(-1).toUpperCase().slice(0,4)),label,b);
      $("images").append(chip);
    }
  }
  imageStatus();
}
function sizeOf(entry) {
  return entry.doc ? new TextEncoder().encode(entry.doc.text).length : entry.file.size;
}
function addPending(entries){
  if(entries.length>4 || entries.reduce((size,x)=>size+sizeOf(x),0)>5*1024*1024)
    throw Error("添付は最大4件、合計 5 MiB までです。");
  if(entries.reduce((n,x)=>n+(x.doc?[...x.doc.text].length:0),0)>100000)
    throw Error("資料の本文は合計10万文字までです。");
  files = entries;
  $("notice").textContent = "";
  previews();
}
async function importFile(file) {
  if(!file.size || file.size>5*1024*1024) throw Error("空でない 5 MiB 以内の資料を選択してください。");
  const {data} = await encodedImage({file});
  return api("import",{name:file.name,data});
}
async function addFiles(list){
  if(sending || importing) return;
  const items = Array.from(list), pendingFiles = [];
  if(!items.length)return;
  if(files.length+items.length>4 || items.some(f=>!f.size) ||
     files.reduce((n,f)=>n+sizeOf(f),0)+items.reduce((n,f)=>n+f.size,0)>5*1024*1024){
    say("空でないファイルを最大4件、合計 5 MiB 以内で選んでください。");return;
  }
  importing = true;
  previews();
  try {
    for (const file of items) {
      if(["image/png","image/jpeg","image/gif","image/webp"].includes(file.type))
        pendingFiles.push({file,mime:file.type,url:URL.createObjectURL(file)});
      else if (file.type==="application/pdf" || /\.pdf$/i.test(file.name))
        pendingFiles.push({file,mime:"application/pdf"});
      else pendingFiles.push({doc:await importFile(file)});
    }
    addPending([...files,...pendingFiles]);
    input.focus();
  } catch (e) {
    for (const f of pendingFiles) if (f.url) URL.revokeObjectURL(f.url);
    say(e);
  } finally { importing=false; previews(); }
}
$("attach").onclick = ()=>$("imageFiles").click();
$("imageFiles").onchange = e=>{addFiles(e.target.files);e.target.value=""};
input.onpaste = e=>{if(e.clipboardData?.files.length){e.preventDefault();addFiles(e.clipboardData.files)}};
document.addEventListener("dragover",e=>{
  if(e.dataTransfer?.types.includes("Files")){
    e.preventDefault();
    if($("documentDialog").open && !$("docStart").hidden) $("chooseDocument").classList.add("drag");
    else if(!document.querySelector("dialog[open]")) $("compose").classList.add("drag");
  }
});
document.addEventListener("dragleave",e=>{
  if(!e.relatedTarget) for(const id of ["compose","chooseDocument"]) $(id).classList.remove("drag");
});
document.addEventListener("drop",e=>{
  $("chooseDocument").classList.remove("drag");
  $("compose").classList.remove("drag");
  if(e.dataTransfer?.files.length){
    e.preventDefault();
    if($("documentDialog").open && !$("docStart").hidden) office.openFiles(e.dataTransfer.files);
    else if(!document.querySelector("dialog[open]") && page==="chat") addFiles(e.dataTransfer.files);
  }
});
function encodedImage(item){
  return new Promise((resolve,reject)=>{
    const reader = new FileReader();
    reader.onload=()=>resolve({mime:item.mime || item.file.type,data:reader.result.split(",")[1]});
    reader.onerror=()=>reject(Error("ファイルを読み込めませんでした。"));
    reader.readAsDataURL(item.file);
  });
}
$("compose").onsubmit = async e=>{
  e.preventDefault();
  const draft=input.value, prompt=draft.trim(), model=state.model, destination=state.destination;
  if((!prompt && !files.length) || state.busy || sending || importing) return;
  hideHints();
  sending=true;
  previews();
  try {
    const documents=files.filter(f=>f.doc).map(({doc})=>({name:doc.name,text:doc.text}));
    const payload=office.query(prompt,documents);
    const media=await Promise.all(files.filter(f=>!f.doc).map(encodedImage));
    if(await act("query",{...payload,media,model,destination})){
      lastDraft=payload.prompt;
      if(input.value===draft) input.value="";
      for(const f of files) if (f.url) URL.revokeObjectURL(f.url);
      files=[];
      office.afterSend();
    }
  } catch(err){say(err)}
  finally{sending=false;previews()}
};
