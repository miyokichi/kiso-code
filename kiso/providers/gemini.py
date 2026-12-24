from __future__ import annotations

from urllib.parse import quote

from ..types import Reply, Usage
from .http import HTTPProvider, ProviderError, parse_call


class Gemini(HTTPProvider):
    def auth(self):
        return {"x-goog-api-key": self.route.key} if self.route.key else {}

    def payload(self, request):
        r = self.route
        op = "streamGenerateContent?alt=sse" if r.stream else "generateContent"
        url = f"{r.base}/models/{quote(r.model.removeprefix('models/'), safe='')}:{op}"
        contents, native_ids = [], set()
        for m in request.messages:
            role = "model" if m.role == "assistant" else "user"
            if m.role == "tool":
                response = {"name": m.name, "response": {"error" if m.error else "result": m.text}}
                if m.call_id in native_ids:
                    response["id"] = m.call_id
                parts = [{"functionResponse": response}]
            elif m.native.get("model") == r.native_scope and m.native.get("gemini"):
                parts = list(m.native["gemini"])
                native_ids.update(x["functionCall"].get("id") for x in parts if "functionCall" in x)
            else:
                parts = [{"text": m.text}] if m.text else []
                for c in m.calls:
                    parts.append({"functionCall": {"name": c.name, "args": c.arguments}})
            for blob in m.media:
                parts.append({"inlineData": {"mimeType": blob.mime, "data": blob.data}})
            if contents and contents[-1]["role"] == role:
                contents[-1]["parts"].extend(parts)
            else:
                contents.append({"role": role, "parts": parts})
        generation = {"maxOutputTokens": request.max_tokens}
        if request.effort:
            if r.model.removeprefix("models/").startswith("gemini-2.5"):
                # 2.5 uses a token budget rather than Gemini 3 thinking levels.
                budget = {"low": 1024, "medium": 4096}.get(request.effort, 8192)
                generation["thinkingConfig"] = {
                    "thinkingBudget": min(budget, max(128, request.max_tokens // 2))
                }
            else:
                level = request.effort.upper()
                if "pro" in r.model and level == "MEDIUM":
                    level = "HIGH"
                generation["thinkingConfig"] = {"thinkingLevel": level}
        body = {"contents": contents, "generationConfig": generation}
        if request.system:
            body["systemInstruction"] = {"parts": [{"text": request.system}]}
        if request.tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t.name,
                            "description": t.description,
                            "parametersJsonSchema": t.schema,
                        }
                        for t in request.tools
                    ]
                }
            ]
        return url, self.auth(), body

    def decode(self, events, delta):
        parts, reply, done = [], Reply(), False
        for ev in events:
            if ev.get("promptFeedback", {}).get("blockReason"):
                raise ProviderError("Gemini blocked this prompt")
            for cand in ev.get("candidates", [])[:1]:
                if cand.get("finishReason"):
                    reply.stop = cand["finishReason"]
                    done = True
                for part in cand.get("content", {}).get("parts", []):
                    if not part.get("thought"):
                        parts.append(part)
                        if "text" in part:
                            delta(part["text"])
                            reply.text += part["text"]
                        if "functionCall" in part:
                            f = part["functionCall"]
                            reply.calls.append(
                                parse_call(f["name"], f.get("args", {}), f.get("id"))
                            )
            u = ev.get("usageMetadata")
            if u:
                cached = u.get("cachedContentTokenCount", 0)
                reply.usage = Usage(
                    max(0, u.get("promptTokenCount", 0) - cached),
                    u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0),
                    cached,
                )
        if not done:
            raise ProviderError("Gemini stream ended before finishReason", transient=True)
        if any("thoughtSignature" in p or "functionCall" in p for p in parts):
            reply.native = {"gemini": parts, "model": self.route.native_scope}
        return reply
