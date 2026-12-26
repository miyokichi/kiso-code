"""Static, self-contained local control panel. All user data is inserted as text."""

from importlib.resources import files

from . import panel_navigation


def _asset(name):
    return files("kiso").joinpath("ui", name).read_text(encoding="utf-8")


HTML = r"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Kiso Code</title>
<style nonce="__NONCE__">

:root{color-scheme:light;--bg:#fafbf9;--paper:#fff;--ink:#182925;--muted:#5a6b65;--line:#dce3de;--soft:#edf3ee;--green:#087052;--brand:#09664d;--wash:#e0f3eb;--danger:#af3047;--bad:#fff0f0;--code:#182622;--elev:0 5px 18px #203b3010,0 1px 3px #122a2010;--mono:"SFMono-Regular",Consolas,"Liberation Mono",monospace}
:root[data-theme=dark]{color-scheme:dark;--bg:#111a18;--paper:#192522;--ink:#e8f2ee;--muted:#a4b9b1;--line:#33433e;--soft:#22342e;--green:#7fe0bb;--brand:#0d7958;--wash:#193e31;--danger:#ff9aa9;--bad:#442c34;--code:#0e1715;--elev:0 5px 20px #0002}
*{box-sizing:border-box}
body{margin:0;height:100dvh;display:grid;grid-template-columns:270px minmax(0,1fr);font:14px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","Hiragino Kaku Gothic ProN","Noto Sans JP","Yu Gothic UI",sans-serif;background:var(--bg);color:var(--ink);overflow:hidden}
button,input,textarea,select{font:inherit;color:inherit}button,select,summary{cursor:pointer}
button{display:inline-flex;align-items:center;justify-content:center;gap:7px;line-height:1.45;padding:9px 14px;background:var(--paper);border:1px solid var(--line);border-radius:10px;font-weight:550;transition:background .13s,border-color .13s}
button:hover{border-color:var(--green);background:var(--soft)}button:disabled,select:disabled{cursor:default;opacity:.58}
input:not([type=radio],[type=checkbox],[type=file]),select{width:100%;min-width:0;border:1px solid var(--line);border-radius:9px;padding:9px 10px;background:var(--paper)}
:focus-visible{outline:3px solid #42cfa9;outline-offset:2px}::selection{background:#62d9ac59}
svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round;flex:none}
.sprite{width:0;height:0;position:absolute}.icon{width:36px;height:36px;background:none;border-color:transparent;color:var(--muted);padding:0;flex-shrink:0}
.row,.actions,header,nav{display:flex;align-items:center;gap:10px}.row{justify-content:space-between}
.spacer{flex:1}.mono,kbd,pre,code,.scope+small{font-family:var(--mono)}.mono{font-variant-numeric:tabular-nums}
h1,h2,h3,p,ul,ol{margin:0}h1{font-size:clamp(26px,3vw,35px);line-height:1.45;letter-spacing:-.04em;font-weight:700}
h2{font-size:19px;line-height:1.55}small,.caption{font-size:12px;font-weight:400;color:var(--muted)}.hint{color:var(--muted)}
aside{display:flex;flex-direction:column;gap:22px;min-height:0;overflow:auto;padding:24px 20px 19px;background:#132924;color:#f1fbf6;color-scheme:dark;--paper:#223b34;--line:#355149;--muted:#acc6ba;--soft:#29473e;--green:#9aedc7}
.brand{display:flex;align-items:center;gap:5px;font-size:22px;font-weight:700;letter-spacing:-.7px;line-height:1}
.brand svg:first-child{color:#8de2bc;width:27px;height:27px;margin-right:6px}.brand span{color:#acc8bb;font-weight:450}
#closeSide,#toggle{display:none}#closeSide{margin-left:auto}
#workspace{display:flex;text-align:left;justify-content:flex-start;gap:12px;padding:12px;width:100%}
#workspace span{flex:1;min-width:0}#project,#sid{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#workspace svg{color:var(--green)}#workspace svg:last-child{color:var(--muted);width:14px}#sid{font:11px/1.7 var(--mono);color:var(--muted)}
.block{min-width:0;border-top:1px solid var(--line)}
.block label{display:flex;align-items:center;justify-content:space-between;margin:16px 0 6px;color:#cbdfd6;font-size:12px}
#keySource{color:var(--green);font:11px var(--mono)}
#profileNote{display:block;font-size:11px;margin:5px 0 0}
#browse,#pinButton{padding:5px 0;margin:4px 0 0;color:var(--green);font-size:12px;border:0;background:none}
#browse:hover,#pinButton:hover{text-decoration:underline}#browse svg{width:14px}
.stack details{padding:12px 0;border-bottom:1px solid var(--line)}
.stack summary{font-size:13px;font-weight:550}.stack summary span{float:right;color:var(--muted);font:12px/1.75 var(--mono)}
.stack li,.stack .hint{overflow-wrap:anywhere;font-size:12px;margin:7px 0 2px;color:var(--muted)}
.stack ul{list-style:none;padding:0}.stack ol{padding-left:22px}
.stack ol button{margin-left:5px;border:0;background:none;padding:1px 5px}
.info{margin-top:auto;border-top:1px solid var(--line);padding-top:16px;font-size:12px;color:#d2e4db}
#tokens{font-size:11px;color:var(--muted);margin-bottom:11px}
progress{display:block;width:100%;height:5px;border:0;background:#39554b;border-radius:9px;overflow:hidden;margin:9px 0 8px;accent-color:var(--green)}
progress::-webkit-progress-bar{background:#39554b}progress::-webkit-progress-value{background:var(--green);border-radius:8px}
main{height:100dvh;min-width:0;display:flex;flex-direction:column;position:relative}
header,nav{padding:0 28px;flex-shrink:0;background:var(--paper)}
header{min-height:61px}header b{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:15px}
#elapsed{font:12px var(--mono);color:var(--muted)}
#stopWork{flex-shrink:0;background:var(--bad);color:var(--danger);border:0;padding:8px 12px}
#busy{display:inline-flex;align-items:center;gap:7px;font-size:12px;color:var(--muted);flex-shrink:0}#busy::before{content:"";width:7px;height:7px;background:#21aa75;border-radius:50%}#busy.wait::before{background:#d98b2b}#busy.offline::before{background:#d35269}
#paletteOpen{font-size:12px;padding:6px 9px;color:var(--muted)}kbd{font-size:11px;background:var(--soft);padding:2px 4px;border-radius:4px}
nav{border-bottom:1px solid var(--line);gap:22px}
nav button{border:0;border-radius:0;border-bottom:2px solid transparent;background:none;font-size:13px;color:var(--muted);padding:11px 2px}
nav button:hover{background:none;color:var(--green);border-color:transparent}nav button[aria-pressed=true]{color:var(--green);border-color:var(--green)}
nav button span{font:11px/1.65 var(--mono);background:var(--soft);padding:0 5px;border-radius:5px}
#activeModel{font:12px/1.5 var(--mono);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:block;max-width:45%}
#scroll,.reader{flex:1 1 auto;overflow:auto;padding:26px 28px 10px;min-height:0;overscroll-behavior:contain;scroll-padding-bottom:20px}
.width{width:min(100%,790px);margin-inline:auto}
#welcome{text-align:center;padding:6px 0 21px}#welcome p{margin-top:7px;font-size:14px}
.heroLogo{display:grid;place-items:center;background:var(--brand);width:52px;height:52px;border-radius:16px;margin:0 auto 16px;color:#a7ffd4;box-shadow:0 5px 10px #0a453111}
.heroLogo svg{width:31px;height:31px}
.fresh #scroll{flex:0 0 auto;padding-top:15px;margin-top:auto}
.fresh footer{margin-bottom:auto;padding-top:0;padding-bottom:7vh}
footer{flex:0 0 auto;padding:14px 28px max(20px,env(safe-area-inset-bottom));position:relative}
#compose{padding:14px 15px 12px;border-radius:19px;background:var(--paper);border:1px solid var(--line);box-shadow:var(--elev);position:relative}
#compose:focus-within,#compose.drag{border-color:var(--green);box-shadow:0 0 0 3px #1a96551a,var(--elev)}
textarea{display:block;min-height:54px;width:100%;resize:none;field-sizing:content;max-height:26dvh;background:transparent;border:0;padding:3px;outline:none!important;line-height:1.65;font-size:16px}
textarea::placeholder{color:var(--muted)}.fresh textarea{min-height:88px}
.actions{margin-top:9px;gap:5px;flex-wrap:wrap}#compose .actions{flex-wrap:nowrap}
.actions .icon{font:600 18px/1 var(--mono)}.caption{margin-right:10px;font-size:11px}
button.primary{background:var(--brand);border:1px solid var(--brand);color:#fff}button.primary:hover{background:#07523e}
#send,#stop{min-height:39px;padding:8px 15px}#stop,#undoButton{color:var(--danger);background:var(--bad);border-color:transparent}
.starters{display:none}.fresh .starters{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:18px}
.starters button{gap:11px;justify-content:flex-start;padding:14px;text-align:left;border-radius:14px}
.starters small{display:block;margin-top:5px;font-size:11px}
.starters svg:first-child{color:var(--green);background:var(--wash);padding:7px;width:32px;height:32px;border-radius:10px}
.starters svg:last-child{color:var(--muted);margin-left:auto;width:15px}

#messages{display:flex;flex-direction:column;gap:15px;padding-bottom:8px;overflow-wrap:anywhere}
.bubble{font-size:15px;line-height:1.85;min-width:0;white-space:pre-wrap}
.bubble .reuse{display:flex;margin:5px 0 -4px auto;background:none;border:0;color:var(--green);font-size:11px;padding:2px 0 2px 8px}
.reuse:hover{text-decoration:underline}
.bubble.user{align-self:flex-end;max-width:88%;border-radius:17px 17px 4px 17px;background:var(--wash);padding:12px 18px}
.assistant{position:relative;padding:7px 0 4px 42px;max-width:100%}
.assistant .stamp{display:grid;place-items:center;position:absolute;top:9px;left:0;color:#acffdb;background:var(--brand);border-radius:9px;width:29px;height:29px}
.stamp svg{width:18px}
.snippet{border-radius:11px;overflow:hidden;margin:12px 0;background:var(--code);color:#edf9f2;white-space:normal}
.snippet .row{background:#ffffff0d;padding:5px 12px;font:12px var(--mono);color:#c2dad0}
.snippet button,.copyText{font-size:11px;padding:4px 8px;border:0;background:none;color:inherit}
.snippet button:hover{background:#ffffff18}.snippet pre{padding:13px 16px;white-space:pre}
.copyText{color:var(--muted);padding-left:0}
pre,.event{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.7 var(--mono);tab-size:4;overflow:auto}
.event{border-radius:9px;padding:10px 14px;color:var(--muted);background:var(--soft);font-size:12px}
.event.ok,#checkStatus.ok{color:var(--green);background:var(--wash)}
#messages summary{font-size:13px;color:var(--green);margin-bottom:5px}
#notice:not(:empty){margin-bottom:8px}
.error,#checkStatus.failed{color:var(--danger);background:var(--bad);border-radius:9px;padding:9px 12px;font-size:13px;overflow-wrap:anywhere;white-space:pre-wrap}
.error:empty{display:none}
#activity{align-self:center;font-size:12px;color:var(--muted);padding:3px 11px;border-radius:9px;background:var(--soft)}
#jump,#toast{position:absolute;left:50%;transform:translateX(-50%);font-size:12px;box-shadow:var(--elev);z-index:2}
#jump{bottom:100%;border-radius:20px}#toast{position:fixed;bottom:20px;background:#14332a;color:#fff;padding:10px 17px;border-radius:20px}
.reader{padding-block:32px}.reader h2{font-size:23px}.reader .hint{font-size:13px;margin:8px 0 15px}
.scope{display:flex;gap:4px;margin:18px 0}
.scope button{background:transparent;color:var(--muted);font-size:13px;border-color:transparent}
.scope button[aria-pressed=true]{background:var(--wash);color:var(--green)}
#patches details,#checkCard{border:1px solid var(--line);background:var(--paper);border-radius:12px;overflow:hidden;margin-bottom:12px;overflow-wrap:anywhere}
#patches summary{padding:13px;font:13px/1.7 var(--mono)}
#patches summary span{display:inline-block;margin-left:8px;padding:0 5px;border-radius:4px}
.patch{border-top:1px solid var(--line);padding-block:6px;max-height:51vh}
.patch span{display:block;min-height:1em;padding:1px 12px}.plus{background:var(--wash);color:var(--green)}.minus{background:var(--bad);color:var(--danger)}.hunk{background:var(--soft);color:var(--muted)}
#checkCard{padding:19px}#checkCard h3{color:var(--green);margin-bottom:10px}#checkCard h3.failed{color:var(--danger)}
#checkCard .row{padding:8px 0;border-top:1px solid var(--line);font-size:13px}#checkCard pre{margin-bottom:12px}
#checkHint{color:var(--muted);font-size:13px;margin-block:12px}
dialog{border:1px solid var(--line);padding:23px;border-radius:17px;box-shadow:0 24px 90px #07181135;width:min(600px,94vw);max-height:88dvh;background:var(--paper);color:var(--ink)}
dialog::backdrop{background:#091e1a66;backdrop-filter:blur(4px)}
#question{overflow-wrap:anywhere;margin:14px 0 17px}#question pre{unicode-bidi:plaintext;max-height:43dvh;background:var(--soft);border-radius:9px;padding:10px;margin-top:10px}
fieldset{border:0;margin:0 0 15px;min-width:0;padding:0}legend{font-weight:600;margin-bottom:7px;padding:0;white-space:pre-wrap}
.choice{display:flex;gap:12px;border:1px solid var(--line);border-radius:10px;padding:11px;margin:5px 0;cursor:pointer}
.choice:has(:checked){background:var(--wash);border-color:var(--green)}
.choice input{accent-color:var(--green);flex:none;width:16px;height:16px;margin:3px 0}.choice small{display:block;white-space:pre-wrap}
#catalog .hint,#palette small{font-size:13px;overflow-wrap:anywhere;margin-top:4px}
#catalog input,#palette input{font-size:16px;margin:12px 0}
#closeCatalog{padding:6px}
#catalogList,#menuList,#completions{display:grid;gap:4px;overflow:auto;overscroll-behavior:contain;max-height:44dvh;padding:4px}
#menuList{margin-bottom:10px}
#catalogList button,#menuList button,#completions button{background:none;display:grid;grid-template-columns:minmax(100px,.9fr) minmax(0,1.7fr);align-items:center;text-align:left;border-color:transparent;padding:9px 10px;overflow-wrap:anywhere;font:13px/1.55 var(--mono)}
#catalogList button{grid-template-columns:minmax(0,1fr) auto}
#catalogList small,#menuList small,#completions small{font:12px/1.6 sans-serif}
#catalogList .selected,#catalogList button:hover,#menuList .selected,#menuList button:hover,#completions .selected,#completions button:hover{background:var(--wash);color:var(--green);opacity:1}
#completions{position:absolute;left:0;width:100%;background:var(--paper);border:1px solid var(--line);border-radius:12px;bottom:calc(100% + 7px);box-shadow:var(--elev);max-height:min(250px,31dvh);z-index:3}
.fresh #completions{top:calc(100% + 5px);bottom:auto;max-height:min(220px,23dvh)}
#completions .path{display:flex;justify-content:flex-start}
#images{display:flex;flex-wrap:wrap;gap:10px}#images .img-chip{position:relative;border-radius:8px;padding:0;overflow:hidden}
#images img{width:56px;height:56px;object-fit:cover}#images .img-chip::after{content:'×';position:absolute;right:2px;top:2px;color:white;background:#1f2827bb;border-radius:20px;width:20px;height:20px}
#destination{color:var(--muted);font-size:12px;margin:6px 0;overflow-wrap:anywhere}
[hidden]{display:none!important}

@media (max-width:1090px){
 body{grid-template-columns:244px minmax(0,1fr)}
 header,nav{padding-inline:22px}#scroll,.reader,footer{padding-inline:22px}
 .starters button{font-size:13px;gap:8px;padding:11px}.starters svg:last-child{display:none}.starters small{font-size:10px}
}
@media (max-width:920px){
 body{display:block}
 aside{position:fixed;inset:0 auto 0 0;z-index:7;width:min(88vw,315px);display:none;padding-top:max(18px,env(safe-area-inset-top))}
 aside.show{display:flex}#shade{position:fixed;inset:0;background:#05171070;z-index:6;backdrop-filter:blur(2px)}
 #closeSide,#toggle{display:inline-flex}
 header{gap:6px;padding:0 14px 0 9px;min-height:55px}
 #workspace{padding:12px}select{font-size:16px}
 #activeModel{max-width:35%}
}
@media(max-width:620px){
 header b{font-size:13px;max-width:43%}#busy{font-size:11px;gap:5px}
 #elapsed{font-size:11px}#stopWork{padding:7px 9px;font-size:12px}
 #paletteOpen{padding:7px;background:none;border-color:transparent}#paletteOpen span,#paletteOpen kbd,.caption{display:none}
 nav{padding:0 14px;gap:14px}nav button{font-size:13px;gap:5px;padding:10px 0}nav svg{width:15px}
 nav button span,#activeModel{font-size:10px}#activeModel{max-width:26%}
 #scroll,.reader,footer{padding-inline:15px}
 .fresh footer{padding-bottom:max(20px,env(safe-area-inset-bottom))}.fresh #scroll{padding-top:18px}
 #welcome{padding:0 0 12px}.heroLogo{width:40px;height:40px;border-radius:12px;margin-bottom:9px}
 .heroLogo svg{width:24px;height:24px}
 #welcome h1{font-size:24px}#welcome p{font-size:12px;margin-top:4px}
 textarea{font-size:16px;max-height:20dvh}.fresh textarea{min-height:68px}
 textarea::placeholder{font-size:13px}#compose{padding:10px;border-radius:16px}
 #compose .actions{gap:3px}#send,#stop{padding:8px 12px}
 .fresh .starters{grid-template-columns:1fr;gap:8px;margin-top:14px}
 .starters button{padding:10px 12px;border-radius:11px;gap:12px;min-height:47px}
 .starters small{display:none}.starters svg:first-child{width:26px;height:26px;padding:5px;border-radius:7px}
 .starters svg:last-child{display:block}
 .assistant{padding:5px 0}.assistant .stamp{position:static;width:24px;height:24px;margin:0 0 6px}
 .bubble{font-size:14px}.event,pre{font-size:12px}
 dialog{padding:16px}.reader{padding-block:18px}
 #activity{max-width:94%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 .fresh #completions{max-height:min(195px,28dvh)}
 #menuList button,#completions button{font-size:12px;grid-template-columns:minmax(90px,.9fr) minmax(0,1.2fr);padding:8px}
}
@media(max-height:680px){
 .fresh footer{padding-bottom:14px}.fresh .starters small,.fresh .heroLogo{display:none}
 .fresh #scroll{padding-top:8px}.fresh textarea{min-height:48px}
 .fresh .starters button{padding:6px 10px;min-height:39px}
}
@media(max-height:550px){
 #main.fresh .starters,#welcome p{display:none}
 #main.fresh #completions{top:auto;bottom:calc(100% + 3px);max-height:27dvh}
 header{min-height:41px}nav button{padding-block:6px}#welcome{padding:2px 0 9px}
 #welcome h1{font-size:18px}.fresh #scroll{margin-top:auto}
 #compose{padding:6px 10px}.actions{margin-top:4px}textarea{min-height:34px;max-height:21dvh}
 .fresh footer{margin-bottom:0}
}
@media(max-height:335px){#main.fresh #scroll{display:none}#main.fresh footer{margin-top:auto}.fresh textarea{min-height:28px}}
@media(max-width:365px){nav{gap:12px}nav button svg{display:none}#activeModel{max-width:26%}.fresh textarea{min-height:50px}}
@media(prefers-reduced-motion:reduce){*{transition:none!important;scroll-behavior:auto!important}}

__NAV_STYLE__
__WORKSPACE_STYLE__
</style></head>
<body>
<svg class="sprite" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">
<defs>
<symbol id="mark" viewBox="0 0 40 40"><path fill="currentColor" stroke="none" d="M5 4h8v32H5zm12 13L29 4h10L24 20l15 16H28L17 23z"/><path d="m17 4 5 0-5 6z" fill="currentColor" stroke="none"/></symbol>
<symbol id="folder" viewBox="0 0 24 24"><path d="M3 6q0-2 2-2h5l2 3h7q2 0 2 2v9q0 2-2 2H5q-2 0-2-2zM3 10h18"/></symbol>
<symbol id="search" viewBox="0 0 24 24"><circle cx="10" cy="10" r="6.5"/><path d="m15 15 6 6"/></symbol>
<symbol id="close" viewBox="0 0 24 24"><path d="M6 6l12 12m0-12L6 18"/></symbol>
<symbol id="check" viewBox="0 0 24 24"><path d="m9 12 2 2 4-5M21 12a9 9 0 1 1-9-9h2m3.5 1.5 2 2"/></symbol>
<symbol id="diff" viewBox="0 0 24 24"><path d="M5 3h10l4 4v14H5zM9 10h6m-3-3v6m-3 3h6"/></symbol>
<symbol id="commandsIcon" viewBox="0 0 24 24"><path d="M9 9h6v6H9zM9 9V6a3 3 0 1 0-3 3zm6 0V6a3 3 0 1 1 3 3zM9 15v3a3 3 0 1 1-3-3zm6 0v3a3 3 0 1 0 3-3z"/></symbol>
<symbol id="arrow" viewBox="0 0 24 24"><path d="M5 12h14m-6-6 6 6-6 6"/></symbol>
<symbol id="meeting" viewBox="0 0 24 24"><path d="M16 20v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2m14-16a4 4 0 0 1 0 8m4 8v-2a4 4 0 0 0-3-3.8"/><circle cx="9.5" cy="7.7" r="4"/></symbol>
<symbol id="letter" viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m4 7 8 6 8-6"/></symbol>
<symbol id="document" viewBox="0 0 24 24"><path d="M6 3h9l4 4v14H5V3h1m8 0v5h5M9 12h6m-6 4h5"/></symbol>
<symbol id="grid" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M3 9h18M3 15h18M10 9v12"/></symbol>
<symbol id="copyIcon" viewBox="0 0 24 24"><rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 5V3H3v13h2"/></symbol>
<symbol id="downIcon" viewBox="0 0 24 24"><path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/></symbol>
<symbol id="tiles" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/><path d="M14 6.5h7M17.5 3v7"/></symbol>
<symbol id="settingsIcon" viewBox="0 0 24 24"><path d="M3 6h3m4 0h11M3 12h11m4 0h3M3 18h5m4 0h9"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="10" cy="18" r="2"/></symbol>
</defs></svg>
<div id="shade" hidden></div>
<aside id="sidebar" aria-label="ワークスペース">
<div class="brand"><svg><use href="#mark"/></svg>Kiso <span>Code</span><button id="closeSide" class="icon" aria-label="設定を閉じる"><svg><use href="#close"/></svg></button></div>
<button id="workspace" title="セッション ID をコピー"><svg><use href="#folder"/></svg><span><strong id="project"></strong><small id="sid"></small></span><svg viewBox="0 0 24 24"><rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 5V3H3v13h2"/></svg></button>
<section class="block">
<div class="row" id="profileTools"><label for="profile">接続先<span id="keySource"></span></label><button id="connectionsOpen" aria-haspopup="dialog">追加・編集</button></div>
<select id="profile" aria-describedby="profileNote"></select>
<small id="profileNote" hidden>次の依頼に会話履歴が含まれます。</small>
<button id="browse" hidden><svg><use href="#search"/></svg>接続先のモデルを探す</button>
<label for="mode">ツールの権限</label>
<select id="mode"><option value="default">実行前に確認</option><option value="plan">計画のみ</option>
<option value="acceptEdits">編集を許可</option><option value="dontAsk">未許可の操作を拒否</option></select>
</section>
<section class="block stack">
<details open><summary>タスク <span id="countTasks">0</span></summary><ul id="tasks"></ul><ul id="jobs"></ul></details>
<details id="noteSection"><summary>固定メモ <span id="countPins">0</span></summary><ol id="notes"></ol><button id="pinButton">＋ メモを追加</button></details>
</section>
<div class="info">
<div class="row"><span>コンテキスト</span><span class="mono" id="ratio">—</span></div>
<progress id="meter" max="100" value="0" aria-label="コンテキスト使用率"></progress>
<div id="tokens" class="mono"></div>
<div class="row"><span>今回の推定費用</span><span class="mono" id="cost"></span></div>
<button id="exitApp" hidden><svg viewBox="0 0 24 24"><path d="M12 2v10M6 5a9 9 0 1 0 12 0"/></svg>Kiso を終了</button>
</div></aside>
<main id="main" class="fresh">
<header>
<button id="toggle" class="icon" aria-label="セッション設定" aria-expanded="false" aria-controls="sidebar"><svg viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="16" rx="3"/><path d="M9 4v16"/></svg></button>
<b>ローカルセッション</b><span id="busy" role="status">接続中</span>
<span id="elapsed" title="処理の経過時間" hidden></span>
<div class="spacer"></div>
<button id="stopWork" hidden>停止</button>
<button id="paletteOpen" aria-label="コマンドを検索"><svg><use href="#commandsIcon"/></svg><span>コマンド</span><kbd>Ctrl K</kbd></button>
<button id="settingsOpen" aria-haspopup="dialog" aria-label="設定" title="接続先・スキル・ツール・MCP・プラグイン"><svg><use href="#settingsIcon"/></svg><span>設定</span></button>
<button class="icon" id="theme" aria-label="配色を切り替える" title="ライト / ダーク"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path fill="currentColor" d="M12 3a9 9 0 0 0 0 18z"/></svg></button>
</header>
<nav aria-label="作業の表示">
<button id="chatTab" aria-pressed="true"><svg viewBox="0 0 24 24"><path d="M5 4h14q2 0 2 2v9q0 2-2 2H9l-5 4V6q0-2 1-2zM9 9h7m-7 4h4"/></svg>会話</button>
<button id="docOpen" aria-haspopup="dialog" title="ファイルを開く・Markdown を貼り付ける"><svg><use href="#document"/></svg>資料</button>
<button id="diffTab" aria-pressed="false"><svg><use href="#diff"/></svg>変更<span id="fileCount" hidden></span></button>
<button id="testTab" aria-pressed="false"><svg><use href="#check"/></svg>検証<span id="checkStatus" hidden></span></button>
<div class="spacer"></div><button id="findOpen" aria-label="会話を検索" aria-controls="chatFind" aria-expanded="false" title="会話を検索  Ctrl + Shift + F"><svg viewBox="0 0 24 24"><circle cx="10" cy="10" r="6.8"/><path d="m15 15 6 6"/></svg></button><button id="activeModel" title="モデルと権限の設定"></button>
</nav>
__NAV_FIND__
<div id="scroll">
<section class="width" id="welcome">
<div class="heroLogo"><svg><use href="#mark"/></svg></div>
<h1>今日は何を進めますか？</h1>
<p class="hint" id="welcomeHint">資料を添付するか、業務スキルを選んでください。</p>
</section>
<section class="width" id="messages" aria-live="polite"></section>
</div>
<section class="reader" id="changes" hidden>
<div class="width">
<div class="row"><h2>変更を確認</h2><button id="reloadDiff">更新</button></div>
<div class="scope"><button id="sessionDiff" aria-pressed="true">この会話</button><button id="gitDiff" aria-pressed="false">Git の差分</button></div>
<p id="diffSummary" class="hint" role="status"></p><div id="patches"></div>
<button id="undoButton" hidden>直前の編集を元に戻す…</button>
</div>
</section>
<section class="reader" id="checks" hidden>
<div class="width">
<h2>テストで検証</h2>
<p class="hint">プロジェクトのテストを実行し、実際の終了コードで判定します。</p>
<div id="checkCard"></div>
<p id="checkHint"></p>
<div class="actions"><button class="primary" id="verifyOnly">テストを実行</button><button id="verifyFix">失敗時に修正して再検証</button></div>
<p class="hint" id="fixDescription"></p>
</div>
</section>
<div id="activity" hidden></div>
<footer><div class="width">
<button id="jump" hidden>↓ 最新のメッセージ</button>
<div id="notice" class="error" role="alert"></div>
<form id="compose">
<div id="completions" role="listbox" aria-label="入力候補" hidden></div>
<div id="skillBar" hidden><button type="button" id="skillName"></button><button type="button" id="skillClear" title="スキルを外す" aria-label="スキルを外す">×</button><button id="skillExample" type="button">入力例を使う</button></div>
<div id="images" aria-label="送信予定の添付ファイル"></div>
<div id="destination" role="status" hidden></div>
<textarea rows="2" id="prompt" aria-label="メッセージ" aria-controls="completions" aria-autocomplete="list" placeholder="Kiso に依頼する…　@ ファイル　/ コマンド" required></textarea>
<div class="actions">
<input type="file" id="imageFiles" multiple accept="image/png,image/jpeg,image/gif,image/webp,.md,.markdown,.txt,.csv,.tsv,.docx,.xlsx,.pptx,.pdf" hidden>
<button class="icon" type="button" id="attach" aria-label="資料・画像を添付" title="資料・画像を添付（合計4件、5 MiBまで）"><svg viewBox="0 0 24 24"><path d="m8 12 7-7a4 4 0 0 1 6 6l-9 9a6 6 0 0 1-9-9l9-9m5 6-8 8a2 2 0 0 1-3-3l8-8"/></svg></button>
<button type="button" id="workOpen" aria-haspopup="dialog" hidden><svg><use href="#tiles"/></svg><span>業務スキル</span></button>
<button class="icon" type="button" id="mention" aria-label="ファイルを参照" title="ファイル参照">@</button>
<button class="icon" type="button" id="slash" aria-label="コマンドを挿入" title="コマンドを挿入">/</button>
<button type="button" id="projectOpen" title="ファイルや定義を検索  Ctrl + P" aria-label="ファイルや定義を検索"><svg viewBox="0 0 24 24"><path d="m7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16"/></svg><span>ファイル</span></button>
<div class="spacer"></div><span class="caption">Shift + Enter で改行</span>
<button type="button" id="stop" hidden>停止</button>
<button type="submit" id="send" class="primary">送信<svg viewBox="0 0 24 24"><path d="M12 20V4m-7 7 7-7 7 7"/></svg></button>
</div></form>
<div class="starters" id="ideas"></div></div></footer>
</main>
__NAV_DIALOG__
<dialog id="palette" aria-labelledby="paletteTitle">
<div class="row"><h2 id="paletteTitle">コマンドとスキル</h2><button class="icon" id="closePalette" aria-label="コマンドを閉じる"><svg><use href="#close"/></svg></button></div>
<input type="search" id="searchCommands" placeholder="名前や機能で検索" aria-label="コマンドとスキルを検索" autocomplete="off">
<div id="menuList"></div>
<small>↑ ↓ で選択　Enter で入力欄に挿入　Esc で閉じる</small>
</dialog>
<div id="toast" role="status" hidden></div>
<dialog id="dialog" aria-labelledby="title"><h2 id="title"></h2><div id="question"></div><div id="answerError" class="error" role="alert"></div><div class="actions"><div class="spacer"></div>
<button id="deny">拒否</button><button id="allow" class="primary">今回だけ許可</button></div></dialog>
<dialog id="catalog" aria-labelledby="catalogTitle">
<div class="row"><h2 id="catalogTitle">モデルを選択</h2><button id="closeCatalog" aria-label="閉じる"><svg viewBox="0 0 24 24"><path d="m5 5 14 14M19 5 5 19"/></svg></button></div>
<div class="hint" id="catalogSource"></div>
<input type="search" id="filterModels" placeholder="モデル名や ID で絞り込む" aria-label="モデルを絞り込む" autocomplete="off">
<div id="catalogInfo" class="hint" role="status"></div><div id="catalogList"></div>
</dialog>
__WORKSPACE_DIALOG__
<script nonce="__NONCE__" type="text/plain" id="markdownLexer">__LEXER__</script>
<script nonce="__NONCE__">
const $=s=>document.getElementById(s), key='kiso-local-'+location.port;
if(location.hash){sessionStorage.setItem(key,location.hash.slice(1));history.replaceState(null,'','/')}
const token=sessionStorage.getItem(key);
let exiting=false;
let seq=0, current=null, state={}, pending=null, fields=[], files=[], sending=false, lastDraft='';
const say=e=>{$('notice').textContent=e.message||String(e)};
async function api(path,data){
 const headers={Authorization:'Bearer '+token}, opts={headers};
 if(data!==undefined){headers['Content-Type']='application/json';opts.method='POST';opts.body=JSON.stringify(data)}
 const r=await fetch('/api/'+path,opts);const json=await r.json();
 if(!r.ok)throw Error(json.error||r.status);return json;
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
       $('catalog').close();sidebar(false);$('activeModel').focus();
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
  const share=request.name==='ShareHistory';
  $('title').textContent=share?'会話履歴の送信':request.name+' の承認';
  $('allow').textContent=share?'この会話で許可':'今回だけ許可';
  add('hint',request.reason==='Approval required'?'実行する内容を確認してください。':request.reason,$('question'));
  const pre=request.content.startsWith('--- ')?patch(request.content):el('pre',request.content);
  $('question').append(pre);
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

const main=$('main'), input=$('prompt'), scrollArea=$('scroll'), menu=$('completions');
let page='chat', diffMode='session', diffVersion=0, toastTimer, revision=0, progress=null;
const mobile=matchMedia('(max-width:920px)'), touch=matchMedia('(pointer:coarse)');
const statusLabels={passed:'成功',failed:'失敗',not_run:'未実行',inconclusive:'要確認',denied:'未許可',running:'実行中',interrupted:'中断'};
const taskLabels={pending:'○',in_progress:'◐',completed:'✓',active:'◐',running:'◐',failed:'×',interrupted:'■'};
const formatNumber=v=>v.toLocaleString('ja-JP');
function el(tag,txt,cls=''){
 const node=document.createElement(tag);if(cls)node.className=cls;if(txt!=null)node.textContent=txt;return node;
}
function toast(text){
 if(exiting)return;
 const box=$('toast');
 box.textContent=text;box.hidden=false;clearTimeout(toastTimer);
 toastTimer=setTimeout(()=>box.hidden=true,2100);
}
async function copyText(text){
 try{await navigator.clipboard.writeText(text);toast('コピーしました')}
 catch{toast('コピーできません。テキストを選択してください。')}
}
function sidebar(open){
 const show=open&&(mobile.matches||!!window.kisoDesktop);
 $('sidebar').classList.toggle('show',show);$('shade').hidden=!show;
 $('toggle').setAttribute('aria-expanded',String(show));main.inert=show;
 if(show)$('closeSide').focus();
}
$('closeSide').onclick=$('shade').onclick=()=>{sidebar(false);$('toggle').focus()};
$('toggle').onclick=()=>sidebar(true);
mobile.onchange=()=>sidebar(false);
$('workspace').onclick=()=>copyText(state.session_id);
$('activeModel').onclick=()=>preferences.open('connections');
try{document.documentElement.dataset.theme=localStorage.getItem('kiso-theme')==='dark'?'dark':'light'}catch{}
$('theme').onclick=()=>{
 const t=document.documentElement.dataset;
 t.theme=t.theme==='dark'?'light':'dark';
 try{localStorage.setItem('kiso-theme',t.theme)}catch{}
};
function add(kind,text,parent=$('messages')){
 const p=el('div',text,kind);parent.append(p);
 if(parent===$('messages')){main.classList.remove('fresh');$('welcome').hidden=true}
 return p;
}
let nextCommand;
async function inspectCommand(){
 if(state.busy||page!=='test')return;
 try{nextCommand=(await api('check-command',{})).command}
 catch(e){nextCommand=undefined;say(e)}
 if(page==='test')renderCheck();
}
function renderCheck(){
 const v=state.verification, card=$('checkCard');
 const status=progress?.status==='running'?'running':v?.stale?'stale':v?.status;
 $('checkStatus').hidden=!status;
 $('checkStatus').textContent=status==='passed'?'✓':status==='running'?'…':'!';
 $('checkStatus').className=status==='passed'?'ok':status==='running'?'':'failed';
 card.replaceChildren();
 card.append(el('h3',status==='stale'?'再検証を推奨':statusLabels[status]||'まだ実行していません',status&&status!=='passed'&&status!=='running'?'failed':''));
 if(status==='stale')card.append(el('p','前回の検証後に操作がありました。以下は前回の結果です。'));
 const command=nextCommand??state.verify_command;
 card.append(el('pre',v?.command||command||(command===''?'テスト未検出。起動時に --verify-command でコマンドを指定してください。':'テストコマンドを確認中…')));
 (v?.attempts||[]).forEach((attempt,i)=>{
   const row=el('div',null,'row');
   row.append(el('b',(i+1)+' 回目　'+statusLabels[attempt.status]),
     el('span',attempt.exit_code==null?'実行なし':'exit '+attempt.exit_code,'mono'),
     el('small',formatNumber(attempt.duration_ms)+' ms'));
   card.append(row);
 });
 if(v?.command && command!=null && command!==v.command){
   card.append(el('small','次の実行コマンド'),el('pre',command||'未検出'));
 }
 $('checkHint').textContent=state.mode==='plan'?'計画モードではテストを実行できません。設定で権限を変更してください。':
   !state.slash?'コマンドは無効です。':'実行には Bash の許可設定が適用されます。結果の詳細は会話に表示します。';
 $('fixDescription').textContent='自動修正は最大 '+state.fix_attempts+' 回です。修正中は選択したモデルを使います。';
 $('verifyOnly').disabled=state.busy||state.mode==='plan'||!state.slash||!command;
 $('verifyFix').disabled=$('verifyOnly').disabled||!state.fix_attempts;
}

let started=0, timer;
function tick(){
 const secs=Math.max(0,Math.floor((performance.now()-started)/1000));
 $('elapsed').textContent=Math.floor(secs/60)+':'+String(secs%60).padStart(2,'0');
}
function workControls(){
 $('projectOpen').disabled=!!state.busy;
 const away=state.busy&&page!=='chat';
 $('stopWork').hidden=!away;$('paletteOpen').hidden=!!away;
 $('elapsed').hidden=!state.busy;
 if(state.busy){
   tick();timer??=setInterval(tick,1000)
 }else{clearInterval(timer);timer=undefined}
}
async function refresh(){
 const turn=++revision, snapshot=await api('state');
 if(exiting||turn!==revision)return;state=snapshot;
 $('exitApp').hidden=!state.desktop;
 $('exitApp').disabled=state.busy||sending||exiting;
 $('connectionsOpen').disabled=$('settingsOpen').disabled=state.busy||sending||exiting;
 document.querySelector('header b').textContent=state.name||state.project;
 document.title=state.project+' · Kiso Code';
 $('project').textContent=state.project;$('sid').textContent=state.session_id.slice(0,12);
 const ratio=Math.min(100,Math.round(state.tokens*100/state.context_window));
 $('tokens').textContent=formatNumber(state.tokens)+' / '+formatNumber(state.context_window)+' tokens';
 $('ratio').textContent=ratio+'%';$('meter').value=ratio;
 $('cost').textContent=(state.cost===null?'単価未設定':'$'+state.cost.toFixed(5))+(state.budget?' / $'+state.budget:'');
 $('busy').textContent=state.pending.length?'確認待ち':state.busy?'処理中':'待機中';
 started=performance.now()-state.elapsed_ms;workControls();
 $('busy').classList.toggle('wait',state.busy);$('busy').classList.remove('offline');
 if(state.changes_count!=null){
   $('fileCount').hidden=!state.changes_count;$('fileCount').textContent=formatNumber(state.changes_count);
 }
 $('stop').hidden=!state.busy;$('send').hidden=state.busy;$('send').disabled=state.busy||sending;
 $('stop').disabled=!state.busy;
 $('keySource').textContent=state.auth_source==='none'?'':state.auth_source;
 const compactModel=matchMedia('(max-width:620px)').matches;
 $('activeModel').textContent=compactModel?(state.routing?'Auto':state.active_model.split(':')[0]):(state.routing?'Auto · ':'')+state.active_model;
 $('activeModel').setAttribute('aria-label','接続先を選択　'+state.active_model);
 $('activeModel').title=state.active_model+' · '+(state.active_server||state.server);
 if(!state.busy){$('activity').hidden=true;progress=null}
 imageStatus();
 const profiles=JSON.stringify([state.model,state.profiles]);
 if($('profile').dataset.choices!==profiles){
  $('profile').replaceChildren(new Option(state.model,''));
  for(const name of state.profiles)$('profile').add(new Option(name,name));
  $('profile').dataset.choices=profiles;
 }
 $('profile').value='';$('profile').disabled=state.busy||!state.profiles.length;
 $('profile').title=state.model+' · '+state.server;
 $('profileNote').hidden=!state.profiles.length;
 $('profileNote').textContent=state.history_policy==='deny'?'別の宛先への履歴送信を禁止中です。':
  state.history_policy==='allow'?'新しい宛先への履歴送信が許可されています。':'新しい外部宛先への履歴送信は確認します。';
 $('browse').hidden=!state.can_list_models;$('browse').disabled=state.busy;
 if($('catalog').open&&(state.busy||!state.can_list_models||catalog&&catalog.active!==state.model))$('catalog').close();
 if(![...$('mode').options].some(o=>o.value===state.mode))$('mode').add(new Option(state.mode,state.mode));
 $('mode').value=state.mode;$('mode').disabled=state.busy;
 $('tasks').replaceChildren();$('jobs').replaceChildren();$('notes').replaceChildren();
 for(const t of state.tasks)$('tasks').append(el('li',(taskLabels[t.status]||'·')+'  '+t.subject));
 for(const j of state.jobs)$('jobs').append(el('li',(taskLabels[j.status]||'·')+'  '+j.name+' · '+j.status));
 if(!state.tasks.length&&!state.jobs.length)$('tasks').append(el('li','進行中のタスクはありません'));
 $('countTasks').textContent=state.tasks.length+state.jobs.length;
 $('countPins').textContent=state.pins.length;
 state.pins.forEach((t,i)=>{
   const item=el('li',t),btn=el('button','解除');
   btn.disabled=state.busy||!state.slash;
   btn.onclick=()=>quick('/unpin '+(i+1));
   item.append(btn);$('notes').append(item)
 });
 $('pinButton').disabled=!state.slash;
 $('paletteOpen').disabled=state.busy||!state.slash;
 $('slash').disabled=!state.slash;
 $('mention').disabled=state.busy;
 $('undoButton').disabled=state.busy||!state.slash;
 if(state.pending.length){$('documentDialog').close();$('workDialog').close();$('palette').close();sidebar(false);hideHints()}
 showRequest(state.pending[0]);renderCheck();
}
function patch(text){
 const pre=el('pre',null,'patch');
 for(const line of text.split('\n')){
   const c=line.startsWith('+')?'plus':line.startsWith('-')?'minus':line.startsWith('@@')?'hunk':'';
   pre.append(el('span',line,c));
 }
 return pre;
}
async function changes(){
 const n=++diffVersion, holder=$('patches');
 $('sessionDiff').setAttribute('aria-pressed',String(diffMode==='session'));
 $('gitDiff').setAttribute('aria-pressed',String(diffMode==='git'));
 $('diffSummary').textContent=state.busy?'作業完了後に差分を表示します。':'変更を取得中…';
 holder.replaceChildren();$('undoButton').hidden=true;
 if(state.busy)return;
 try{
  const data=await api('changes',{scope:diffMode});
  if(n!==diffVersion)return;
  if(diffMode==='git'){
    $('diffSummary').textContent=data.patch?'Git 管理下のファイル':'Git に変更はありません。';
    if(data.patch)holder.append(patch(data.patch));
  }else{
    const rows=data.files;
    $('fileCount').textContent=rows.length;$('fileCount').hidden=!rows.length;
    $('diffSummary').textContent=(rows.length?rows.length+' ファイルの編集履歴':'この会話での編集はまだありません。')+(data.truncated?'　一部の差分を省略しました。':'');
    for(const [i,f] of rows.entries()){
     const d=el('details'), label=el('summary', f.path);
     if(f.added!=null){label.append(el('span','   +'+f.added,'plus'),el('span',' −'+f.removed,'minus'))}
     d.append(label,patch(f.diff));d.open=i===0;holder.append(d);
     if(state.slash&&['added','modified'].includes(f.state)&&f.path.trim()===f.path&&!f.path.includes('"')){
       const actions=el('div',null,'fileAction'), restore=el('button','このファイルだけ戻す…');
       if(f.state==='added')actions.append(el('small','新規作成したファイル'));
       restore.onclick=async()=>{
        if(state.busy||sending)return;
        restore.disabled=true;
        if(!await act('query',{prompt:'/undo-file "'+f.path+'"',model:state.model,destination:state.destination}))restore.disabled=false
       };
       actions.append(restore);d.append(actions)
     }
    }
    $('undoButton').hidden=!rows.length;
  }
 }catch(e){if(n===diffVersion)$('diffSummary').textContent=e.message}
}
function navigate(to){
 page=to;sidebar(false);hideHints();
 if(to!=='chat')closeFind();
 for(const [id,section] of [['chat','scroll'],['diff','changes'],['test','checks']]){
  $(id+'Tab').setAttribute('aria-pressed',String(to===id));$(section).hidden=to!==id
 }
 document.querySelector('footer').hidden=to!=='chat';
 workControls();
 if(to==='diff')changes();
 if(to==='test'){nextCommand=undefined;renderCheck();inspectCommand()}
 if(to==='chat'&&!touch.matches)input.focus({preventScroll:true});
}
for(const t of ['chat','diff','test'])$(t+'Tab').onclick=()=>navigate(t);
$('sessionDiff').onclick=()=>{diffMode='session';changes()};
$('gitDiff').onclick=()=>{diffMode='git';changes()};
$('reloadDiff').onclick=changes;
async function quick(prompt){
 if(state.busy||sending)return;
 navigate('chat');await act('query',{prompt,model:state.model,destination:state.destination});
}
$('verifyOnly').onclick=()=>quick('/verify');
$('verifyFix').onclick=()=>quick('/verify --fix');
$('undoButton').onclick=()=>quick('/undo');
function assistant(){
 const node=add('bubble assistant',''), stamp=el('div',null,'stamp'), body=el('div',null,'body');
 stamp.append(document.querySelector('.heroLogo svg').cloneNode(true));node.append(stamp,body);return body;
}
let streamText='', streamTimer=0;
function endStream(){
 clearTimeout(streamTimer);streamTimer=0;streamText='';
 current=null;
}
function delta(part){
 current??=assistant();
 if(streamText.length>=100000)return;
 streamText+=part.slice(0,100000-streamText.length);
 if(!streamTimer)streamTimer=setTimeout(()=>{
   streamTimer=0;
   if(current)markdown.show(current,streamText,{live:true});
 },streamText.length<10000?55:220);
}
function finish(text,partial=false){
 const body=current||assistant();
 endStream();
 markdown.show(body,text);
 body.parentElement.append(office.actions(text,body,partial));
}

function draw(e){
 if(e.parent_tool_use_id)return;
 if(e.type==='reset'){$('messages').replaceChildren();endStream();lastDraft='';$('welcome').hidden=false;main.classList.add('fresh')}
 if(e.type==='system'){
  if(e.subtype==='local_command_output')add('event transcript',e.content);
  if(e.subtype==='warning')add('error',e.message);
  if(e.subtype==='model_switch'||e.subtype==='model_fallback'){
    const why=({research:'調査',implementation:'実装',review:'レビュー'})[e.task]||(e.subtype==='model_fallback'?'代替モデル':'モデル変更');
    add('event',why+'  ·  '+e.from+' → '+e.model)
  }
  if(e.subtype==='compact_boundary')add('event','コンテキストを要約しました');
  if(e.subtype==='verification'){
    progress=e;
    if(e.status!=='running')add(e.status==='passed'?'event ok':'error',e.summary);
    renderCheck()
  }
 }
 if(e.type==='tool_progress'){
  if(e.status==='started'){$('activity').textContent=e.tool_name+' を実行中…';$('activity').hidden=false}
  else $('activity').hidden=true;
  if(e.details?.diff){
    const details=el('details');details.append(el('summary','編集内容を表示'),patch(e.details.diff));
    $('messages').append(details);$('fileCount').hidden=false;$('fileCount').textContent='•';
  }
 }
 if(e.type==='user')for(const b of e.message.content){if(b.type==='text'){
    const bubble=add('bubble user',b.text);
    if(b.text&&!['[image]','[document]'].includes(b.text)){
     const reuse=el('button','入力欄に戻す','reuse');
     reuse.onclick=()=>{
       if(input.value.trim()||files.length||office.active())return toast('入力中の下書きを先に送信または消去してください');
       office.reuse(b.draft??b.text);
       if(b.draft!==undefined)toast('依頼文を戻しました。必要な資料はもう一度添付してください。')
     };
     bubble.append(reuse)
    }
   }
    if(b.type==='tool_result'&&b.is_error)add('error',typeof b.content==='string'?b.content:'Tool error')}
 if(e.type==='stream_event'&&e.event.delta?.text)delta(e.event.delta.text);
 if(e.type==='assistant'){for(const b of e.message.content){
    if(b.type==='text')finish(b.text);
    if(b.type==='tool_use')add('event',b.name+'  '+(b.input.file_path||b.input.description||b.input.path||b.input.pattern||b.input.notebook_path||''))}
    if(current)finish(streamText,true)}
 if((e.type==='idle'||e.type==='result')&&current)finish(streamText,true);
 if(e.type==='result'&&e.is_error)add('error',e.result);
 if(e.type==='notification')add('event',e.message);
 if(e.type==='artifact')add('event',e.path);
}
$('exitApp').onclick=async()=>{
 if(exiting||sending||state.busy||!confirm('Kiso を終了し、この端末のローカルサーバーを停止します。未送信の下書きや添付は失われます。終了しますか？'))return;
 $('exitApp').disabled=true;
 try{
   await api('exit',{confirm:true});
   exiting=true;
   revision++;
   clearTimeout(toastTimer);clearTimeout(streamTimer);clearTimeout(delay);clearInterval(timer);
   sessionStorage.removeItem(key);
   const end=el('section',null,'ended');
   end.append(el('h1','Kiso を終了しました'),el('p','このタブを閉じてください。'));
   document.body.replaceChildren(end);
 }catch(e){$('exitApp').disabled=false;say(e)}
};
async function poll(){
 let attempts=0;
 while(!exiting){
  try{
   if(!state.session_id||attempts)await refresh();
   const {events}=await api('events?after='+seq);
   if(exiting)return;
   const stick=scrollArea.scrollHeight-scrollArea.scrollTop-scrollArea.clientHeight<130;
   for(const row of events){seq=row.seq;draw(row.event)}
   if(stick&&$('chatFind').hidden)scrollArea.scrollTop=scrollArea.scrollHeight;
   if(!$('chatFind').hidden&&events.some(r=>r.event.type!=='stream_event'))searchChat(false);
   if(events.some(r=>r.event.type!=='stream_event'))await refresh();
   if(exiting)return;
   if(page==='diff'&&events.some(r=>r.event.type==='idle'))changes();
   if(page==='test'&&events.some(r=>r.event.type==='idle'))inspectCommand();
   if(attempts)$('notice').textContent='';
   attempts=0;
  }catch(e){
   if(exiting)return;
   $('busy').textContent='未接続';$('busy').classList.add('offline');$('send').disabled=true;
   say(e);if(!token||e.message.includes('private URL'))return;
   await new Promise(resolve=>setTimeout(resolve,Math.min(10000,800*(++attempts))));
  }
 }
}
scrollArea.onscroll=()=>$('jump').hidden=scrollArea.scrollHeight-scrollArea.scrollTop-scrollArea.clientHeight<160;
$('jump').onclick=()=>scrollArea.scrollTop=scrollArea.scrollHeight;
async function act(path,data){try{$('notice').textContent='';await api(path,data);await refresh();return true}catch(e){say(e);await refresh().catch(say);return false}}
__ATTACHMENTS__
let hintVersion=0,hintIndex=0,highlight=false,composing=false,cache,delay;
function hideHints(){
 clearTimeout(delay);hintVersion++;highlight=false;menu.hidden=true;menu.replaceChildren();
 input.removeAttribute('aria-activedescendant');
}
async function commands(){
 if(!cache)cache=(await api('complete',{prefix:'/'})).commands;
 return cache;
}
function match(items,query){
 const q=query.trim().replace(/^\//,'').toLowerCase();
 const first=['minutes','email','summary','data-summary','reply','compare','report','translate','review','verify','diff','help'];
 const rank=k=>q?(k===q?-1:k.startsWith(q)?0:1):(first.includes(k)?first.indexOf(k):99);
 return Object.entries(items).filter(([k,v])=>(k+' '+v).toLowerCase().includes(q)).sort(([a],[b])=>rank(a)-rank(b))
}
function selectIndex(list,index){
 const buttons=list.querySelectorAll('button');if(!buttons.length)return 0;
 index=(index+buttons.length)%buttons.length;
 buttons.forEach((b,i)=>b.classList.toggle('selected',index===i));
 buttons[index].scrollIntoView({block:'nearest'});
 return index;
}
function fill(value){
 navigate('chat');hideHints();input.value=value;input.focus();input.setSelectionRange(value.length,value.length);office.update()
}
function addDraft(t){
 const skill=t.startsWith('/')&&office.find(t.slice(1).trim());
 if(skill){office.choose(skill);return}
 if(office.active()&&t.startsWith('/'))return toast('選択中の業務スキルを外してからコマンドを選んでください。');
 if(!input.value.trim())return fill(t);
 if(t.startsWith('/')){
  if(input.value.trim().startsWith('/'))return toast('入力中のコマンドを先に送信または消去してください');
  fill(t.trimEnd()+' '+input.value);
 }else fill(input.value+'\n'+t);
}
function insertText(value){
 navigate('chat');input.focus();
 const start=input.selectionStart, before=input.value.slice(0,start);
 input.setRangeText((before&&!/\s$/.test(before)?' ':'')+value,start,input.selectionEnd,'end');
 scheduleHints()
}
$('pinButton').onclick=()=>addDraft('/pin ');
$('mention').onclick=()=>insertText('@');
$('slash').onclick=()=>input.value.trim()?openPalette():insertText('/');
function scheduleHints(){
 hideHints();if(composing||state.busy||sending)return;
 const end=input.selectionStart, raw=input.value.slice(0,end);
 const path=raw.match(/(?:^|\s)(@(?:"[^"\n]*|[^\s"]*))$/);
 const prefix=path?path[1]:(/^\/\S*$/.test(raw)?raw:'');
 if((office.active()&&!path)||!prefix||prefix.length>512||input.selectionEnd!==end||(!path&&!state.slash))return;
 const n=hintVersion;
 delay=setTimeout(async()=>{
  try{
   const rows=path?(await api('complete',{prefix})).paths.map(p=>[p,'']):match(await commands(),prefix);
   if(n!==hintVersion||!rows.length||input.selectionStart!==end||document.activeElement!==input)return;
   if(rows.length===1&&prefix===(path?rows[0][0]:'/'+rows[0][0]))return;
   menu.replaceChildren();hintIndex=0;
   rows.slice(0,20).forEach(([name,desc],i)=>{
    const btn=el('button',path?name:'/'+name,path?'path':'');btn.type='button';
    btn.setAttribute('role','option');btn.id='choice-'+i;btn.tabIndex=-1;
    if(desc)btn.append(el('small',desc));
    btn.onmousedown=ev=>ev.preventDefault();
    btn.onclick=()=>{
     const folder=path&&name.endsWith('/');
     input.setRangeText((path?name:'/'+name)+(folder?'':' '),end-prefix.length,end,'end');
     input.focus();hideHints();if(folder)scheduleHints()
    };
    menu.append(btn);
   });
   menu.hidden=false;menu.scrollTop=0;menu.firstChild.classList.add('selected');input.setAttribute('aria-activedescendant','choice-0');
  }catch{if(n===hintVersion)hideHints()}
 },100)
}
input.oncompositionstart=()=>{composing=true;hideHints()};
input.oncompositionend=()=>{composing=false;scheduleHints()};
input.oninput=scheduleHints;
input.onkeydown=e=>{
 if(composing||e.isComposing||e.keyCode===229)return;
 if(!office.active()&&e.key==='ArrowUp'&&lastDraft&&!input.value&&!files.length&&!e.shiftKey&&!e.altKey&&!e.ctrlKey&&!e.metaKey){
   e.preventDefault();office.reuse(lastDraft);return
 }
 if(!menu.hidden){
  if(e.key==='Escape'){e.preventDefault();hideHints();return}
  if(['ArrowUp','ArrowDown'].includes(e.key)){
   e.preventDefault();highlight=true;
   hintIndex=selectIndex(menu,hintIndex+(e.key==='ArrowDown'?1:-1));input.setAttribute('aria-activedescendant','choice-'+hintIndex);return
  }
  if(e.key==='Tab'&&!e.shiftKey||e.key==='Enter'&&highlight&&!e.shiftKey){e.preventDefault();menu.children[hintIndex]?.click();return}
  if(['ArrowRight','ArrowLeft','Home','End'].includes(e.key))hideHints();
 }
 if(e.key==='Enter'&&!e.shiftKey&&(e.metaKey||e.ctrlKey||!touch.matches)){e.preventDefault();hideHints();$('compose').requestSubmit()}
};
document.addEventListener('pointerdown',e=>{if(!menu.contains(e.target)&&e.target!==input)hideHints()});
let paletteIndex=0;
async function openPalette(){
 if(state.busy||!state.slash)return;
 sidebar(false);hideHints();$('searchCommands').value='';$('palette').showModal();$('searchCommands').focus();
 try{await commands();populatePalette()}catch(e){$('palette').close();say(e)}
}
function populatePalette(){
 const list=$('menuList'), rows=match(cache||{},$('searchCommands').value);
 list.replaceChildren();paletteIndex=0;
 if(!rows.length)add('hint','一致するコマンドはありません',list);
 for(const [key,description] of rows){
  const b=el('button','/'+key);
  b.append(el('small',description));b.onclick=()=>{$('palette').close();addDraft('/'+key+' ')};
  list.append(b);
 }
 list.scrollTop=0;list.querySelector('button')?.classList.add('selected');
}
$('searchCommands').oninput=populatePalette;
$('searchCommands').onkeydown=e=>{
 if(e.isComposing||e.keyCode===229)return;
 if(e.key==='Enter'){e.preventDefault();$('menuList').querySelectorAll('button')[paletteIndex]?.click()}
 if(['ArrowDown','ArrowUp'].includes(e.key)){
   e.preventDefault();paletteIndex=selectIndex($('menuList'),paletteIndex+(e.key==='ArrowDown'?1:-1))
 }
};
$('paletteOpen').onclick=openPalette;$('closePalette').onclick=()=>$('palette').close();
document.addEventListener('keydown',e=>{
 if(exiting)return;
 if(document.querySelector('dialog[open]')||e.isComposing||e.keyCode===229)return;
 if(e.key==='Escape'){sidebar(false);hideHints()}
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();openPalette()}
 if((e.ctrlKey||e.metaKey)&&e.key===','){e.preventDefault();preferences.open('connections')}
 if((e.ctrlKey||e.metaKey)&&e.shiftKey&&e.key.toLowerCase()==='f'){e.preventDefault();openFind()}
 if((e.ctrlKey||e.metaKey)&&!e.shiftKey&&e.key.toLowerCase()==='p'){e.preventDefault();openProject()}
 if(e.key==='/'&&!document.activeElement?.matches('input,select,textarea')){e.preventDefault();openPalette()}
});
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

$('stop').onclick=$('stopWork').onclick=()=>act('interrupt',{});
__NAV_SCRIPT__
__WORKSPACE_SCRIPT__
poll();
</script></body></html>"""

HTML = (
    HTML.replace("__NAV_STYLE__", panel_navigation.STYLE)
    .replace("__NAV_DIALOG__", panel_navigation.DIALOG)
    .replace("__NAV_FIND__", panel_navigation.FIND)
    .replace("__NAV_SCRIPT__", panel_navigation.SCRIPT)
    .replace(
        "__WORKSPACE_STYLE__",
        "\n".join(_asset(p) for p in ("markdown.css", "workspace.css", "settings.css")),
    )
    .replace("__WORKSPACE_DIALOG__", _asset("workspace.html") + "\n" + _asset("settings.html"))
    .replace("__ATTACHMENTS__", _asset("attachments.js"))
    .replace("__LEXER__", _asset("marked.umd.js") + "\n" + _asset("lexer.js"))
    .replace(
        "__WORKSPACE_SCRIPT__",
        "\n".join(
            _asset(p)
            for p in (
                "diagrams.js",
                "equations.js",
                "markdown.js",
                "workspace.js",
                "settings.js",
                "connections.js",
                "extensions.js",
                "servers.js",
                "plugins.js",
            )
        ),
    )
)
