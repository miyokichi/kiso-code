"""Static project picker and in-page conversation search for the local panel."""

STYLE = r"""
#projectOpen{background:var(--soft);border-color:transparent;color:var(--green);font-size:13px;padding:7px 10px;flex:none}
#projectOpen:hover{background:var(--wash);border-color:var(--green)}
#projectDialog{width:min(740px,94vw);max-height:90dvh}
#projectDialog h2{font-size:18px}
#projectQuery{font-size:16px;margin:12px 0 8px}
#projectList{display:flex;flex-direction:column;gap:3px;margin:10px -4px 5px;padding:4px;max-height:46dvh;overflow:auto;overscroll-behavior:contain}
#projectList button{border-color:transparent;display:grid;grid-template-columns:64px minmax(0,1fr);gap:4px 12px;text-align:left;padding:9px 10px;align-items:center}
#projectList button.selected{background:var(--soft);border-color:var(--line)}
#projectList b,#projectList small,#sourceName{font-family:var(--mono);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#projectList small{grid-column:2;font-size:12px}
#projectList span{grid-row:1/3;display:block;text-align:center;font:12px/1.8 var(--mono);color:var(--green);background:var(--wash);border-radius:6px;overflow:hidden;text-overflow:ellipsis}
#projectList span.fileTag{background:var(--bg);border:1px solid var(--line);color:var(--muted)}
#projectList .selected b{color:var(--green)}
#projectInfo,#projectHelp,#sourceInfo{font-size:12px;display:block;color:var(--muted)}
#sourceInfo{overflow-wrap:anywhere}
#sourceName{display:block;min-width:0;flex:1;font-weight:600;direction:rtl;text-align:left;unicode-bidi:plaintext}
#projectBack{font-size:12px;padding:6px 9px}
#sourceSelect>.row{margin:10px 0}
.rangeFields{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.rangeFields label{font-size:12px;display:flex;align-items:center;gap:6px;white-space:nowrap}
#projectDialog .rangeFields input{font:15px/1.6 var(--mono);width:92px;padding:4px 7px}
.rangeFields .paging{display:flex;gap:6px;margin-left:auto}
.rangeFields button{font-size:12px;padding:7px 10px}
#sourceLines{background:var(--code);color:#e2eee9;overflow:auto;max-height:37dvh;min-height:78px;padding:9px 0;border-radius:10px;overscroll-behavior:contain;tab-size:4}
#sourceLines button{display:flex;align-items:baseline;justify-content:flex-start;width:max-content;min-width:100%;padding:2px 15px 2px 0;text-align:left;color:inherit;font:13px/1.6 var(--mono);white-space:pre;background:none;border:none;border-radius:0;gap:14px;unicode-bidi:plaintext}
#sourceLines button:hover,#sourceLines button:focus-visible{background:#a9f7df20}
#sourceLines span{display:inline-block;width:7ch;flex-shrink:0;color:#99beaf;text-align:right;user-select:none}
#sourceSelect .actions{margin-top:12px}
#sourceSelect .actions button{font-size:13px}
#sourceSelect .hint{font-size:12px;margin-top:5px}
#sourceError{color:var(--danger);font-size:13px;overflow-wrap:anywhere}
#projectInfo[data-error=true]{color:var(--danger)}
#chatFind{gap:7px;border-bottom:1px solid var(--line);padding:7px 18px;background:var(--paper)}
#chatFind input{font-size:14px;flex:1;width:auto;max-width:620px;padding:6px 10px}
#chatFind small{white-space:nowrap;font-variant-numeric:tabular-nums}
#chatFind .icon{width:32px;height:32px;font-size:18px}
#findOpen{min-width:27px;flex:none}
#messages .found{outline:2px solid var(--green);outline-offset:4px;border-radius:10px}
#messages .otherHit{box-shadow:0 0 0 2px var(--line);border-radius:10px}
::highlight(kiso-find){background-color:#f8d57a;color:#162d25}
.fileAction{display:flex;justify-content:flex-end;align-items:center;gap:8px;flex-wrap:wrap;border-top:1px solid var(--line);padding:9px 12px}
.fileAction button{font-size:12px;padding:7px 11px;color:var(--danger)}
@media(max-width:620px){
 #projectOpen{font-size:12px;padding:7px}
 #projectList button{grid-template-columns:49px minmax(0,1fr);column-gap:9px;padding:9px 7px}
 #projectList span{font-size:11px}
 #projectList b{font-size:13px}
 #projectList small{font-size:11px}
 #projectHelp,#sourceSelect .hint{display:none}
 #projectDialog .rangeFields input{width:64px;font-size:16px;padding-inline:4px}
 .rangeFields button{padding:7px 8px}
 .rangeFields{gap:7px}.rangeFields label{gap:3px}
 #sourceSelect .actions button{font-size:12px;padding:8px 9px}
 #sourceLines button{width:100%;gap:10px;padding:4px 10px 4px 0;font-size:12px}
 #sourceLines span{width:4.5ch;font-size:11px}
 #sourceLines bdi{min-width:0;white-space:pre-wrap;overflow-wrap:anywhere}
 #chatFind{padding:6px 10px;gap:4px}#chatFind input{font-size:16px}
 nav{gap:10px}#activeModel{min-width:0;max-width:22%}
}
@media(max-width:364px){
 #projectOpen span{display:none}#projectOpen{padding:8px}
 nav{gap:8px}nav button{gap:3px;font-size:12px}
 #findOpen{min-width:21px}
 #sourceSelect .actions{justify-content:space-between}
 #sourceSelect .spacer{display:none}
}
@media(max-height:520px){
 #projectDialog{padding:10px 14px;max-height:96dvh}
 #projectDialog h2{font-size:16px}
 #projectTitleRow .icon{height:28px}
 #sourceSelect>.row{margin:4px 0}
 #projectHelp,#sourceSelect .hint{display:none}
 #sourceLines{max-height:30dvh;min-height:40px}
 #sourceSelect .actions{margin-top:5px}
 #sourceSelect .actions button{font-size:12px;padding:7px}
}
"""

