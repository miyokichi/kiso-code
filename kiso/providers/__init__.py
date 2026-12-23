"""Built-in backend registry. An SDK caller can pass any Provider instance."""

from ..util import KisoError
from .anthropic import Anthropic
from .cloud import HostedMessages
from .gemini import Gemini
from .http import ProviderError
from .offline import Demo, Script
from .ollama import Ollama
from .openai import OpenAI, Responses


def create(route):
    if route.backend == "demo":
        return Demo()
    if route.backend == "script":
        path = route.options.get("script")
        if not path:
            raise KisoError("Use --script FILE with the script backend")
        return Script.from_path(path)
    provider = {
        "anthropic": Anthropic,
        "foundry": Anthropic,
        "bedrock": HostedMessages,
        "vertex": HostedMessages,
        "openai": OpenAI,
        "responses": Responses,
        "gemini": Gemini,
        "ollama": Ollama,
    }[route.backend](route)
    mode = route.options.get("toolFormat", "native")
    strip = route.options.get("stripThinking", False)
    if mode != "native" or strip:
        from .codec import ToolCodec

        return ToolCodec(provider, mode, strip)
    return provider


__all__ = ["ProviderError", "Script", "create"]
