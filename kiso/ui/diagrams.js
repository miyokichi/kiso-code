// Local, non-executable Mermaid subset for simple business diagrams.
// All labels are text nodes. Click directives, HTML and styles have no interpreter.
const diagrams = (() => {
  function svg(name, attrs = {}, text) {
    const node = document.createElementNS("http://www.w3.org/2000/svg",name);
    for (const [k,v] of Object.entries(attrs)) node.setAttribute(k,v);
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function canvas(width,height,description) {
    const root = svg("svg",{viewBox:"0 0 "+width+" "+height, width, height, role:"img","aria-label":description});
    root.append(svg("title",{},description));
    if (width > 460) root.classList.add("wide");
    return root;
  }
  function label(x,y,text,extra = {}) {
    return svg("text",{x,y,"text-anchor":"middle","dominant-baseline":"middle",...extra},text);
  }
  function arrow(root,d,x,y,angle,dash,tip) {
    root.append(svg("path",{d,class:"edge","stroke-dasharray":dash ? "5 5" : "none"}));
    if (tip) root.append(svg("path",{d:"M-8 -4 L0 0 L-8 4 Z",fill:"var(--muted)",
      transform:"translate("+x+" "+y+") rotate("+angle+")"}));
  }
  function box(root,x,y,title,shape) {
    const rows = title.match(/.{1,9}/gu);
    if (!rows || rows.length > 3) throw Error("long label");
    if (shape === "{") root.append(svg("polygon",{class:"node",points:
      (x-82)+","+y+" "+x+","+(y-42)+" "+(x+82)+","+y+" "+x+","+(y+42)}));
    else root.append(svg("rect",{x:x-76,y:y-34,width:152,height:68,rx:shape === "(" ? 32 : 9,class:"node"}));
    rows.forEach((s,i)=>root.append(label(x,y+(i-(rows.length-1)/2)*18,s)));
  }
  function flow(lines,direction) {
    const nodes = new Map(), links = [];
    function read(line) {
      const m = /^([\p{L}\d_][\p{L}\d_-]*?)(?=\s|$|--|==|-\.|[\[({])(?:\s*(?:\[([^\]]+)\]|\(([^)]+)\)|\{([^}]+)\}))?/u.exec(line);
      if (!m) throw Error();
      const key = m[1], title = m[2] || m[3] || m[4];
      if (!nodes.has(key)) nodes.set(key,{key,title:key,level:0});
      const node = nodes.get(key);
      if (title) {
        node.title = title.replace(/^"(.*)"$/,"$1");
        node.shape = m[4] ? "{" : m[3] ? "(" : "[";
      }
      return [node,line.slice(m[0].length).trim()];
    }
    for (const line of lines) {
      let [from, rest] = read(line);
      while (rest) {
        const edge = /^(?:(-->|---|==>|-\.->)\s*(?:\|([^|]*)\|)?|--\s+(.+?)\s+-->)/.exec(rest);
        if (!edge || links.length > 44) return;
        const [to,tail] = read(rest.slice(edge[0].length).trim());
        links.push({from,to,title:edge[2]||edge[3],style:edge[1]});
        rest = tail;
        from = to;
      }
    }
    if (!nodes.size || nodes.size > 28) return;
    // A cycle or a long-range edge needs a more sophisticated routing engine.
    for (let step=0;step<nodes.size;step++) {
      let changed = false;
      for (const {from,to} of links) {
        if (to.level <= from.level) { to.level = from.level+1; changed = true; }
      }
      if (!changed) break;
      if (step === nodes.size-1) return;
    }
    if (links.some(e=>e.to.level !== e.from.level+1 || (e.title || "").length > 14)) return;
    const levels = [];
    for (const n of nodes.values()) (levels[n.level] ??= []).push(n);
    const horizontal = ["LR","RL"].includes(direction), reverse = ["BT","RL"].includes(direction);
    const span = Math.max(...levels.map(l=>l.length));
    const w = horizontal ? levels.length*250-62 : span*194;
    const h = horizontal ? span*112 : levels.length*162-50;
    const root = canvas(w,h,lines.join("　"));
    for (const [level,items] of levels.entries()) {
      const a = reverse ? levels.length-level-1 : level;
      items.forEach((n,i) => {
        const b = (i + (span-items.length+1)/2);
        n.x = horizontal ? a*250+94 : b*194;
        n.y = horizontal ? b*112 : a*162+56;
      });
    }
    for (const {from,to,title,style} of links) {
      const sign = reverse ? -1 : 1;
      const pad = n => horizontal ? n.shape === "{" ? 82 : 76 : n.shape === "{" ? 42 : 34;
      const start = [from.x+(horizontal ? sign*pad(from) : 0),from.y+(horizontal ? 0 : sign*pad(from))];
      const end = [to.x-(horizontal ? sign*pad(to) : 0),to.y-(horizontal ? 0 : sign*pad(to))];
      const x = (start[0]+end[0])/2, y = (start[1]+end[1])/2;
      const path = horizontal ? " C"+x+","+start[1]+" "+x+","+end[1] : " C"+start[0]+","+y+" "+end[0]+","+y;
      arrow(root,"M"+start+path+" "+end,...end,horizontal ? reverse ? 180 : 0 : reverse ? -90 : 90,style === "-.->",style !== "---");
      if (title) root.append(label(x,y-10,title,{class:"edge-label",stroke:"var(--paper)","stroke-width":5,"paint-order":"stroke"}));
    }
    for (const n of nodes.values()) box(root,n.x,n.y,n.title,n.shape);
    return root;
  }
  function sequence(lines) {
    const actors = new Map(), messages = [];
    function add(key,t) { if (!actors.has(key)) actors.set(key,{x:95+actors.size*209,title:t||key}); }
    for (const line of lines) {
      const actor = /^(?:participant|actor)\s+(\S+)(?:\s+as\s+(.+))?$/.exec(line);
      if (actor) { add(actor[1],actor[2]); continue; }
      const m = /^([^>\s:-]+)\s*(--?>>?)\s*([^>\s:-]+)\s*:\s*(.+)$/.exec(line);
      if (!m || m[1] === m[3] || m[4].length > 40) return;
      add(m[1]);add(m[3]);messages.push(m);
    }
    if (!actors.size || actors.size > 7 || messages.length > 32) return;
    const h = 104+messages.length*64;
    const root = canvas(actors.size*209-19,h,lines.join("　"));
    for (const {x,title} of actors.values()) {
      box(root,x,43,title);
      root.append(svg("line",{x1:x,x2:x,y1:77,y2:h,class:"edge","stroke-dasharray":"5 6"}));
    }
    messages.forEach(([_,a,style,b,text],index) => {
      const left = actors.get(a).x, right = actors.get(b).x, y = index*64+135;
      arrow(root,"M"+left+" "+y+" H"+right,right,y,right>left?0:180,style.startsWith("--"),true);
      const rows = text.match(/.{1,14}/gu);
      rows.forEach((s,i)=>root.append(label((left+right)/2,y-13-(rows.length-1-i)*16,s,{class:"edge-label"})));
    });
    return root;
  }
  function pie(lines,title) {
    const entries = lines.map(s=>/^"([^"]{1,22})"\s*:\s*(\d+(?:\.\d+)?)$/.exec(s));
    if (!entries.length || entries.length > 12 || entries.some(v=>!v)) return;
    const total = entries.reduce((a,v)=>a+Number(v[2]),0);
    if (!Number.isFinite(total) || total <= 0) return;
    const shades = ["#198464","#4679c6","#e3a647","#9666ad","#cb6274","#55b1ab","#758434","#ad5f2b","#856dda","#ba9d6a","#396990","#72ab67"];
    const h = Math.max(235,entries.length*26+52), y = h/2+12;
    const root = canvas(550,h,lines.join("　"));
    if (title) root.append(label(275,14,title));
    let offset = 0;
    entries.forEach(([_,name,value],i) => {
      const length = Number(value)/total*100;
      const segment = svg("circle",{cx:111,cy:y,r:68,"stroke-width":45,fill:"none",stroke:shades[i],
        pathLength:100,"stroke-dasharray":length+" 100","stroke-dashoffset":-offset,
        transform:"rotate(-90 111 "+y+")","stroke-linecap":"butt"});
      segment.append(svg("title",{},name+"　"+value));
      const row = y+(i-(entries.length-1)/2)*26;
      root.append(segment,svg("circle",{cx:232,cy:row,r:5,fill:shades[i]}),
        label(247,row,name+"　"+value+"（"+length.toFixed(1)+"%）",{"text-anchor":"start"}));
      offset += length;
    });
    return root;
  }
  function draw(code) {
    if (!code || code.length > 5000) return;
    try {
      const lines = code.split(/[;\n]/).map(s=>s.trim()).filter(s=>s && !s.startsWith("%%"));
      const header = lines.shift();
      if (header === "sequenceDiagram") return sequence(lines);
      const f = /^(?:flowchart|graph)\s+(TD|TB|LR|BT|RL)$/.exec(header);
      if (f) return flow(lines,f[1]);
      const p = /^pie(?:\s+showData)?(?:\s+title\s+(.+))?$/.exec(header);
      if (p) return pie(lines,p[1]);
    } catch { /* Unsupported syntax remains copyable as a fenced code block. */ }
  }
  return {draw};
})();
