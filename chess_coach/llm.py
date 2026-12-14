"""Client for ollama and for OpenAI-compatible servers (llama.cpp, LM Studio...)."""

import asyncio
import json

import httpx

from .config import PREFERRED_MODELS, Config


class LLMError(Exception):
    pass


async def _names(url: str, key: str, field: str) -> list[str] | None:
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return [m[field] for m in resp.json().get(key, [])]
    except (httpx.HTTPError, ValueError, KeyError):
        return None


async def server_models(cfg: Config) -> list[str] | None:
    """Models on the OpenAI-compatible server, if one is configured and up."""
    if not cfg.llm_url:
        return None
    return await _names(f"{cfg.llm_url}/models", "data", "id")


async def list_models(cfg: Config) -> list[str] | None:
    """All available models, or None when no model server is reachable."""
    server, ollama = await asyncio.gather(
        server_models(cfg), _names(f"{cfg.ollama_url}/api/tags", "models", "name"))
    if server is None and ollama is None:
        return None
    return list(dict.fromkeys([*(server or []), *(ollama or [])]))


def default_model(cfg: Config, installed: list[str]) -> str | None:
    for name in [cfg.default_model, *PREFERRED_MODELS]:
        if name in installed:
            return name
    return installed[0] if installed else None


async def chat(cfg: Config, model: str, messages: list[dict], think: bool = False):
    """Yield ("thinking" | "token", text) pairs from whichever server has the model."""
    use_server = model in (await server_models(cfg) or [])
    backend = _server_chat if use_server else _ollama_chat
    try:
        async for item in backend(cfg, model, messages, think):
            yield item
    except httpx.ConnectError as exc:
        where = cfg.llm_url if use_server else "ollama. Is `ollama serve` running?"
        raise LLMError(f"Cannot reach {where}") from exc
    except httpx.HTTPError as exc:
        raise LLMError(f"Model request failed: {exc!r}") from exc


def _timeout() -> httpx.Timeout:
    # A large model on a modest machine can take minutes to read the prompt.
    return httpx.Timeout(10, read=600)


async def _server_chat(cfg: Config, model: str, messages: list[dict], think: bool):
    body = {
        "model": model, "messages": messages, "stream": True, "temperature": 0.3,
        "max_tokens": 4096 if think else 700,
        "chat_template_kwargs": {"enable_thinking": think},
    }
    async with httpx.AsyncClient(timeout=_timeout()) as client:
        async with client.stream("POST", f"{cfg.llm_url}/chat/completions", json=body) as resp:
            if resp.status_code != 200:
                error = (await resp.aread()).decode(errors="replace")[:300]
                raise LLMError(f"model server error {resp.status_code}: {error}")
            async for line in resp.aiter_lines():
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                chunk = json.loads(line[5:])
                if chunk.get("error"):
                    raise LLMError(str(chunk["error"]))
                delta = (chunk.get("choices") or [{}])[0].get("delta", {})
                if delta.get("reasoning_content"):
                    yield "thinking", delta["reasoning_content"]
                if delta.get("content"):
                    yield "token", delta["content"]


async def _ollama_chat(cfg: Config, model: str, messages: list[dict], think: bool):
    body = {
        "model": model, "messages": messages, "stream": True, "think": think,
        "keep_alive": "15m",
        "options": {"num_ctx": cfg.num_ctx, "temperature": 0.3,
                    "num_predict": 4096 if think else 700},
    }
    async with httpx.AsyncClient(timeout=_timeout()) as client:
        while True:
            async with client.stream("POST", f"{cfg.ollama_url}/api/chat", json=body) as resp:
                if resp.status_code != 200:
                    error = (await resp.aread()).decode(errors="replace")[:300]
                    # Some models reject the "think" switch entirely.
                    if "think" in error and "think" in body:
                        del body["think"]
                        continue
                    raise LLMError(f"ollama error {resp.status_code}: {error}")
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if chunk.get("error"):
                        raise LLMError(chunk["error"])
                    message = chunk.get("message", {})
                    if message.get("thinking"):
                        yield "thinking", message["thinking"]
                    if message.get("content"):
                        yield "token", message["content"]
                return
