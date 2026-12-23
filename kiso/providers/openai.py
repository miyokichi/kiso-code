"""OpenAI Chat Completions, OpenAI-compatible gateways and Responses."""

from __future__ import annotations

from ..types import Reply, Usage
from ..util import dumps
from .http import HTTPProvider, ProviderError, parse_call


def media_parts(items, responses=False):
    out = []
    for m in items:
        url = f"data:{m.mime};base64,{m.data}"
        if m.mime == "application/pdf":
            data = {"filename": "attachment.pdf", "file_data": url}
            out.append(
                {"type": "input_file", **data} if responses else {"type": "file", "file": data}
            )
        elif responses:
            out.append({"type": "input_image", "image_url": url})
        else:
            out.append({"type": "image_url", "image_url": {"url": url}})
    return out


def function(tool):
    return {"name": tool.name, "description": tool.description, "parameters": tool.schema}


def normalize_usage(u):
    inp = u.get("input_tokens", u.get("prompt_tokens", 0)) or 0
    out = u.get("output_tokens", u.get("completion_tokens", 0)) or 0
    detail = u.get("input_tokens_details") or u.get("prompt_tokens_details") or {}
    cached = detail.get("cached_tokens", 0) or 0
    return Usage(max(0, inp - cached), out, cached)


def chat_messages(req, model):
    messages = []
    if req.system:
        messages.append({"role": "system", "content": req.system})
    pending = []

    def flush():
        if pending:
            messages.append({"role": "user", "content": pending.copy()})
            pending.clear()

    for msg in req.messages:
        item = {"role": msg.role, "content": msg.text}
        if msg.role != "tool":
            flush()
        if msg.calls:
            item["tool_calls"] = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.name, "arguments": dumps(c.arguments)},
                }
                for c in msg.calls
            ]
            if msg.native.get("model") == model and "reasoning_content" in msg.native:
                item["reasoning_content"] = msg.native["reasoning_content"]
        if msg.role == "tool":
            item["tool_call_id"] = msg.call_id
            if msg.error:
                item["content"] = "Error: " + msg.text
            if msg.media:
                pending.append(
                    {"type": "text", "text": f"Attachments from {msg.name} ({msg.call_id})"}
                )
                pending.extend(media_parts(msg.media))
        elif msg.media:
            item["content"] = [{"type": "text", "text": msg.text}, *media_parts(msg.media)]
        messages.append(item)
    flush()
    return messages


class OpenAI(HTTPProvider):
    def auth(self):
        return {"Authorization": f"Bearer {self.route.key}"} if self.route.key else {}

    def payload(self, request):
        r = self.route
        modern = r.model.startswith(("gpt-5", "o1", "o3", "o4"))
        limit = r.options.get("maxTokensField", "max_completion_tokens" if modern else "max_tokens")
        body = {
            "model": r.model,
            "messages": chat_messages(request, r.native_scope),
            "stream": r.stream,
            limit: request.max_tokens,
        }
        if request.tools:
            body["tools"] = [{"type": "function", "function": function(t)} for t in request.tools]
        if r.stream and r.options.get("streamUsage", True):
            body["stream_options"] = {"include_usage": True}
        if request.effort:
            body["reasoning_effort"] = request.effort
        return r.base + "/chat/completions", self.auth(), body

    def decode(self, events, delta):
        reply, calls, done, reasoning = Reply(), {}, False, ""
        for event in events:
            if event.get("_done"):
                done = True
            if event.get("usage"):
                reply.usage = normalize_usage(event["usage"])
            for choice in (event.get("choices") or [])[:1]:
                obj = choice.get("message") or choice.get("delta") or {}
                if choice.get("finish_reason"):
                    reply.stop = choice["finish_reason"]
                    done = True
                if choice.get("message"):
                    done = True
                if obj.get("refusal"):
                    raise ProviderError("Provider declined the request")
                if obj.get("content"):
                    text = obj["content"]
                    if isinstance(text, list):
                        text = "".join(b.get("text", "") for b in text)
                    reply.text += text
                    delta(text)
                reasoning += obj.get("reasoning_content") or ""
                for i, data in enumerate(obj.get("tool_calls") or []):
                    slot = calls.setdefault(
                        data.get("index", i), {"name": "", "args": "", "id": ""}
                    )
                    if data.get("id"):
                        slot["id"] = data["id"]
                    fn = data.get("function") or {}
                    slot["name"] += fn.get("name") or ""
                    args = fn.get("arguments")
                    if isinstance(args, dict):
                        slot["args"] = dumps(args)
                    elif args:
                        slot["args"] += args
        if not done:
            raise ProviderError("Chat stream ended before finish_reason", transient=True)
        if reasoning and self.route.options.get("replayReasoning", True):
            reply.native = {"model": self.route.native_scope, "reasoning_content": reasoning}
        reply.calls = [parse_call(v["name"], v["args"], v["id"]) for _, v in sorted(calls.items())]
        return reply