FIND = r"""
<div class="row" id="chatFind" role="search" hidden>
<input type="search" id="findText" aria-label="表示中の会話を検索" placeholder="表示中の会話を検索" autocomplete="off" maxlength="128">
<small id="findCount" role="status"></small>
<button class="icon" id="findPrev" aria-label="前の一致" title="前へ  Shift + Enter">↑</button>
<button class="icon" id="findNext" aria-label="次の一致" title="次へ  Enter">↓</button>
<button class="icon" id="findClose" aria-label="会話検索を閉じる" title="閉じる  Esc"><svg><use href="#close"/></svg></button>
</div>
"""

DIALOG = r"""
<dialog id="projectDialog" aria-labelledby="projectTitle">
<div id="projectTitleRow" class="row"><h2 id="projectTitle">ファイルと定義</h2>
<button id="projectClose" class="icon" aria-label="ファイル検索を閉じる"><svg><use href="#close"/></svg></button></div>
<section id="projectSelect">
<input type="search" id="projectQuery" aria-label="ファイル名や定義を検索" placeholder="ファイル名・関数名・クラス名で検索" autocomplete="off" spellcheck="false" maxlength="128">
<small id="projectInfo" role="status"></small>
<div id="projectList" aria-label="ファイルと定義の候補"></div>
<small id="projectHelp">↑ ↓ で選択　Enter で内容を確認　空白区切りで絞り込み</small>
</section>
<section id="sourceSelect" hidden>
<div class="row"><button id="projectBack">‹ 一覧へ</button><b id="sourceName"></b><button id="readSource" hidden>資料を開く</button></div>
<div class="rangeFields">
<label>開始行<input id="sourceFirst" type="number" min="1" inputmode="numeric"></label>
<label>終了行<input id="sourceLast" type="number" min="1" inputmode="numeric"></label>
<div class="paging">
<button id="sourcePrev" aria-label="前の20行">前へ</button>
<button id="sourceNext" aria-label="次の20行">次へ</button>
</div>
</div>
<div id="sourceError" role="alert"></div>
<div id="sourceLines" tabindex="0" aria-label="添付する行のプレビュー"></div>
<p class="hint">行をクリックして 1 行を選択できます。開始行と終了行は直接編集できます。</p>
<div class="row"><span id="sourceInfo" role="status"></span></div>
<div class="actions"><button id="insertFile">全体を参照</button><span class="spacer"></span>
<button id="insertRange" class="primary" disabled>選択行を挿入</button></div>
</section>
</dialog>
"""

