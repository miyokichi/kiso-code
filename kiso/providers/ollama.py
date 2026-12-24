from __future__ import annotations

from ..types import Reply, Usage
from .http import ProviderError, parse_call
from .openai import OpenAI, function


class Ollama(OpenAI):
    ndjson = True

    def payload(self, request):
        r = self.route
        ms = [{"role": "system", "content": request.system}] if request.system else []
        for m in request.messages:
            item = {"role": m.role, "content": ("Error: " if m.error else "") + m.text}
            if m.role == "tool":
                item["tool_name"] = m.name
            if m.calls:
                item["tool_calls"] = [
                    {"type": "function", "function": {"name": c.name, "arguments": c.arguments}}
                    for c in m.calls
                ]
            if m.media:
                item["images"] = [x.data for x in m.media if x.mime.startswith("image/")]
            ms.append(item)
        opts = dict(r.options.get("options", {}))
        limit = opts.get("num_predict")
        opts["num_predict"] = (
            min(request.max_tokens, limit)
            if type(limit) is int and limit > 0
            else request.max_tokens
        )
        if "contextWindow" in r.options:
            opts.setdefault("num_ctx", r.window)
        body = {"model": r.model, "stream": r.stream, "messages": ms, "options": opts}
        if request.tools:
            body["tools"] = [{"type": "function", "function": function(t)} for t in request.tools]
        if request.effort:
            body["think"] = request.effort if "gpt-oss" in r.model else True
        elif "think" in r.options:
            body["think"] = r.options["think"]
        return r.base + "/api/chat", self.auth(), body

    def decode(self, events, delta):
        reply = Reply()
        done = False
        for e in events:
            m = e.get("message", {})
            text = m.get("content", "")
            if text:
                delta(text)
                reply.text += text
            for call in m.get("tool_calls") or []:
                f = call["function"]
                reply.calls.append(parse_call(f["name"], f.get("arguments"), call.get("id")))
            if e.get("done"):
                reply.usage = Usage(e.get("prompt_eval_count", 0), e.get("eval_count", 0))
                reply.stop = e.get("done_reason", "stop")
                done = True
        if not done:
            raise ProviderError("Ollama stream ended before done", transient=True)
        return reply
