// A bounded TeX subset rendered by the browser's native MathML engine.
// Unknown constructs stay as source so they cannot silently change the equation.
const equations = (() => {
  const symbols = new Map(Object.entries({
    alpha:"α",beta:"β",gamma:"γ",delta:"δ",epsilon:"ϵ",varepsilon:"ε",zeta:"ζ",eta:"η",
    theta:"θ",iota:"ι",kappa:"κ",lambda:"λ",mu:"μ",nu:"ν",xi:"ξ",pi:"π",rho:"ρ",sigma:"σ",
    tau:"τ",upsilon:"υ",phi:"ϕ",varphi:"φ",chi:"χ",psi:"ψ",omega:"ω",Gamma:"Γ",Delta:"Δ",
    Theta:"Θ",Lambda:"Λ",Xi:"Ξ",Pi:"Π",Sigma:"Σ",Phi:"Φ",Psi:"Ψ",Omega:"Ω",
    times:"×",div:"÷",cdot:"⋅",pm:"±",mp:"∓",le:"≤",leq:"≤",ge:"≥",geq:"≥",ne:"≠",neq:"≠",
    approx:"≈",equiv:"≡",infty:"∞",partial:"∂",nabla:"∇",forall:"∀",exists:"∃",in:"∈",
    notin:"∉",subset:"⊂",subseteq:"⊆",cap:"∩",cup:"∪",to:"→",rightarrow:"→",Rightarrow:"⇒",
    leftarrow:"←",leftrightarrow:"↔",ldots:"…",dots:"…",cdots:"⋯",sum:"∑",prod:"∏",int:"∫",
    sin:"sin",cos:"cos",tan:"tan",log:"log",ln:"ln",exp:"exp",lim:"lim",max:"max",min:"min",
    "%":"%","{":"{","}":"}","$":"$","_":"_",",":" ",";":" ",quad:" ",qquad:"  "," ":" "
  }));
  function part(name, ...children) {
    const node = document.createElementNS("http://www.w3.org/1998/Math/MathML",name);
    node.append(...children);
    return node;
  }
  function draw(text, display) {
    if (!text || text.length > 4000) return;
    const list = text.match(/\\[a-zA-Z]+|\\.|[0-9]+(?:\.[0-9]+)?|./gsu) || [];
    if (list.length > 900) return;
    let i = 0;
    const fail = () => { throw Error("unsupported expression"); };
    function skip() { while (i < list.length && /^\s$/.test(list[i])) i++; }
    function atom(depth) {
      if (depth > 28) fail();
      skip();
      const value = list[i++];
      if (!value || ["}","_","^","\\"].includes(value)) fail();
      if (value === "{") {
        const group = sequence(depth+1);
        if (list[i++] !== "}") fail();
        return group;
      }
      if (value.startsWith("\\")) {
        const key = value.slice(1);
        if (["frac","dfrac","tfrac"].includes(key)) return part("mfrac",atom(depth+1),atom(depth+1));
        if (key === "sqrt") {
          skip();
          if (list[i] === "[") {
            i++;
            const degree = atom(depth+1);
            if (list[i++] !== "]") fail();
            return part("mroot",atom(depth+1),degree);
          }
          return part("msqrt",atom(depth+1));
        }
        if (["overline","bar","hat","vec"].includes(key)) {
          return part("mover",atom(depth+1),part("mo",key === "hat" ? "^" : key === "vec" ? "→" : "¯"));
        }
        if (key === "left" || key === "right") return atom(depth+1);
        if (["text","mathrm","operatorname","mathbf"].includes(key)) {
          skip();
          if (list[i++] !== "{") fail();
          let plain = "";
          while (i < list.length && list[i] !== "}") {
            if (list[i] === "{" || list[i].startsWith("\\")) fail();
            plain += list[i++];
          }
          if (list[i++] !== "}") fail();
          const label = part(key === "text" ? "mtext" : "mi",plain);
          label.setAttribute("mathvariant", key === "mathbf" ? "bold" : "normal");
          return label;
        }
        if (!symbols.has(key)) fail();
        const s = symbols.get(key);
        return part(/^\s/.test(s) ? "mtext" : /^\p{L}/u.test(s) ? "mi" : "mo",s);
      }
      if (value === "&" || value === "$") fail();
      return part(/^\d/.test(value) ? "mn" : /\p{L}/u.test(value) ? "mi" : "mo",value === "-" ? "−" : value);
    }
    function sequence(depth) {
      const row = part("mrow");
      skip();
      while (i < list.length && list[i] !== "}") {
        const base = atom(depth);
        let sup, sub;
        skip();
        while (list[i] === "^" || list[i] === "_") {
          const up = list[i++] === "^";
          if (up ? sup : sub) fail();
          if (up) sup = atom(depth+1); else sub = atom(depth+1);
          skip();
        }
        const limits = display && ["∑","∏","lim"].includes(base.textContent);
        if (sup && sub) row.append(part(limits ? "munderover" : "msubsup",base,sub,sup));
        else if (sup) row.append(part(limits ? "mover" : "msup",base,sup));
        else if (sub) row.append(part(limits ? "munder" : "msub",base,sub));
        else row.append(base);
      }
      return row;
    }
    try {
      const result = part("math",sequence(0));
      if (i !== list.length) return;
      result.setAttribute("display",display ? "block" : "inline");
      result.setAttribute("aria-label",text);
      result.setAttribute("title",text);
      return result;
    } catch { return; }
  }
  return {draw};
})();
