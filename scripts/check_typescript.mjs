// Optional interoperability check. No native Claude binary or model API is used.
import assert from "node:assert/strict";
import { mkdtemp, mkdir, rm, writeFile, readFile, stat } from "node:fs/promises";
import { PassThrough } from "node:stream";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
const [path, modules = "."] = process.argv.slice(2);
if (!path) throw Error("Specify the built kiso.pyz and optionally an npm project directory");
const require = createRequire(join(resolve(modules), "package.json"));
const sdk = await import(pathToFileURL(require.resolve("@anthropic-ai/claude-agent-sdk")));
const root = await mkdtemp(join(tmpdir(), "kiso-typescript-"));
const project = join(root, "project");
const env = {
  HOME: root,
  PATH: process.env.PATH,
  LANG: "C.UTF-8",
  KISO_HOME: join(root, "state"),
  DISABLE_TELEMETRY: "1",
  CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
};
function options(extra = {}) {
  return {
    pathToClaudeCodeExecutable: resolve(path),
    cwd: project,
    env,
    settingSources: [],
    persistSession: false,
    includePartialMessages: true,
    extraArgs: { bare: null, demo: null },
    stderr: (line) => console.error("CLI>", line.trimEnd().slice(-400)),
    ...extra,
  };
}

async function smoke() {
  const q = sdk.query({ prompt: "list", options: options() });
  const items = [];
  try {
    for await (const item of q) items.push(item);
  } finally {
    q.close();
  }
  const last = items.at(-1);
  assert.equal(last.type, "result");
  assert.equal(last.is_error, false);
  assert.match(last.result, /example\.txt/);
  assert.equal(last.num_turns, 2);
  assert.ok(items.some((x) => x.type === "stream_event"));
  console.log("Single query, stream and tool loop OK");
}

async function streaming(opts, check) {
  const input = new PassThrough({ objectMode: true });
  const q = sdk.query({ prompt: input, options: options(opts) });
  const iterator = q[Symbol.asyncIterator]();
  async function turn(content) {
    input.write({
      type: "user",
      message: { role: "user", content },
      parent_tool_use_id: null,
      session_id: "",
    });
    const items = [];
    for (;;) {
      const { value, done } = await iterator.next();
      assert.equal(done, false);
      items.push(value);
      if (value.type === "result") return items;
    }
  }
  try {
    await check(q, turn);
  } finally {
    input.end();
    q.close();
  }
}

async function conversation() {
  await streaming({}, async (q, turn) => {
    const boot = await q.initializationResult();
    assert.ok(Array.isArray(boot.commands));
    assert.ok((await q.supportedModels()).length > 0);
    const one = await turn("first");
    await q.setPermissionMode("plan");
    await q.setModel("demo:second");
    const two = await turn("second");
    assert.equal(one.at(-1).session_id, two.at(-1).session_id);
    const usage = await q.getContextUsage();
    assert.equal(usage.model, "demo:second");
    assert.ok(usage.totalTokens > 0);
    await q.setModel(undefined);
    assert.equal((await q.getContextUsage()).model, "demo:demo");
    const short = await q.readFile("example.txt", { maxBytes: 2 });
    assert.equal(short.contents, "te");
    assert.equal(short.truncated, true);
    assert.equal(short.lossy, false);
    const content = await q.readFile("example.txt", { encoding: "base64" });
    assert.equal(content.contents, Buffer.from("test").toString("base64"));
    assert.equal(await q.readFile("../state/settings.json"), null);
    console.log("Session, initialization, permission mode, model switch and reset OK");
  });
}

async function permissions() {
  const script = join(root, "actions.jsonl");
  const task = {
    calls: [
      {
        name: "Edit",
        arguments: { file_path: "example.txt", old_string: "test", new_string: "changed" },
      },
    ],
  };
  await writeFile(script, JSON.stringify([task, "done"]));
  const file = join(project, "example.txt");
  const asked = [];
  const use = { bare: null, script, "replay-user-messages": null };
  await streaming(
    {
      extraArgs: use,
      enableFileCheckpointing: true,
      canUseTool: async (name, input) => {
        asked.push(name);
        return { behavior: "allow", updatedInput: input };
      },
    },
    async (q, turn) => {
      await q.initializationResult();
      await q.seedReadState(file, Math.floor((await stat(file)).mtimeMs));
      const result = await turn("edit");
      assert.deepEqual(asked, ["Edit"]);
      assert.equal(await readFile(file, "utf8"), "changed");
      const message = result.find((item) => item.type === "user");
      const dry = await q.rewindFiles(message.uuid, { dryRun: true });
      assert.equal(dry.canRewind, true);
      assert.deepEqual(dry.filesChanged, [file]);
      assert.equal(await readFile(file, "utf8"), "changed");
      const rewind = await q.rewindFiles(message.uuid);
      assert.equal(rewind.canRewind, true);
      assert.equal(await readFile(file, "utf8"), "test");
      console.log("File viewer, edit approval, rewind preview and restore OK");
    },
  );
  const seen = [];
  const deny = async (evt) => {
    seen.push(evt.tool_name);
    return {
      hookSpecificOutput: {
        hookEventName: "PreToolUse",
        permissionDecision: "deny",
        permissionDecisionReason: "test policy",
      },
    };
  };
  await streaming(
    {
      extraArgs: use,
      allowedTools: ["Edit"],
      hooks: { PreToolUse: [{ matcher: "^Edit$", hooks: [deny] }] },
    },
    async (q, turn) => {
      await q.initializationResult();
      await q.seedReadState(file, Math.floor((await stat(file)).mtimeMs));
      const events = await turn("denied edit");
      assert.deepEqual(seen, ["Edit"]);
      assert.equal(await readFile(file, "utf8"), "test");
      assert.ok(events.at(-1).permission_denials.length);
      console.log("PreToolUse denied a file edit OK");
    },
  );
}