class Responses(OpenAI):
    def payload(self, request):
        r = self.route
        items = []
        for msg in request.messages:
            if msg.role == "tool":
                value = ("Error: " if msg.error else "") + msg.text
                if msg.media:
                    value = [{"type": "input_text", "text": value}, *media_parts(msg.media, True)]
                items.append(
                    {"type": "function_call_output", "call_id": msg.call_id, "output": value}
                )
                continue
            if msg.native.get("model") == r.native_scope:
                items.extend(msg.native.get("reasoning", []))
            if msg.text or msg.media:
                content = msg.text
                if msg.media:
                    content = [
                        {"type": "input_text", "text": msg.text},
                        *media_parts(msg.media, True),
                    ]
                # Some Responses servers cannot infer the type of replayed
                # assistant messages interleaved with function calls.
                items.append({"type": "message", "role": msg.role, "content": content})
            items.extend(
                {
                    "type": "function_call",
                    "call_id": c.id,
                    "name": c.name,
                    "arguments": dumps(c.arguments),
                }
                for c in msg.calls
            )
        body = {
            "model": r.model,
            "input": items,
            "stream": r.stream,
            "store": False,
            "max_output_tokens": request.max_tokens,
        }
        if request.system:
            body["instructions"] = request.system
        if request.tools:
            body["tools"] = [
                {"type": "function", "strict": False, **function(t)} for t in request.tools
            ]
        if request.effort:
            body["reasoning"] = {"effort": request.effort}
        if r.options.get("encryptedReasoning", True):
            body["include"] = ["reasoning.encrypted_content"]
        return r.base + "/responses", self.auth(), body

    def decode(self, events, delta):
        reply, completed, slots = Reply(), None, {}
        for event in events:
            kind = event.get("type", "")
            idx = event.get("output_index", 0)
            if kind == "response.output_text.delta":
                chunk = event["delta"]
                reply.text += chunk
                delta(chunk)
            elif kind in ("response.output_item.added", "response.output_item.done"):
                slots[idx] = event["item"]
            elif kind == "response.function_call_arguments.delta":
                part = slots.setdefault(idx, {})
                part["arguments"] = part.get("arguments", "") + event["delta"]
            elif kind == "response.function_call_arguments.done":
                slots.setdefault(idx, {})["arguments"] = event["arguments"]
            elif kind == "response.failed":
                raise ProviderError("Responses request failed")
            elif kind in ("response.completed", "response.incomplete"):
                completed = event["response"]
            elif event.get("object") == "response" or "output" in event:
                completed = event
        if completed is None:
            raise ProviderError("Responses stream ended before completion", transient=True)
        if completed.get("status") in ("failed", "cancelled"):
            raise ProviderError("Responses request failed")
        if completed.get("status") == "incomplete":
            reply.stop = (completed.get("incomplete_details") or {}).get("reason", "length")
        reply.usage = normalize_usage(completed.get("usage") or {})
        text, reasoning = "", []
        for item in completed.get("output") or [slots[k] for k in sorted(slots)]:
            kind = item.get("type")
            if kind == "message":
                for b in item["content"]:
                    if b["type"] == "refusal":
                        raise ProviderError("Provider declined the request")
                    if b["type"] == "output_text":
                        text += b["text"]
            elif kind == "function_call":
                reply.calls.append(parse_call(item["name"], item["arguments"], item["call_id"]))
            elif kind == "reasoning" and item.get("encrypted_content"):
                reasoning.append(item)
        if reasoning:
            reply.native = {"model": self.route.native_scope, "reasoning": reasoning}
        if text and not reply.text:
            reply.text = text
            delta(text)
        return reply
