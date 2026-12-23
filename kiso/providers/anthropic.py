from __future__ import annotations

from ..types import Reply, Usage
from .http import HTTPProvider, ProviderError, parse_call


def messages(items, model):
    output = []
    for msg in items:
        role = "assistant" if msg.role == "assistant" else "user"
        parts = msg.public()["content"]
        # Preserve only signed blocks issued by the same model.
        if msg.native.get("model") == model and "anthropic" in msg.native:
            parts = msg.native["anthropic"]
        if not parts:
            parts = [{"type": "text", "text": "(empty)"}]
        if output and role == output[-1]["role"]:
            output[-1]["content"].extend(parts)
        else:
            output.append({"role": role, "content": list(parts)})
    return output


class Anthropic(HTTPProvider):
    def auth(self):
        r = self.route
        headers = {"anthropic-version": r.options.get("version", "2023-06-01")}
        if r.key:
            if r.key_helper and r.options.get("dualAuth"):
                headers["Authorization"] = "Bearer " + r.key
                headers["x-api-key"] = r.key
            elif r.options.get("bearer"):
                headers["Authorization"] = "Bearer " + r.key
            else:
                headers["x-api-key"] = r.key
        if r.options.get("betas"):
            headers["anthropic-beta"] = ",".join(r.options["betas"])
        return headers

    def payload(self, request):
        r = self.route
        headers = self.auth()
        body = {
            "model": r.model,
            "messages": messages(request.messages, r.native_scope),
            "max_tokens": request.max_tokens,
            "stream": r.stream,
        }
        if request.system:
            body["system"] = [{"type": "text", "text": request.system}]
            if r.options.get("cache", True):
                body["system"][0]["cache_control"] = {"type": "ephemeral"}
        if request.tools:
            body["tools"] = [t.public() for t in request.tools]
        if request.effort:
            body["output_config"] = {"effort": request.effort}
        if r.options.get("thinking"):
            body["thinking"] = r.options["thinking"]
        if r.options.get("fast"):
            body["speed"] = "fast"
        return r.base + ("/messages" if r.base.endswith("/v1") else "/v1/messages"), headers, body

    def decode(self, events, delta):
        reply, usage, blocks, raw_args = Reply(), {}, {}, {}
        done = False
        for e in events:
            kind = e.get("type")
            if kind == "message_start":
                usage.update(e["message"].get("usage", {}))
            elif kind == "content_block_start":
                b = blocks[e["index"]] = e["content_block"]
                if b["type"] == "text" and b.get("text"):
                    delta(b.get("text", ""))
            elif kind == "content_block_delta":
                i, obj = e["index"], e["delta"]
                b = blocks[i]
                key = obj["type"]
                if key == "text_delta":
                    delta(obj["text"])
                    b["text"] = b.get("text", "") + obj["text"]
                elif key == "input_json_delta":
                    raw_args[i] = raw_args.get(i, "") + obj["partial_json"]
                elif key in ("thinking_delta", "signature_delta"):
                    k = key.split("_")[0]
                    b[k] = b.get(k, "") + obj[k]
            elif kind == "message_delta":
                reply.stop = e["delta"].get("stop_reason") or reply.stop
                usage.update(e.get("usage", {}))
            elif kind == "message_stop":
                done = True
            elif kind == "message" or "content" in e:
                reply.stop = e.get("stop_reason") or reply.stop
                usage.update(e.get("usage", {}))
                blocks = dict(enumerate(e["content"]))
                for b in blocks.values():
                    if b["type"] == "text":
                        delta(b["text"])
                done = True
        if not done:
            raise ProviderError("Anthropic stream ended before message_stop", transient=True)
        native = []
        for i, b in sorted(blocks.items()):
            kind = b["type"]
            if kind == "text":
                reply.text += b["text"]
            elif kind == "tool_use":
                call = parse_call(b["name"], raw_args.get(i, b.get("input", {})), b.get("id"))
                b["input"] = call.arguments
                reply.calls.append(call)
            if kind in ("text", "thinking", "redacted_thinking", "tool_use"):
                native.append(b)
        if any(b["type"] in ("thinking", "redacted_thinking") for b in native):
            reply.native = {"anthropic": native, "model": self.route.native_scope}
        reply.usage = Usage(
            **{
                k: usage.get(k, 0) or 0
                for k in (
                    "input_tokens",
                    "output_tokens",
                    "cache_read_input_tokens",
                    "cache_creation_input_tokens",
                )
            }
        )
        return reply