async function plugins() {
  const folder = join(root, "extension");
  const skill = join(folder, "skills", "inspect");
  await mkdir(skill, { recursive: true });
  await writeFile(
    join(folder, "plugin.json"),
    JSON.stringify({ name: "fixture", version: "1.0.0" }),
  );
  await writeFile(
    join(skill, "SKILL.md"),
    "---\ndescription: Inspect tool\n---\nInspect the project.",
  );
  await streaming({}, async (q) => {
    await q.initializationResult();
    const result = await q.reloadPlugins({ addPlugins: [{ type: "local", path: folder }] });
    assert.equal(result.plugins[0].name, "fixture");
    const skills = await q.reloadSkills();
    assert.ok(skills.skills.some((s) => s.name === "fixture:inspect"));
    assert.ok((await q.reloadOutputStyles()).available_output_styles.length > 0);
    console.log("Plugin, skill and style reload OK");
  });
}

async function launchConfig() {
  const folder = join(root, "extension");
  const hidden = { mcpServers: { omitted: { command: "not-a-real-program" } } };
  await writeFile(join(folder, ".mcp.json"), JSON.stringify(hidden));
  await streaming(
    {
      settingsDelivery: "initialize",
      settings: { permissions: { deny: ["Read(example.txt)"] } },
      plugins: [{ type: "local", path: folder, skipMcpDiscovery: true }],
      pluginDelivery: "initialize",
      mcpServers: {
        local: {
          command: resolve(path),
          args: ["mcp", "serve", "--cwd", project, "--tools", "Read"],
        },
      },
      mcpServersDelivery: "initialize",
    },
    async (q, turn) => {
      const boot = await q.initializationResult();
      assert.equal(boot.settings_applied, true);
      assert.equal(boot.plugins_applied, true);
      assert.equal(boot.mcp_servers_applied, true);
      assert.ok(boot.commands.some((c) => c.name === "fixture:inspect"));
      assert.equal(await q.readFile("example.txt"), null);
      const servers = await q.mcpServerStatus();
      assert.deepEqual(
        servers.map((s) => s.name),
        ["local"],
      );
      assert.equal(servers[0].status, "connected");
      assert.deepEqual(
        servers[0].tools.map((t) => t.name),
        ["Read"],
      );
      assert.deepEqual((await q.setMcpServers({})).removed, []);
      assert.equal((await q.mcpServerStatus())[0].name, "local");
      assert.equal((await turn("hello")).at(-1).is_error, false);
      console.log("Settings, plugin, stdio MCP on stdin and scoped discovery OK");
    },
  );
}

async function mcp() {
  const z = require("zod");
  const seen = [];
  const math = sdk.createSdkMcpServer({
    name: "math",
    tools: [
      sdk.tool("add", "Add", { x: z.number(), y: z.number() }, async (input) => {
        seen.push(input);
        return { content: [{ type: "text", text: String(input.x + input.y) }] };
      }),
    ],
  });
  const script = join(root, "mcp.jsonl");
  await writeFile(
    script,
    JSON.stringify([{ calls: [{ name: "mcp__math__add", arguments: { x: 4, y: 3 } }] }, "done"]),
  );
  await streaming(
    {
      extraArgs: { script, bare: null },
      mcpServers: { math },
      allowedTools: ["mcp__math__add"],
    },
    async (q, turn) => {
      await q.initializationResult();
      assert.equal((await q.mcpServerStatus())[0].status, "connected");
      await q.toggleMcpServer("math", false);
      assert.equal((await q.mcpServerStatus())[0].status, "disabled");
      await q.reconnectMcpServer("math");
      const events = await turn("compute");
      assert.deepEqual(seen, [{ x: 4, y: 3 }]);
      assert.ok(
        events.some(
          (x) =>
            x.type === "user" &&
            x.message.content.some((b) => b.type === "tool_result" && b.content === "7"),
        ),
      );
      const dropped = await q.setMcpServers({});
      assert.deepEqual(dropped.removed, ["math"]);
      assert.deepEqual(await q.mcpServerStatus(), []);
      const again = sdk.createSdkMcpServer({ name: "newone", tools: [] });
      const update = await q.setMcpServers({ newone: again });
      assert.deepEqual(update.errors, {});
      assert.deepEqual(update.added, ["newone"]);
      assert.equal((await q.mcpServerStatus())[0].status, "connected");
      console.log("SDK MCP, disable, reconnect, tool result and server replacement OK");
    },
  );
}

async function structured() {
  const script = join(root, "schema.jsonl");
  await writeFile(script, JSON.stringify(["not JSON", JSON.stringify({ count: 2 })]));
  const format = {
    type: "json_schema",
    schema: { type: "object", properties: { count: { type: "integer" } }, required: ["count"] },
  };
  await streaming({ extraArgs: { bare: null, script }, outputFormat: format }, async (q, turn) => {
    await q.initializationResult();
    const result = (await turn("count")).at(-1);
    assert.deepEqual(result.structured_output, { count: 2 });
    assert.equal(result.num_turns, 2);
    console.log("Structured output with schema correction OK");
  });
}

try {
  await mkdir(project);
  await writeFile(join(project, "example.txt"), "test");
  await smoke();
  await conversation();
  await permissions();
  await plugins();
  await launchConfig();
  await mcp();
  await structured();
} catch (error) {
  console.error(String(error).slice(-700));
  process.exitCode = 1;
} finally {
  await rm(root, { recursive: true, force: true });
}
