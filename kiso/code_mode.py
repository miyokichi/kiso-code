"""Optional Node.js code tool. Every nested action returns to the Python tool gate."""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time

from .jobs import _sandbox, terminate
from .types import Call, Output
from .util import KisoError, clip, dumps, uid

_DRIVER = r"""
'use strict';
const vm=require('node:vm'), readline=require('node:readline');
const input=readline.createInterface({input:process.stdin,terminal:false,crlfDelay:Infinity});
let seq=0;const pending=new Map();
const send=obj=>process.stdout.write(JSON.stringify(obj)+'\n');
function bridge(name,args={}){
  return new Promise((resolve,reject)=>{
    const id=++seq;pending.set(id,{resolve,reject});send({id,name,args});
  })
}
const bootstrap=`
const log=(...args)=>print(args.map(v=>typeof v==='string'?v:JSON.stringify(v)).join(' '));
const console=Object.freeze({log,info:log,warn:log,error:log});
const tool=async(name,args)=>await bridge(name,args);
const tools=new Proxy(Object.create(null),{get:(_,name)=>args=>tool(name,args)});
const read=async(file_path,opts={})=>await tools.Read({file_path,...opts});
const write=async(file_path,content)=>await tools.Write({file_path,content});
const edit=async(file_path,old_string,new_string,replace_all=false)=>
  await tools.Edit({file_path,old_string,new_string,replace_all});
const glob=async(pattern,path='.')=>await tools.Glob({pattern,path});
const grep=async(pattern,opts={})=>await tools.Grep({pattern,...opts});
const agent=async(prompt,opts={})=>{
  const value=await tools.Agent({prompt,description:opts.label||'Workflow step',
             subagent_type:opts.agent||'general-purpose',model:opts.model,schema:opts.schema});
  if(opts.schema)return JSON.parse(value);return value;
};
const parallel=async(items)=>await Promise.all(items.map(x=>typeof x==='function'?x():x));
const pipeline=async(items,...steps)=>{let v=items;for(const fn of steps)v=await Promise.all(v.map(fn));return v};
const phase=name=>log('Phase',name);
const $=(strings,...values)=>{
    const command=typeof strings==='string'?strings:strings.reduce((s,x,i)=>s+x+(i<values.length?String(values[i]):''),'');
    const exec=tools.Bash({command});
    exec.text=async()=>String(await exec).replace(/^Exit code [0-9]+\\\\n/,'');
    exec.nothrow=async()=>{try{return await exec}catch(e){return String(e)}};return exec;
};
`;
async function run(msg){
  let logs=[],length=0;
  const print=s=>{if(length<32000){s=String(s).slice(0,32000);logs.push(s);length+=s.length}};
  const context=vm.createContext({bridge,print,state:msg.state,args:msg.args},
               {codeGeneration:{strings:false,wasm:false}});
  const code=msg.code.replace(/^\s*export\s+const\s+meta\s*=/,'const meta =');
  const script=new vm.Script(bootstrap+'\n(async()=>{\n'+code+'\n})()');
  const result=await script.runInContext(context,{timeout:msg.timeout});
  send({done:true,result,logs,state:context.state});
}
input.on('line',line=>{
  const msg=JSON.parse(line);
  if(msg.start)run(msg).catch(e=>send({done:true,error:String(e)}));
  else{
    const entry=pending.get(msg.id);if(!entry)return;
    pending.delete(msg.id);
    if(msg.error)entry.reject(new Error(msg.text));else entry.resolve(msg.text);
  }
});
"""


class CodeMode:
    def __init__(self, a):
        self.a = a
        self.state = {}
        self.lock = threading.Lock()

    def run(self, code, timeout=120000, args=None):
        if not self.lock.acquire(blocking=False):
            raise KisoError("Nested REPL invocations are not allowed")
        try:
            return self._run(code, min(max(timeout, 100), 600000), args)
        finally:
            self.lock.release()

    def _run(self, code, timeout, args):
        a = self.a
        node = shutil.which("node")
        if not node:
            raise KisoError("Code mode requires Node.js 22.13+ with --permission")
        cmd = [
            node,
            "--permission",
            "--disable-proto=throw",
            "--max-old-space-size=96",
            "-e",
            _DRIVER,
        ]
        sandbox = a.config.data.get("sandbox", {})
        if sandbox.get("enabled"):
            cmd = _sandbox(cmd, a.policy, sandbox)
        # Intentionally omit all user-defined environment variables and Node startup options.
        proc = subprocess.Popen(
            cmd,
            cwd=a.policy.cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={"PATH": os.defpath},
            start_new_session=True,
        )
        messages = queue.Queue(maxsize=128)
        done = threading.Event()

        def drain():
            try:
                while not done.is_set():
                    raw = proc.stdout.readline(1_000_001)
                    if done.is_set():
                        break
                    messages.put(raw, timeout=1)
                    if not raw or len(raw) > 1_000_000:
                        break
            except (OSError, ValueError, queue.Full):
                pass

        def send(item):
            proc.stdin.write((dumps(item) + "\n").encode())
            proc.stdin.flush()

        thread = threading.Thread(target=drain, daemon=True)
        thread.start()
        try:
            start = time.monotonic()
            send(
                {
                    "start": True,
                    "code": code,
                    "timeout": timeout,
                    "state": self.state,
                    "args": args or {},
                }
            )
            n = 0
            while True:
                a.check_cancelled()
                if time.monotonic() - start > timeout / 1000:
                    raise KisoError("JavaScript time limit reached")
                try:
                    raw = messages.get(timeout=0.1)
                except queue.Empty:
                    continue
                if not raw:
                    raise KisoError("Node.js exited early. Use version 22.13 or later.")
                if len(raw) > 1_000_000:
                    raise KisoError("JavaScript response too large")
                try:
                    msg = json.loads(raw)
                except ValueError as e:
                    raise KisoError(clip(raw.decode(errors="replace"), 500)) from e
                if msg.get("done"):
                    if msg.get("error"):
                        raise KisoError(msg["error"])
                    state = msg.get("state", {})
                    if not isinstance(state, dict) or len(dumps(state)) > 256000:
                        raise KisoError("state must be a small JSON object")
                    self.state = state
                    text = "\n".join(msg.get("logs", []))
                    if "result" in msg:
                        value = msg["result"]
                        text += "\n" + (value if isinstance(value, str) else dumps(value, True))
                    return Output(clip(text.strip()) or "(no output)", details={"nested_calls": n})
                n += 1
                if n > 100 or msg.get("name") in {"Workflow", "REPL", "EndConversation"}:
                    raise KisoError("Invalid nested tool or too many calls")
                name = msg["name"]
                data = msg.get("args", {})
                if not isinstance(name, str) or not isinstance(data, dict):
                    raise KisoError("Expected a tool name and JSON arguments")
                call = Call(name, data, id="repl_" + uid())
                result = a.runner.call(call)
                send({"id": msg["id"], "text": result.text, "error": result.error})
        finally:
            done.set()
            terminate(proc, force=True)
            proc.wait()
            thread.join(1)
            proc.stdin.close()
            proc.stdout.close()
