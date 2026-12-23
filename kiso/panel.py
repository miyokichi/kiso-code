"""Static, self-contained local control panel. All user data is inserted as text."""

HTML = r"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kiso · ローカルセッション</title>
<style nonce="__NONCE__">
:root{color-scheme:light;--black:#172726;--muted:#546763;--line:#d8e0dc;--green:#006957;--paper:#f9faf7;--soft:#e4efe8}
*{box-sizing:border-box}body{margin:0;font:14px/1.65 -apple-system,BlinkMacSystemFont,"Hiragino Kaku Gothic ProN","Noto Sans JP",sans-serif;color:var(--black);background:var(--paper)}
body{display:grid;grid-template-columns:264px minmax(0,1fr);height:100dvh}button,input,textarea,select{font:inherit;color:inherit}button,select{cursor:pointer}button{display:inline-flex;align-items:center;justify-content:center;gap:7px;padding:9px 15px;color:var(--black);background:#fff;border:1px solid var(--line);border-radius:10px;font-weight:550}button:hover{border-color:#65867d;background:#f1f7f2}button:disabled,select:disabled{cursor:default;opacity:.55}button:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid #8bd5ad}svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;flex-shrink:0}
aside{display:flex;flex-direction:column;padding:27px 23px 20px;border-right:1px solid var(--line);background:#eff2ec;min-height:0;overflow:auto}
.brand{display:flex;align-items:center;gap:11px;font-size:24px;line-height:1.1;font-weight:750;letter-spacing:-1px}
.logo{width:31px;height:31px;border-radius:9px;background:var(--black);padding:6px;color:#befcce;stroke-width:2.6}
.small{letter-spacing:.09em;font:600 11px/1.6 ui-monospace,monospace;color:var(--muted);text-transform:uppercase}
#project{font-size:16px;font-weight:650;overflow-wrap:anywhere}.block{margin-top:37px}.label{display:block;color:var(--muted);font-size:12px;margin:21px 0 6px}
select{width:100%;background:#fff;border:1px solid var(--line);height:41px;border-radius:9px;padding:5px 8px}
.spacer{flex-grow:1}.info{border-top:1px solid var(--line);margin-top:24px;padding-top:14px}.row{display:flex;align-items:center;gap:10px;justify-content:space-between;color:var(--muted);font-size:12px;padding:4px 0}
.mono,pre,code{font:13px/1.65 ui-monospace,"SFMono-Regular",Consolas,monospace}.mono{font-size:12px;overflow-wrap:anywhere}#tasks{padding:0;list-style:none}#tasks li{padding:6px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
main{min-width:0;min-height:0;display:flex;flex-direction:column}header{border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;padding:17px 32px;gap:16px}header b{font-size:14px}
#busy{display:flex;align-items:center;gap:7px;font-size:12px;color:var(--muted)}
#busy::before{content:"";width:8px;height:8px;border-radius:50%;background:var(--green)}#busy.wait::before{background:#d58735}
#scroll{flex:1;overflow:auto;display:flex;flex-direction:column;padding:18px 28px 12px}
.width{width:min(100%,790px);margin-inline:auto}#welcome{margin-block:auto;padding:40px 0}
h1{font-size:clamp(25px,3.1vw,38px);line-height:1.5;letter-spacing:-.04em;margin:12px 0 8px;font-weight:680}
.hint{color:var(--muted);margin:0}.starters{display:flex;flex-wrap:wrap;gap:10px;margin-top:27px}.starters button{font-size:13px}
#messages{display:flex;flex-direction:column;gap:13px}.bubble{line-height:1.8;font-size:15px;white-space:pre-wrap;overflow-wrap:anywhere;padding:12px 0;min-width:0}.bubble.user{background:var(--soft);padding:12px 17px;border-radius:16px 16px 3px 16px;max-width:90%;align-self:flex-end}
.event{color:var(--muted);background:#eff3f0;border-left:3px solid #81aa99;padding:9px 12px;font-family:monospace;line-height:1.6;overflow-wrap:anywhere}.error{color:#992c28;white-space:pre-wrap;overflow-wrap:anywhere}
footer{padding:10px 28px 21px}form{padding:12px;border-radius:18px;border:1px solid #cbd5ce;box-shadow:0 4px 14px #17272608;background:white}form:focus-within{border-color:#659688}
textarea{background:transparent;resize:vertical;border:none;outline:none;padding:5px;width:100%;min-height:58px;max-height:30vh;line-height:1.6;display:block;font-size:16px}
.actions{display:flex;align-items:center;gap:9px;margin-top:7px}button.primary{background:var(--green);border:1px solid var(--green);color:white}button.primary:hover{background:#095546}#stop{color:#972f21}.caption{font-size:12px;color:var(--muted);margin-left:6px}
#notice{font-size:13px;padding:4px 0}dialog{max-height:85dvh;width:min(620px,94vw);border-radius:16px;padding:24px;border:1px solid var(--line);color:inherit}dialog::backdrop{background:#0d201b66}pre{max-height:46vh;overflow:auto;background:#eef2ee;padding:12px;white-space:pre-wrap;overflow-wrap:anywhere}dialog h2{margin:0 0 10px}dialog input{width:100%;margin:9px 0 15px;padding:10px;border:1px solid var(--line);border-radius:8px}#toggle{display:none}
[hidden]{display:none!important}
@media(max-width:740px){body{display:block}main{height:100dvh}aside{position:fixed;z-index:3;inset:58px 0 auto;max-height:calc(100dvh - 58px);border-bottom:1px solid var(--line);display:none;padding:16px 20px}aside.show{display:flex}.brand{display:none}.block{margin-top:10px}header{height:58px;padding:10px 16px}#toggle{display:inline-flex;padding:8px}#scroll,footer{padding-inline:16px}#welcome{padding:15px 0}.caption{display:none}.starters{margin-top:15px;gap:7px}.starters button{padding:8px 10px}.hint{font-size:13px}}
.transcript{white-space:pre-wrap}details{min-width:0}summary{cursor:pointer;color:var(--green);font-size:13px}
fieldset{border:0;padding:0;margin:0;min-width:0}legend{font-weight:600;padding:0 0 8px;white-space:pre-wrap;overflow-wrap:anywhere}
.choice{display:flex;gap:12px;border:1px solid var(--line);border-radius:10px;margin:4px 0;padding:10px;cursor:pointer;overflow-wrap:anywhere}
.choice:has(:checked){border-color:var(--green);background:var(--soft)}
.choice input{width:16px;height:16px;flex:none;margin:4px 0;accent-color:var(--green)}
.choice small{display:block;color:var(--muted);white-space:pre-wrap}header b{overflow-wrap:anywhere;max-height:3em;overflow:auto}
#busy{flex-shrink:0}#question{overflow-wrap:anywhere}#question pre{unicode-bidi:plaintext}
#browse{margin-top:7px;padding:4px 0;font:inherit;font-size:13px;color:var(--green);border:0;background:none}
#browse:hover{text-decoration:underline}.profile-note{display:block;margin:7px 0 0;font-size:12px;color:var(--muted)}
#catalog .row{align-items:center;gap:12px}#catalog h2{margin:0;font-size:19px}#catalog .hint{margin:6px 0;overflow-wrap:anywhere}
#closeCatalog{padding:6px}#filterModels{margin:9px 0 0;font-size:16px}
#catalogList{display:grid;gap:6px;max-height:43dvh;overflow:auto;padding:4px;margin:0 -4px}
#catalogList button{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;text-align:left;line-height:1.5;overflow-wrap:anywhere}
#catalogList small{color:var(--muted);font-weight:400}#catalogList .selected{background:var(--soft);border-color:#9ebdb0;color:var(--green);opacity:1}
#attach{padding:8px 9px;flex-shrink:0;color:var(--green)}#compose.drag{outline:3px dashed var(--green);background:#f7fffa}
#images{display:flex;flex-wrap:wrap;gap:10px}#images button{position:relative;border-radius:8px;padding:0;overflow:hidden}
#images img{display:block;width:58px;height:54px;object-fit:cover}#images button::after{content:'×';position:absolute;right:2px;top:2px;width:20px;height:20px;color:#fff;background:#172726dd;border-radius:50%;line-height:18px}
#destination{font-size:12px;color:var(--muted);overflow-wrap:anywhere;margin:5px 0}
</style></head>
<body>
<aside id="sidebar"><div class="brand"><svg class="logo" viewBox="0 0 24 24"><path d="M5 4v16M18 4L8 13m4-3 7 10"/></svg>Kiso</div>
<div class="block"><div class="small">Workspace</div><div id="project"></div><div class="mono" id="sid"></div></div>
<div class="block"><div class="small">Session</div>
<label class="label" for="profile">モデル / プロファイル</label><select id="profile"></select>
<button id="browse" hidden><svg viewBox="0 0 24 24"><circle cx="10" cy="10" r="6.5"/><path d="m15 15 6 6"/></svg>接続先のモデルを探す</button>
<small id="profileNote" class="profile-note" hidden>切り替え後も次の依頼に会話履歴を含めます。</small>
<label class="label" for="mode">ツールの権限</label><select id="mode">
<option value="default">実行前に確認</option><option value="plan">計画のみ</option>
<option value="acceptEdits">編集を許可</option><option value="dontAsk">未許可の操作を拒否</option></select></div>
<div class="block"><div class="small">Tasks</div><ul id="tasks"></ul></div>
<div class="spacer"></div><div class="info"><div class="row"><span>直近の入力</span><span class="mono" id="tokens"></span></div>
<div class="row"><span>今回の費用</span><span class="mono" id="cost"></span></div></div>
</aside><main>
<header><button id="toggle" aria-label="セッション設定"><svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16"/></svg></button><b>ローカルセッション</b><span id="busy">接続中</span></header>
<div id="scroll">
<section id="welcome" class="width"><div class="small">Kiso / Local</div><h1>何から始めますか？</h1>
<p class="hint">プロジェクトの調査や修正を依頼できます。ファイルの指定には @ を使えます。</p>
<div class="starters">
<button data-prompt="このプロジェクトの構成と実行方法を、根拠となるファイルと一緒に説明してください。">構成を調べる</button>
<button data-prompt="現在の変更をレビューし、修正が必要な点を優先順に報告してください。ファイルは変更しないでください。">変更をレビュー</button>
<button data-prompt="既存のテストを調べて、不足しているテストケースを提案してください。">テストを検討</button>
</div></section><section class="width" id="messages" aria-live="polite"></section>
</div>
<footer><div class="width"><div id="notice" class="error" role="alert"></div>
<form id="compose"><div id="images" aria-label="送信予定の画像"></div><div id="destination" role="status" hidden></div>
<textarea rows="2" id="prompt" aria-label="メッセージ" placeholder="Kiso に作業を依頼…" required></textarea>
<div class="actions"><input type="file" id="imageFiles" multiple accept="image/png,image/jpeg,image/gif,image/webp" hidden>
<button type="button" id="attach" aria-label="画像を添付" title="画像を添付（貼り付け、ドロップにも対応）"><svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="9" cy="9" r="1.6"/><path d="m21 16-5-5-9 10"/></svg></button>
<span class="caption">Enter で送信　Shift + Enter で改行</span><div class="spacer"></div>
<button type="button" id="stop" hidden>停止</button>
<button type="submit" id="send" class="primary">送信<svg viewBox="0 0 24 24"><path d="M12 20V4m-7 7 7-7 7 7"/></svg></button></div>
</form></div></footer></main>
<dialog id="dialog" aria-labelledby="title"><h2 id="title"></h2><div id="question"></div><div id="answerError" class="error" role="alert"></div><div class="actions"><div class="spacer"></div>
<button id="deny">拒否</button><button id="allow" class="primary">今回だけ許可</button></div></dialog>
<dialog id="catalog" aria-labelledby="catalogTitle">
<div class="row"><h2 id="catalogTitle">モデルを選択</h2><button id="closeCatalog" aria-label="閉じる"><svg viewBox="0 0 24 24"><path d="m5 5 14 14M19 5 5 19"/></svg></button></div>
<div class="hint" id="catalogSource"></div>
<input type="search" id="filterModels" placeholder="モデル名や ID で絞り込む" aria-label="モデルを絞り込む" autocomplete="off">
<div id="catalogInfo" class="hint" role="status"></div><div id="catalogList"></div>
</dialog>
<script nonce="__NONCE__">
const $=s=>document.getElementById(s), key='kiso-local-'+location.port;
if(location.hash){sessionStorage.setItem(key,location.hash.slice(1));history.replaceState(null,'','/')}
const token=sessionStorage.getItem(key);
let seq=0, current=null, state={}, pending=null, fields=[], files=[], sending=false;
const say=e=>{$('notice').textContent=e.message||String(e)};
async function api(path,data){
 const headers={Authorization:'Bearer '+token}, opts={headers};
 if(data!==undefined){headers['Content-Type']='application/json';opts.method='POST';opts.body=JSON.stringify(data)}
 const r=await fetch('/api/'+path,opts);const json=await r.json();
 if(!r.ok)throw Error(json.error||r.status);return json;
}
function add(kind,text,parent=$('messages')){
 const p=document.createElement('div');p.className=kind;p.textContent=text;parent.append(p);
 if(parent===$('messages'))$('welcome').hidden=true;
 return p;
}
let catalog=null, listing=0;
function renderCatalog(){
 const search=$('filterModels').value.trim().toLowerCase(), list=$('catalogList');
 list.replaceChildren();
 if(!catalog)return;
 const rows=catalog.models.filter(m=>(m.id+' '+(m.display_name||'')).toLowerCase().includes(search));
 $('catalogInfo').textContent=(rows.length>100?'先頭 100 件を表示 / ':'')+rows.length+' 件'+(catalog.truncated?'（一覧は一部のみ）':'');
 for(const m of rows.slice(0,100)){
   const button=document.createElement('button'), text=document.createElement('span');
   button.append(text);text.append(m.display_name||m.id);
   if(m.display_name){const id=document.createElement('small');id.textContent=m.id;text.append(document.createElement('br'),id)}
   if(m.id===state.model_id){button.className='selected';button.disabled=true;button.append('使用中')}
   else{
     const size=document.createElement('small');
     size.textContent=m.input_tokens?m.input_tokens.toLocaleString()+' tokens':m.bytes?(m.bytes/1e9).toFixed(1)+' GB':'→';
     button.append(size);
     button.onclick=()=>{
       const payload={catalog:catalog.catalog,model_id:m.id};
       $('catalog').close();$('sidebar').classList.remove('show');
       act('select-model',payload);
     };
   }
   list.append(button);
 }
 list.scrollTop=0;
}
$('browse').onclick=async()=>{
 const n=++listing;
 catalog=null;$('filterModels').value='';$('catalogList').replaceChildren();
 $('catalogSource').textContent=state.server+' のモデルを選択します。次の依頼に会話履歴を含めます。';
 $('catalogInfo').textContent='モデルを取得しています…';$('catalog').showModal();$('filterModels').focus();
 try{
  const result=await api('models',{});
  if(n!==listing||!$('catalog').open)return;
  if(result.active!==state.model)throw Error('接続先が変わりました。一覧を開き直してください。');
  catalog=result;renderCatalog();
 }catch(e){if(n===listing)$('catalogInfo').textContent=e.message}
};
$('closeCatalog').onclick=()=>$('catalog').close();
$('filterModels').oninput=renderCatalog;
function showRequest(request){
 const dlg=$('dialog');
 if(!request){dlg.close();pending=null;return}
 if(request.id===pending?.id)return;
 pending=request;fields=[];$('question').replaceChildren();$('answerError').textContent='';
 $('deny').disabled=$('allow').disabled=false;
 if(request.kind==='permission'){
  $('title').textContent=request.name+' の承認';$('allow').textContent='今回だけ許可';
  add('hint',request.reason==='Approval required'?'実行する内容を確認してください。':request.reason,$('question'));const pre=document.createElement('pre');pre.textContent=request.content;$('question').append(pre);
 }else{
  $('title').textContent='質問';$('allow').textContent='回答を送る';
  request.questions.forEach((q,i)=>{
   const group=document.createElement('fieldset'), title=document.createElement('legend'), choice=[];
   title.textContent=q.question+(q.multiSelect?'（複数選択可）':'');group.append(title);
   const input=document.createElement('input');
   for(const o of q.options||[]){
    const label=document.createElement('label'), check=document.createElement('input'), desc=document.createElement('div');
    label.className='choice';check.type=q.multiSelect?'checkbox':'radio';check.name='choice'+i;
    check.value=o.label;desc.textContent=o.label;
    if(o.description||o.preview){const info=document.createElement('small');info.textContent=[o.description,o.preview].filter(Boolean).join('\n');desc.append(info)}
    label.append(check,desc);group.append(label);choice.push(check);
    if(!q.multiSelect)check.onchange=()=>{input.value=''};
   }
   if(!q.multiSelect)input.oninput=()=>{for(const c of choice)c.checked=false};
   input.placeholder=choice.length?'ほかの回答を入力':'回答を入力';input.setAttribute('aria-label',q.header||q.question);
   group.append(input);$('question').append(group);
   fields.push([q.header||q.question,()=>{
    const values=choice.filter(c=>c.checked).map(c=>c.value);
    if(input.value.trim())values.push(input.value.trim());
    return q.multiSelect?values:(values[0]||'');
   }]);
  });
 }
 if(!dlg.open)dlg.showModal();dlg.scrollTop=0;
 if(request.kind==='permission')$('deny').focus({preventScroll:true});
}
let revision=0;
async function refresh(){
 const turn=++revision, snapshot=await api('state');
 if(turn!==revision)return;state=snapshot;
 document.querySelector("header b").textContent=state.name||"ローカルセッション";
 $('project').textContent=state.project;$('sid').textContent=state.session_id.slice(0,12);
 $('tokens').textContent=state.tokens.toLocaleString()+' tokens';$('cost').textContent=state.cost===null?'未設定':'$'+state.cost.toFixed(5);
 $('busy').textContent=state.pending.length?'確認待ち':state.busy?'処理中':'待機中';
 $('busy').classList.toggle('wait',state.busy);
 $('stop').hidden=!state.busy;$('send').disabled=state.busy||sending;
 imageStatus();
 $('profile').replaceChildren(new Option(state.model,''));
 for(const name of state.profiles)$('profile').add(new Option(name,name));
 $('profile').disabled=state.busy||!state.profiles.length;
 $('profile').title=state.model+' · '+state.server;
 $('profileNote').hidden=!state.profiles.length;
 $('browse').hidden=!state.can_list_models;$('browse').disabled=state.busy;
 if($('catalog').open&&(state.busy||!state.can_list_models||catalog&&catalog.active!==state.model))$('catalog').close();
 if(![...$('mode').options].some(o=>o.value===state.mode))$('mode').add(new Option(state.mode,state.mode));
 $('mode').value=state.mode;$('mode').disabled=state.busy;
 $('tasks').replaceChildren();for(const t of state.tasks){const li=document.createElement('li');li.textContent=({pending:'○ ',in_progress:'◐ ',completed:'✓ '})[t.status]+t.subject;$('tasks').append(li)}
 if(!state.tasks.length)add('hint','タスクはありません',$('tasks'));
 showRequest(state.pending[0]);
}
function draw(e){
 if(e.parent_tool_use_id)return;
 if(e.type==='reset'){$('messages').replaceChildren();current=null;$('welcome').hidden=false}
 if(e.type==='system'&&e.subtype==='local_command_output')add('event transcript',e.content);
 if(e.type==='system'&&e.subtype==='warning')add('error',e.message);
 if(e.type==='tool_progress'&&e.details?.diff){
    const details=document.createElement('details'), summary=document.createElement('summary');
    summary.textContent='変更内容を確認';details.append(summary);add('event transcript',e.details.diff,details);
    $('messages').append(details)
 }
 if(e.type==='user')for(const b of e.message.content){if(b.type==='text')add('bubble user',b.text);
    if(b.type==='tool_result'&&b.is_error)add('error',typeof b.content==='string'?b.content:'Tool error')}
 if(e.type==='stream_event'&&e.event.delta?.text){current??=add('bubble','');current.textContent+=e.event.delta.text}
 if(e.type==='assistant'){for(const b of e.message.content){if(b.type==='text'){if(current)current.textContent=b.text;else add('bubble',b.text);current=null}
    if(b.type==='tool_use')add('event',b.name+'  '+(b.input.file_path||b.input.description||b.input.path||b.input.pattern||''))}
    current=null}
 if(e.type==='result'&&e.is_error){add('error',e.result);current=null}
 if(e.type==='notification')add('event',e.message);
 if(e.type==='artifact')add('event',e.path);
}
async function poll(){
 await refresh();
 for(;;){const {events}=await api('events?after='+seq);
  const stick=$('scroll').scrollHeight-$('scroll').scrollTop-$('scroll').clientHeight<140;
  for(const row of events){seq=row.seq;draw(row.event)}
  if(stick)$('scroll').scrollTop=$('scroll').scrollHeight;
  if(events.some(r=>r.event.type!=='stream_event'))await refresh();
 }
}
async function act(path,data){try{$('notice').textContent='';await api(path,data);await refresh();return true}catch(e){say(e);await refresh().catch(say);return false}}
function imageStatus(){
 $('prompt').required=!files.length;$('attach').disabled=sending||files.length>=4;
 $('destination').hidden=!files.length;
 $('destination').textContent=files.length+' 枚の画像を '+state.model+' に送信します。';
}
function previews(){
 $('images').replaceChildren();
 for(const item of files){
   const b=document.createElement('button'), img=document.createElement('img');
   img.src=item.url;img.alt=item.file.name;b.type='button';b.disabled=sending;
   b.title=item.file.name+' を削除';b.setAttribute('aria-label',b.title);
   b.onclick=()=>{URL.revokeObjectURL(item.url);files=files.filter(f=>f!==item);previews()};
   b.append(img);$('images').append(b);
 }
 imageStatus();
}
function addFiles(list){
 if(sending)return;
 const items=Array.from(list);
 if(items.some(f=>!['image/png','image/jpeg','image/gif','image/webp'].includes(f.type)||!f.size)){
   say('PNG、JPEG、GIF、WebP の画像を選択してください。');return;
 }
 if(files.length+items.length>4||[...files.map(i=>i.file),...items].reduce((n,f)=>n+f.size,0)>5*1024*1024){
   say('画像は最大 4 枚、合計 5 MiB までです。');return;
 }
 $('notice').textContent='';
 for(const file of items)files.push({file,url:URL.createObjectURL(file)});
 previews();$('prompt').focus();
}
$('attach').onclick=()=>$('imageFiles').click();
$('imageFiles').onchange=e=>{addFiles(e.target.files);e.target.value=''};
$('prompt').onpaste=e=>{if(e.clipboardData?.files.length){e.preventDefault();addFiles(e.clipboardData.files)}};
document.addEventListener('dragover',e=>{if(e.dataTransfer?.types.includes('Files')){e.preventDefault();$('compose').classList.add('drag')}});
document.addEventListener('dragleave',e=>{if(!e.relatedTarget)$('compose').classList.remove('drag')});
document.addEventListener('drop',e=>{
 $('compose').classList.remove('drag');
 if(e.dataTransfer?.files.length){e.preventDefault();if(!$('dialog').open&&!$('catalog').open)addFiles(e.dataTransfer.files)}
});
function encodedImage(item){
 return new Promise((resolve,reject)=>{
   const reader=new FileReader();
   reader.onload=()=>resolve({mime:item.file.type,data:reader.result.split(',')[1]});
   reader.onerror=()=>reject(Error('画像を読み込めませんでした。'));reader.readAsDataURL(item.file);
 });
}
$('compose').onsubmit=async e=>{
 e.preventDefault();const draft=$('prompt').value, prompt=draft.trim(), model=state.model;
 if((!prompt&&!files.length)||state.busy||sending)return;
 sending=true;$('send').disabled=true;previews();
 try{
   const media=await Promise.all(files.map(encodedImage));
   if(await act('query',{prompt,media,model})){
     if($('prompt').value===draft)$('prompt').value='';
     for(const f of files)URL.revokeObjectURL(f.url);
     files=[];
   }
 }catch(err){say(err)}
 finally{sending=false;$('send').disabled=state.busy;previews()}
};
$('prompt').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();$('compose').requestSubmit()}};
$('stop').onclick=()=>act('interrupt',{});
$('toggle').onclick=()=>$('sidebar').classList.toggle('show');
$('profile').onchange=e=>{if(e.target.value)act('model',{profile:e.target.value})};
$('mode').onchange=e=>act('mode',{mode:e.target.value});
async function answer(value){
 if(!pending||$('deny').disabled)return;
 const id=pending.id;
 $('deny').disabled=$('allow').disabled=true;
 if(!await act('answer',{id,answer:value})&&pending?.id===id){
  $('answerError').textContent=$('notice').textContent;
  $('deny').disabled=$('allow').disabled=false;
 }
}
$('deny').onclick=()=>answer(false);
$('allow').onclick=()=>answer(pending?.kind==='question'?Object.fromEntries(fields.map(([k,read])=>[k,read()])):true);
$('dialog').oncancel=e=>{e.preventDefault();$('deny').click()};
document.querySelectorAll('[data-prompt]').forEach(b=>b.onclick=()=>{$('prompt').value=b.dataset.prompt;$('prompt').focus()});
poll().catch(e=>{$('busy').textContent='未接続';say(e)});
</script></body></html>"""
