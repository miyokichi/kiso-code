const path = args.text || "src/greeting.py"
const source = await read(path)
const uses = await grep("greeting", {output_mode: "content", type: "py"})
return {path, source, uses}
