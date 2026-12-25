// Runs in a dedicated worker. Only tokens are passed to the DOM renderer.
// Keep TeX delimiters intact before Markdown consumes backslashes and underscores.
const lexer = new marked.Marked({
  gfm: true,
  breaks: true,
  extensions: [
    {
      name: "equation", level: "block",
      start(source) { return source.search(/(?:^|\n)(?:\$\$|\\\[)/); },
      tokenizer(source) {
        const match = /^(?:\$\$([\s\S]{1,4000}?)\$\$|\\\[([\s\S]{1,4000}?)\\\])[ \t]*(?:\n|$)/.exec(source);
        if (match) return {type:"equation", raw:match[0], text:(match[1] || match[2]).trim()};
      }
    },
    {
      name: "math", level: "inline",
      start(source) { return source.search(/\$|\\\(/); },
      tokenizer(source) {
        const match = /^(?:\\\((.{1,2000}?)\\\)|\$(?![\s$])([^$\n]{1,2000}?)\$(?![\d$]))/.exec(source);
        if (match && !/\s$/.test(match[2] || "")) return {type:"math", raw:match[0], text:match[1] || match[2]};
      }
    }
  ]
});
self.onmessage = ({data}) => {
  try {
    // GFM pads sparse rows to the header's width before walkTokens. Bound the
    // number of potential cells in each paragraph before allocating them.
    if (data.length > 150000 || (data.match(/\|/g) || []).length > 20000)
      throw Error("large document");
    let width = 0, cells = 0;
    for (const line of data.split(/\r\n?|\n/)) {
      if (!line.trim()) width = 0;
      else if (line.includes("-") && line.includes("|") && /^[\s:|>+-]+$/.test(line))
        width = Math.max(width, line.split("|").length);
      if (width > 130 || (cells += width) > 30000) throw Error("large table");
    }
    let count = 0;
    const tokens = lexer.lexer(data);
    lexer.walkTokens(tokens, () => {
      if (++count > 36000) throw Error("large document");
    });
    postMessage(tokens);
  } catch {
    postMessage(null);
  }
};