SCRIPT = r"""
let project=null, selectedRow=null, preview=null, projectIndex=0, projectVersion=0, rangeTimer, draftPosition;
const norm=text=>text.normalize('NFKC').toLowerCase();
function showProjectRows(){
 const list=$('projectList'), info=$('projectInfo');
 list.replaceChildren();projectIndex=0;
 if(!project)return;
 const terms=norm($('projectQuery').value).split(/\s+/).filter(Boolean);
 const matches=[];
 for(const row of project.items){
  const name=norm(row.name), path=norm(row.path);
  if(!terms.every(t=>path.includes(t)||name.includes(t)))continue;
  const key=name.split('.').at(-1)||path.split('/').at(-1);
  const rank=terms.length?Math.min(...terms.map(t=>[key,path,name].includes(t)?0:key.startsWith(t)?1:name.includes(t)?2:key.includes(t)?3:4)):0;
  matches.push({row,rank})
 }
 if(terms.length)matches.sort((a,b)=>a.rank-b.rank||a.row.path.localeCompare(b.row.path)||a.row.first-b.row.first);
 info.textContent=project.files+' ファイル　'+project.symbols+' 定義　'+matches.length+' 件一致'+
  (matches.length>100?'（上位 100 件）':'')+(project.limited?'　一部を省略':'');
 for(const {row} of matches.slice(0,100)){
   const button=el('button',null);
   const tag=el('span',row.name?row.kind:'ファイル',row.name?'':'fileTag');
   const label=row.name||row.path.split('/').at(-1);
   button.append(tag,el('b',label),el('small',row.reference+(row.name&&!row.exact?'　宣言行':'')));
   button.title=row.reference;button.onclick=()=>openSource(row);
   list.append(button)
 }
 if(!matches.length)add('hint','一致するファイルや定義はありません。',list);
 list.scrollTop=0;list.querySelector('button')?.classList.add('selected');
}
async function openProject(){
 if(state.busy||sending||$('projectDialog').open)return;
 if(/^\s*[!/]/.test(input.value))return toast('通常のメッセージに挿入してください');
 const version=++projectVersion;
 draftPosition=[input.selectionStart,input.selectionEnd];
 sidebar(false);hideHints();project=null;
 $('projectTitle').textContent='ファイルと定義';
 $('projectSelect').hidden=false;$('sourceSelect').hidden=true;
 $('projectQuery').value='';$('projectList').replaceChildren();
 $('projectInfo').dataset.error='false';$('projectInfo').textContent='プロジェクトを検索中…';
 $('projectDialog').showModal();$('projectQuery').focus();
 try{
   const data=await api('project',{});
   if(version!==projectVersion)return;
   project=data;showProjectRows();
 }catch(e){
   if(version===projectVersion){$('projectInfo').textContent=e.message;$('projectInfo').dataset.error='true'}
 }
}
function openSource(row){
 if(/\.(docx|xlsx|pptx)$/i.test(row.path)){
   $('projectInfo').dataset.error='false';
   $('projectInfo').textContent='資料を読み込み中…';
   office.openProjectDoc(row,project).then(()=>showProjectRows()).catch(e=>{
     $('projectInfo').dataset.error='true';$('projectInfo').textContent=e.message
   });
   return;
 }
 selectedRow=row;
 $('projectTitle').textContent='参照する範囲を確認';
 $('projectSelect').hidden=true;$('sourceSelect').hidden=false;
 $('readSource').hidden=!/\.(md|markdown|txt|csv|tsv)$/i.test(row.path);
 $('readSource').textContent=/\.(md|markdown)$/i.test(row.path)?'Markdown 表示':'資料を開く';
 $('readSource').onclick=()=>office.openProjectDoc(row,project).catch(e=>{$('sourceError').textContent=e.message});
 $('sourceName').textContent=row.path;$('sourceName').title=row.path;
 $('projectBack').focus();
 $('sourceFirst').value=row.first||1;$('sourceLast').value=row.last||'';
 $('projectDialog').scrollTop=0;
 loadRange(true)
}
function loadRange(immediate=false){
 const version=++projectVersion, lines=$('sourceLines'), status=$('sourceInfo');
 clearTimeout(rangeTimer);preview=null;lines.replaceChildren();$('sourceError').textContent='';
 $('insertRange').disabled=$('sourcePrev').disabled=$('sourceNext').disabled=true;
 $('insertFile').disabled=true;
 const first=$('sourceFirst').valueAsNumber;
 const last=immediate&&!$('sourceLast').value?null:$('sourceLast').valueAsNumber;
 if(!Number.isSafeInteger(first)||first<1||last!==null&&(!Number.isSafeInteger(last)||last<first||last-first>=400)){
   status.textContent='開始行から終了行までを 1〜400 行で指定してください。';return
 }
 status.textContent='読み込み中…';
 rangeTimer=setTimeout(async()=>{
   if(version!==projectVersion)return;
   try{
    const data=await api('source',{catalog:project.catalog,path:selectedRow.path,first,last});
    if(version!==projectVersion)return;
    preview=data;$('sourceLast').value=data.last;
    for(const id of ['sourceFirst','sourceLast'])$(id).max=data.lines;
    for(const [i,row] of data.text.split('\n').entries()){
      const n=first+i, line=el('button',null);
      line.append(el('span',n),el('bdi',row.slice(row.indexOf('\t')+1)));
      line.tabIndex=-1;line.title=n+' 行目を選択';
      line.onclick=()=>{$('sourceFirst').value=$('sourceLast').value=n;loadRange(true)};
      lines.append(line)
    }
    lines.scrollTop=0;lines.scrollLeft=0;
    status.textContent='全 '+data.lines+' 行中 '+(data.last-first+1)+' 行　'+
      (state.file_mentions?'約 '+data.tokens+' tokens　送信時に再読込':'自動添付オフ　参照は文字列のみ');
    $('sourcePrev').disabled=first<=1;$('sourceNext').disabled=data.last>=data.lines;
    $('insertRange').disabled=false;$('insertFile').disabled=false;
   }catch(e){
    if(version!==projectVersion)return;
    status.textContent='';$('sourceError').textContent=e.message
   }
 },immediate?0:160)
}
function pageSource(next){
 if(!preview)return;
 const start=next?preview.last+1:Math.max(1,preview.first-20);
 $('sourceFirst').value=start;
 $('sourceLast').value=next?Math.min(preview.lines,start+19):preview.first-1;
 loadRange(true)
}
function insertReference(whole){
 if(!preview||state.busy||sending)return;
 const ref=whole?project.items.find(r=>!r.name&&r.path===selectedRow.path).reference:preview.reference;
 $('projectDialog').close();input.setSelectionRange(...draftPosition);insertText(ref+' ');hideHints()
}
function backToProject(){
 projectVersion++;clearTimeout(rangeTimer);preview=selectedRow=null;
 $('sourceLines').replaceChildren();$('projectTitle').textContent='ファイルと定義';
 $('projectSelect').hidden=false;$('sourceSelect').hidden=true;$('projectQuery').focus()
}
$('projectOpen').onclick=openProject;
$('projectClose').onclick=()=>$('projectDialog').close();
$('projectDialog').oncancel=e=>{if(selectedRow){e.preventDefault();backToProject()}};
$('projectDialog').onclose=()=>{
 projectVersion++;clearTimeout(rangeTimer);preview=selectedRow=project=null;
 $('sourceLines').replaceChildren();$('projectList').replaceChildren();
};
$('projectQuery').oninput=showProjectRows;
$('projectQuery').onkeydown=e=>{
 if(e.isComposing||e.keyCode===229)return;
 if(e.key==='Enter'){e.preventDefault();$('projectList').querySelectorAll('button')[projectIndex]?.click()}
 if(['ArrowDown','ArrowUp'].includes(e.key)){
  e.preventDefault();projectIndex=selectIndex($('projectList'),projectIndex+(e.key==='ArrowDown'?1:-1))
 }
};
$('projectBack').onclick=backToProject;
$('sourceFirst').oninput=$('sourceLast').oninput=()=>loadRange();
$('sourcePrev').onclick=()=>pageSource(false);$('sourceNext').onclick=()=>pageSource(true);
$('insertFile').onclick=()=>insertReference(true);$('insertRange').onclick=()=>insertReference(false);

let chatHits=[], chatIndex=-1;
function clearHits(){
 for(const item of chatHits)item.classList.remove('found','otherHit');
 CSS.highlights?.delete('kiso-find');
 chatHits=[];chatIndex=-1
}
function highlightText(item){
 // Use native highlights to preserve selections, code blocks and copy handlers.
 if(!CSS.highlights||!window.Highlight)return;
 const marks=new Highlight(), words=new Set(norm($('findText').value).split(/\s+/).filter(Boolean));
 const walker=document.createTreeWalker(item,NodeFilter.SHOW_TEXT);
 let node,first;
 while((node=walker.nextNode())&&marks.size<100){
   if(node.parentElement.closest('button'))continue;
   const text=norm(node.data);
   if(text.length!==node.length)continue;
   for(const word of words){
     for(let i=text.indexOf(word);i!==-1&&marks.size<100;i=text.indexOf(word,i+word.length)){
       const range=new Range();range.setStart(node,i);range.setEnd(node,i+word.length);
       marks.add(range);first??=range
     }
   }
 }
 CSS.highlights.set('kiso-find',marks);
 return first
}
function moveHit(step,scroll=true){
 const total=chatHits.length;
 if(total)chatIndex=(chatIndex+step+total)%total;
 chatHits.forEach((item,i)=>{
   item.classList.toggle('found',i===chatIndex);item.classList.toggle('otherHit',i!==chatIndex)
 });
 $('findCount').textContent=total?(chatIndex+1)+' / '+total:$('findText').value.trim()?'0 件':'';
 $('findPrev').disabled=$('findNext').disabled=!total;
 if(!total)return;
 const match=chatHits[chatIndex], first=highlightText(match);
 if(scroll){
   match.scrollIntoView({block:'center'});
   if(first){
     const bounds=first.getBoundingClientRect(), viewport=scrollArea.getBoundingClientRect();
     if(bounds.top<viewport.top||bounds.bottom>viewport.bottom)scrollArea.scrollTop+=bounds.top-viewport.top-viewport.height/2
   }
 }
}
function searchChat(scroll=true){
 const previous=chatHits[chatIndex];
 clearHits();
 if($('chatFind').hidden)return;
 const words=norm($('findText').value.trim()).split(/\s+/).filter(Boolean);
 if(words.length){
  for(const item of $('messages').querySelectorAll('.bubble')){
   const text=norm(item.classList.contains('user')?item.firstChild?.textContent||'':item.querySelector('.body')?.textContent||'');
   if(words.every(w=>text.includes(w)))chatHits.push(item)
  }
 }
 chatIndex=scroll||!chatHits.includes(previous)?0:chatHits.indexOf(previous);
 moveHit(0,scroll)
}
function openFind(){
 if(page!=='chat')navigate('chat');
 sidebar(false);hideHints();$('chatFind').hidden=false;$('findText').focus();$('findText').select();
 $('findOpen').setAttribute('aria-expanded','true');searchChat()
}
function closeFind(){
 clearHits();$('chatFind').hidden=true;$('findOpen').setAttribute('aria-expanded','false');
 if(page==='chat')input.focus({preventScroll:true})
}
$('findOpen').onclick=()=>$('chatFind').hidden?openFind():closeFind();
$('findClose').onclick=closeFind;
$('findText').oninput=()=>searchChat();
$('findPrev').onclick=()=>moveHit(-1);$('findNext').onclick=()=>moveHit(1);
$('findText').onkeydown=e=>{
 if(e.isComposing||e.keyCode===229)return;
 if(e.key==='Enter'){e.preventDefault();moveHit(e.shiftKey?-1:1)}
 if(e.key==='Escape'){e.preventDefault();closeFind()}
};
"""
