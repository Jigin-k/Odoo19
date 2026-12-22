import json
import logging
import threading

import requests

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

_LAST_USAGE = threading.local()

PROVIDER_PARAM = "mcp_server_pyb.provider"
API_KEY_PARAM = "mcp_server_pyb.api_key"
MODEL_PARAM = "mcp_server_pyb.model"
BASE_URL_PARAM = "mcp_server_pyb.base_url"
EMBEDDING_PROVIDER_PARAM = "mcp_server_pyb.embedding_provider"
EMBEDDING_API_KEY_PARAM = "mcp_server_pyb.embedding_api_key"
EMBEDDING_BASE_URL_PARAM = "mcp_server_pyb.embedding_base_url"
EMBEDDING_MODEL_PARAM = "mcp_server_pyb.embedding_model"
RERANK_API_KEY_PARAM = "mcp_server_pyb.rerank_api_key"
RERANK_BASE_URL_PARAM = "mcp_server_pyb.rerank_base_url"
RERANK_MODEL_PARAM = "mcp_server_pyb.rerank_model"

PROVIDERS = [
    ("openai", "OpenAI"),
    ("anthropic", "Anthropic (Claude)"),
    ("google", "Google (Gemini)"),
    ("openai_compatible", "OpenAI-compatible (Ollama, vLLM, Groq, DeepSeek, Azure...)"),
]

EMBEDDING_PROVIDERS = [
    ("openai", "OpenAI"),
    ("google", "Google (Gemini)"),
    ("voyage", "Voyage AI (recommended alongside Claude)"),
    ("openai_compatible", "OpenAI-compatible (Ollama, vLLM, LiteLLM, Azure...)"),
]

DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-4-5",
    "google": "gemini-2.5-flash",
    "openai_compatible": "",
}

EMBEDDING_MODELS = {
    "openai": "text-embedding-3-small",
    "google": "gemini-embedding-001",
    "voyage": "voyage-3.5-lite",
    "openai_compatible": "",
}

INSTRUCT_QUERY_PREFIX = (
    "Instruct: Given a web search query, retrieve relevant passages that "
    "answer the query\nQuery: "
)
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
EMBEDDING_PREFIXES = (
    ("nomic-embed", "search_document: ", "search_query: "),
    ("qwen3-embedding", "", INSTRUCT_QUERY_PREFIX),
    ("e5-large-instruct", "", INSTRUCT_QUERY_PREFIX),
    ("e5-base-instruct", "", INSTRUCT_QUERY_PREFIX),
    ("e5-small-instruct", "", INSTRUCT_QUERY_PREFIX),
    ("e5-", "passage: ", "query: "),
    ("bge-m3", "", ""),
    ("bge-", "", BGE_QUERY_PREFIX),
    ("mxbai-embed", "", BGE_QUERY_PREFIX),
)


def embedding_prefixes(model):
    name = (model or "").lower()
    for needle, doc_prefix, query_prefix in EMBEDDING_PREFIXES:
        if needle in name:
            return doc_prefix, query_prefix
    return "", ""

REQUEST_TIMEOUT = 180
VISION_REQUEST_TIMEOUT = 120
EMBEDDING_BATCH_SIZE = 50


class PybAIProvider(models.AbstractModel):
    _name = "pyb.ai.provider"
    _description = "AI Access (Provider-Agnostic)"

    def _config(self, provider_override=None, model_override=None):
        get = self.env["ir.config_parameter"].sudo().get_param
        provider = provider_override or get(PROVIDER_PARAM) or "anthropic"
        api_key = get(API_KEY_PARAM)
        model = model_override or get(MODEL_PARAM) or DEFAULT_MODELS.get(provider)
        base_url = (get(BASE_URL_PARAM) or "").rstrip("/")
        return provider, api_key, model, base_url

    def _require_key(self, provider, api_key, base_url):
        if api_key:
            return
        if provider == "openai_compatible" and base_url:
            return
        raise UserError(_(
            "No AI provider is configured. Go to Settings > MCP Server and add "
            "an API key (or a base URL for a local OpenAI-compatible endpoint)."))

    def has_chat_provider(self, provider_override=None):
        provider, api_key, _model, base_url = self._config(provider_override=provider_override)
        return bool(api_key) or (provider == "openai_compatible" and bool(base_url))

    def generate_text(self, system_prompt, user_prompt, max_tokens=700,
                      provider=None, model=None, images=None):
        provider, api_key, model, base_url = self._config(provider, model)
        self._require_key(provider, api_key, base_url)
        callers = {
            "openai": self._call_openai,
            "anthropic": self._call_anthropic,
            "google": self._call_google,
            "openai_compatible": self._call_openai_compatible,
        }
        caller = callers.get(provider)
        if caller is None:
            raise UserError(_("Unknown AI provider %r.", provider))
        try:
            return caller(api_key, model, system_prompt, user_prompt, max_tokens,
                          base_url, images or [])
        except requests.RequestException as error:
            raise UserError(_("Could not reach the AI provider: %s", error)) from error

    @staticmethod
    def _timeout_for(images):
        return VISION_REQUEST_TIMEOUT if images else REQUEST_TIMEOUT

    def _call_openai(self, api_key, model, system_prompt, user_prompt, max_tokens,
                     base_url="", images=()):
        root = base_url or "https://api.openai.com/v1"
        if images:
            content = [{"type": "text", "text": user_prompt}] + [
                {"type": "image_url",
                 "image_url": {"url": "data:%s;base64,%s" % (img["mime"], img["data"])}}
                for img in images]
        else:
            content = user_prompt
        response = requests.post(
            f"{root}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": content},
                ],
                "max_tokens": max_tokens,
            },
            timeout=self._timeout_for(images),
        )
        return self._extract(response, lambda data: data["choices"][0]["message"]["content"])

    def _call_openai_compatible(self, api_key, model, system_prompt, user_prompt, max_tokens,
                                base_url="", images=()):
        if not base_url:
            raise UserError(_("Set the OpenAI-compatible base URL in Settings > MCP Server."))
        return self._call_openai(api_key or "not-needed", model, system_prompt,
                                 user_prompt, max_tokens, base_url, images)

    def _call_anthropic(self, api_key, model, system_prompt, user_prompt, max_tokens,
                        base_url="", images=()):
        content = [{"type": "image",
                    "source": {"type": "base64", "media_type": img["mime"],
                               "data": img["data"]}} for img in images]
        content.append({"type": "text", "text": user_prompt})
        response = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "system": system_prompt,
                "messages": [{"role": "user",
                              "content": content if images else user_prompt}],
                "max_tokens": max_tokens,
            },
            timeout=self._timeout_for(images),
        )
        return self._extract(response, lambda data: data["content"][0]["text"])

    def _call_google(self, api_key, model, system_prompt, user_prompt, max_tokens,
                     base_url="", images=()):
        parts = [{"text": user_prompt}] + [
            {"inline_data": {"mime_type": img["mime"], "data": img["data"]}}
            for img in images]
        response = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": api_key},
            headers={"Content-Type": "application/json"},
            json={
                "contents": [{"parts": parts}],
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "generationConfig": {"maxOutputTokens": max_tokens},
            },
            timeout=self._timeout_for(images),
        )
        return self._extract(
            response, lambda data: data["candidates"][0]["content"]["parts"][0]["text"])

    def generate_tools(self, system_prompt, messages, tools, max_tokens=1500,
                       provider=None, model=None):
        provider, api_key, model, base_url = self._config(provider, model)
        self._require_key(provider, api_key, base_url)
        callers = {
            "openai": self._tools_openai,
            "anthropic": self._tools_anthropic,
            "google": self._tools_google,
            "openai_compatible": self._tools_openai_compatible,
        }
        caller = callers.get(provider)
        if caller is None:
            raise UserError(_("Unknown AI provider %r.", provider))
        try:
            return caller(api_key, model, system_prompt, messages, tools, max_tokens, base_url)
        except requests.RequestException as error:
            raise UserError(_("Could not reach the AI provider: %s", error)) from error

    def _tools_openai(self, api_key, model, system_prompt, messages, tools, max_tokens, base_url=""):
        root = base_url or "https://api.openai.com/v1"
        payload = {"model": model, "messages": self._openai_wire_messages(system_prompt, messages),
                  "max_tokens": max_tokens}
        if tools:
            payload["tools"] = self._openai_wire_tools(tools)
            payload["tool_choice"] = "auto"
        response = requests.post(
            f"{root}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload, timeout=REQUEST_TIMEOUT,
        )
        return self._extract_json(response, self._openai_pluck_tools)

    def _tools_openai_compatible(self, api_key, model, system_prompt, messages, tools, max_tokens, base_url=""):
        if not base_url:
            raise UserError(_("Set the OpenAI-compatible base URL in Settings > MCP Server."))
        return self._tools_openai(api_key or "not-needed", model, system_prompt,
                                  messages, tools, max_tokens, base_url)

    @staticmethod
    def _openai_wire_messages(system_prompt, messages):
        wire = [{"role": "system", "content": system_prompt}]
        for msg in messages:
            role = msg.get("role")
            if role == "assistant":
                entry = {"role": "assistant", "content": msg.get("content")}
                if msg.get("tool_calls"):
                    entry["tool_calls"] = [{
                        "id": call["id"], "type": "function",
                        "function": {"name": call["name"],
                                    "arguments": json.dumps(call.get("arguments") or {})},
                    } for call in msg["tool_calls"]]
                wire.append(entry)
            elif role == "tool":
                wire.append({"role": "tool", "tool_call_id": msg["tool_call_id"],
                            "content": msg.get("content") or ""})
            else:
                wire.append({"role": role, "content": msg.get("content") or ""})
        return wire

    @staticmethod
    def _openai_wire_tools(tools):
        return [{"type": "function", "function": {
            "name": t["name"], "description": t.get("description", ""),
            "parameters": t.get("input_schema") or {"type": "object", "properties": {}},
        }} for t in tools]

    def _openai_pluck_tools(self, data):
        message = data["choices"][0]["message"]
        tool_calls = []
        for call in (message.get("tool_calls") or []):
            try:
                arguments = json.loads(call["function"]["arguments"] or "{}")
            except ValueError:
                arguments = {}
            tool_calls.append({"id": call["id"], "name": call["function"]["name"],
                               "arguments": arguments})
        return {"text": message.get("content"), "tool_calls": tool_calls, "usage": self.last_usage()}

    def _tools_anthropic(self, api_key, model, system_prompt, messages, tools, max_tokens, base_url=""):
        payload = {"model": model, "system": system_prompt,
                  "messages": self._anthropic_wire_messages(messages), "max_tokens": max_tokens}
        if tools:
            payload["tools"] = self._anthropic_wire_tools(tools)
        response = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                     "Content-Type": "application/json"},
            json=payload, timeout=REQUEST_TIMEOUT,
        )
        return self._extract_json(response, self._anthropic_pluck_tools)

    @staticmethod
    def _anthropic_wire_messages(messages):
        wire = []
        for msg in messages:
            role = msg.get("role")
            if role == "tool":
                wire.append({"role": "user", "content": [{
                    "type": "tool_result", "tool_use_id": msg["tool_call_id"],
                    "content": msg.get("content") or "",
                }]})
            elif role == "assistant":
                blocks = []
                if msg.get("content"):
                    blocks.append({"type": "text", "text": msg["content"]})
                for call in (msg.get("tool_calls") or []):
                    blocks.append({"type": "tool_use", "id": call["id"], "name": call["name"],
                                  "input": call.get("arguments") or {}})
                wire.append({"role": "assistant", "content": blocks or ""})
            else:
                wire.append({"role": "user", "content": msg.get("content") or ""})
        return wire

    @staticmethod
    def _anthropic_wire_tools(tools):
        return [{"name": t["name"], "description": t.get("description", ""),
                "input_schema": t.get("input_schema") or {"type": "object", "properties": {}}}
               for t in tools]

    def _anthropic_pluck_tools(self, data):
        blocks = data.get("content") or []
        text = "\n".join(b["text"] for b in blocks if b.get("type") == "text")
        tool_calls = [{"id": b["id"], "name": b["name"], "arguments": b.get("input") or {}}
                     for b in blocks if b.get("type") == "tool_use"]
        return {"text": text or None, "tool_calls": tool_calls, "usage": self.last_usage()}

    def _tools_google(self, api_key, model, system_prompt, messages, tools, max_tokens, base_url=""):
        payload = {
            "contents": self._google_wire_contents(messages),
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "generationConfig": {"maxOutputTokens": max_tokens},
        }
        if tools:
            payload["tools"] = self._google_wire_tools(tools)
        response = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": api_key}, headers={"Content-Type": "application/json"},
            json=payload, timeout=REQUEST_TIMEOUT,
        )
        return self._extract_json(response, self._google_pluck_tools)

    @staticmethod
    def _google_wire_contents(messages):
        contents = []
        for msg in messages:
            role = msg.get("role")
            if role == "tool":
                contents.append({"role": "user", "parts": [{"functionResponse": {
                    "name": msg.get("name") or "", "response": {"result": msg.get("content") or ""},
                }}]})
            elif role == "assistant":
                parts = []
                if msg.get("content"):
                    parts.append({"text": msg["content"]})
                for call in (msg.get("tool_calls") or []):
                    part = {"functionCall": {"name": call["name"],
                                             "args": call.get("arguments") or {}}}
                    if call.get("thought_signature"):
                        part["thoughtSignature"] = call["thought_signature"]
                    parts.append(part)
                contents.append({"role": "model", "parts": parts or [{"text": ""}]})
            else:
                contents.append({"role": "user", "parts": [{"text": msg.get("content") or ""}]})
        return contents

    @classmethod
    def _google_wire_tools(cls, tools):
        declarations = [{
            "name": t["name"], "description": t.get("description", ""),
            "parameters": cls._gemini_safe_schema(
                t.get("input_schema") or {"type": "object", "properties": {}}),
        } for t in tools]
        return [{"functionDeclarations": declarations}]

    @classmethod
    def _gemini_safe_schema(cls, schema):
        if not isinstance(schema, dict):
            return schema
        drop = {"additionalProperties", "$schema", "title"}
        out = {k: v for k, v in schema.items() if k not in drop}
        if isinstance(out.get("properties"), dict):
            out["properties"] = {k: cls._gemini_safe_schema(v) for k, v in out["properties"].items()}
        if "items" in out:
            out["items"] = cls._gemini_safe_schema(out["items"])
        if out.get("type") == "array" and not out.get("items"):
            out["items"] = {"type": "string"}
        return out

    def _google_pluck_tools(self, data):
        candidates = data.get("candidates") or []
        parts = (candidates[0].get("content", {}).get("parts") or []) if candidates else []
        text = "\n".join(part["text"] for part in parts if "text" in part)
        tool_calls = []
        for index, part in enumerate(parts):
            call = part.get("functionCall")
            if call:
                entry = {"id": "call_%d" % index, "name": call.get("name"),
                         "arguments": call.get("args") or {}}
                if part.get("thoughtSignature"):
                    entry["thought_signature"] = part["thoughtSignature"]
                tool_calls.append(entry)
        return {"text": text or None, "tool_calls": tool_calls, "usage": self.last_usage()}

    def stream_text(self, system_prompt, user_prompt, on_delta, max_tokens=700,
                    provider=None, model=None):
        result = self.stream_tools(system_prompt, [{"role": "user", "content": user_prompt}],
                                   [], on_delta, max_tokens=max_tokens,
                                   provider=provider, model=model)
        return result.get("text") or ""

    def stream_tools(self, system_prompt, messages, tools, on_delta, max_tokens=1500,
                     provider=None, model=None, should_cancel=None):
        provider, api_key, model, base_url = self._config(provider, model)
        self._require_key(provider, api_key, base_url)
        streamers = {
            "openai": self._stream_openai,
            "openai_compatible": self._stream_openai_compatible,
            "anthropic": self._stream_anthropic,
            "google": self._stream_google,
        }
        streamer = streamers.get(provider)
        if streamer is not None:
            try:
                return streamer(api_key, model, system_prompt, messages, tools,
                                max_tokens, base_url, on_delta, should_cancel=should_cancel)
            except Exception:
                _logger.warning("Streaming failed for %s; falling back to a "
                                "synchronous call.", provider, exc_info=True)
        return self.generate_tools(system_prompt, messages, tools, max_tokens=max_tokens,
                                   provider=provider, model=model)

    @staticmethod
    def _emit(on_delta, chunk):
        if not chunk or not on_delta:
            return
        try:
            on_delta(chunk)
        except Exception:
            _logger.warning("Streaming consumer raised; continuing.", exc_info=True)

    @staticmethod
    def _sse_events(response):
        event_name = None
        for raw in response.iter_lines(decode_unicode=True):
            if raw is None:
                continue
            line = raw.strip()
            if not line:
                event_name = None
                continue
            if line.startswith("event:"):
                event_name = line[6:].strip()
                continue
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                yield event_name, json.loads(payload)
            except ValueError:
                continue

    def _check_stream_response(self, response):
        if response.status_code >= 400:
            raise UserError(_(
                "The AI provider rejected the streaming request (HTTP %(code)s): %(detail)s",
                code=response.status_code, detail=response.text[:300]))

    def _stream_openai(self, api_key, model, system_prompt, messages, tools, max_tokens,
                       base_url, on_delta, should_cancel=None):
        root = base_url or "https://api.openai.com/v1"
        payload = {
            "model": model,
            "messages": self._openai_wire_messages(system_prompt, messages),
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = self._openai_wire_tools(tools)
            payload["tool_choice"] = "auto"
        text_parts = []
        partial = {}
        usage = {}
        with requests.post(
            f"{root}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload, timeout=REQUEST_TIMEOUT, stream=True,
        ) as response:
            self._check_stream_response(response)
            for _event, data in self._sse_events(response):
                if should_cancel and should_cancel():
                    break
                if data.get("usage"):
                    usage = data["usage"]
                for choice in data.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        text_parts.append(delta["content"])
                        self._emit(on_delta, delta["content"])
                    for call in delta.get("tool_calls") or []:
                        slot = partial.setdefault(
                            call.get("index", 0), {"id": None, "name": None, "args": ""})
                        if call.get("id"):
                            slot["id"] = call["id"]
                        function = call.get("function") or {}
                        if function.get("name"):
                            slot["name"] = function["name"]
                        if function.get("arguments"):
                            slot["args"] += function["arguments"]
        self._remember_usage({"usage": usage})
        return {"text": "".join(text_parts) or None,
                "tool_calls": self._finish_partial_calls(partial),
                "usage": self.last_usage()}

    def _stream_openai_compatible(self, api_key, model, system_prompt, messages, tools,
                                  max_tokens, base_url, on_delta, should_cancel=None):
        if not base_url:
            raise UserError(_("Set the OpenAI-compatible base URL in Settings > MCP Server."))
        return self._stream_openai(api_key or "not-needed", model, system_prompt, messages,
                                   tools, max_tokens, base_url, on_delta,
                                   should_cancel=should_cancel)

    @staticmethod
    def _finish_partial_calls(partial):
        calls = []
        for index in sorted(partial):
            slot = partial[index]
            if not slot["name"]:
                continue
            try:
                arguments = json.loads(slot["args"] or "{}")
            except ValueError:
                arguments = {}
            calls.append({"id": slot["id"] or "call_%d" % index,
                          "name": slot["name"], "arguments": arguments})
        return calls

    def _stream_anthropic(self, api_key, model, system_prompt, messages, tools, max_tokens,
                          base_url, on_delta, should_cancel=None):
        payload = {"model": model, "system": system_prompt,
                   "messages": self._anthropic_wire_messages(messages),
                   "max_tokens": max_tokens, "stream": True}
        if tools:
            payload["tools"] = self._anthropic_wire_tools(tools)
        text_parts = []
        blocks = {}
        usage = {}
        with requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                     "Content-Type": "application/json"},
            json=payload, timeout=REQUEST_TIMEOUT, stream=True,
        ) as response:
            self._check_stream_response(response)
            for event, data in self._sse_events(response):
                if should_cancel and should_cancel():
                    break
                kind = event or data.get("type")
                if kind == "message_start":
                    usage.update((data.get("message") or {}).get("usage") or {})
                elif kind == "content_block_start":
                    block = data.get("content_block") or {}
                    blocks[data.get("index", 0)] = {
                        "type": block.get("type"), "id": block.get("id"),
                        "name": block.get("name"), "json": ""}
                elif kind == "content_block_delta":
                    slot = blocks.setdefault(data.get("index", 0), {"type": None, "json": ""})
                    delta = data.get("delta") or {}
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        text_parts.append(delta["text"])
                        self._emit(on_delta, delta["text"])
                    elif delta.get("type") == "input_json_delta":
                        slot["json"] += delta.get("partial_json") or ""
                elif kind == "message_delta":
                    usage.update(data.get("usage") or {})
        self._remember_usage({"usage": usage})
        tool_calls = []
        for index in sorted(blocks):
            slot = blocks[index]
            if slot.get("type") != "tool_use" or not slot.get("name"):
                continue
            try:
                arguments = json.loads(slot["json"] or "{}")
            except ValueError:
                arguments = {}
            tool_calls.append({"id": slot.get("id") or "toolu_%d" % index,
                               "name": slot["name"], "arguments": arguments})
        return {"text": "".join(text_parts) or None, "tool_calls": tool_calls,
                "usage": self.last_usage()}

    def _stream_google(self, api_key, model, system_prompt, messages, tools, max_tokens,
                       base_url, on_delta, should_cancel=None):
        payload = {
            "contents": self._google_wire_contents(messages),
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "generationConfig": {"maxOutputTokens": max_tokens},
        }
        if tools:
            payload["tools"] = self._google_wire_tools(tools)
        text_parts = []
        tool_calls = []
        usage = {}
        with requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent",
            params={"key": api_key, "alt": "sse"}, headers={"Content-Type": "application/json"},
            json=payload, timeout=REQUEST_TIMEOUT, stream=True,
        ) as response:
            self._check_stream_response(response)
            for _event, data in self._sse_events(response):
                if should_cancel and should_cancel():
                    break
                if data.get("usageMetadata"):
                    usage = data["usageMetadata"]
                for candidate in data.get("candidates") or []:
                    for part in (candidate.get("content") or {}).get("parts") or []:
                        if part.get("text"):
                            text_parts.append(part["text"])
                            self._emit(on_delta, part["text"])
                        call = part.get("functionCall")
                        if call:
                            entry = {"id": "call_%d" % len(tool_calls),
                                     "name": call.get("name"), "arguments": call.get("args") or {}}
                            if part.get("thoughtSignature"):
                                entry["thought_signature"] = part["thoughtSignature"]
                            tool_calls.append(entry)
        self._remember_usage({"usageMetadata": usage})
        return {"text": "".join(text_parts) or None, "tool_calls": tool_calls,
                "usage": self.last_usage()}

    def _embedding_config(self):
        get = self.env["ir.config_parameter"].sudo().get_param
        chat_provider, chat_key, _chat_model, chat_base_url = self._config()
        provider = get(EMBEDDING_PROVIDER_PARAM) or chat_provider
        same_vendor = provider == chat_provider
        api_key = get(EMBEDDING_API_KEY_PARAM) or (chat_key if same_vendor else "")
        base_url = (get(EMBEDDING_BASE_URL_PARAM) or "").rstrip("/")
        if not base_url and same_vendor:
            base_url = chat_base_url
        model = get(EMBEDDING_MODEL_PARAM) or EMBEDDING_MODELS.get(provider) or ""
        return provider, api_key, model, base_url

    def current_embedding_model(self):
        provider, api_key, model, base_url = self._embedding_config()
        if provider == "anthropic" or not model:
            return False
        if not api_key and not (provider == "openai_compatible" and base_url):
            return False
        return model

    def generate_embeddings(self, texts, is_query=False):
        if not texts:
            return []
        provider, api_key, embedding_model, base_url = self._embedding_config()
        if provider == "anthropic":
            raise UserError(_(
                "No embeddings provider is configured. Anthropic has no embeddings "
                "API - open Settings > MCP Server > Embeddings (RAG) and pick "
                "OpenAI, Google, Voyage AI, or a local OpenAI-compatible endpoint; "
                "Claude stays the chat provider (plan 5.8)."))
        callers = {
            "openai": self._embed_openai,
            "google": self._embed_google,
            "voyage": self._embed_voyage,
            "openai_compatible": self._embed_openai_compatible,
        }
        caller = callers.get(provider)
        if caller is None or not embedding_model:
            raise UserError(_(
                "No embedding model is configured for the embeddings provider "
                "%(provider)s. Set one in Settings > MCP Server > Embeddings (RAG), "
                "or choose OpenAI, Google or Voyage AI.",
                provider=dict(EMBEDDING_PROVIDERS).get(provider, provider)))
        if not api_key and not (provider == "openai_compatible" and base_url):
            raise UserError(_(
                "The embeddings provider %(provider)s needs an API key. Add one in "
                "Settings > MCP Server > Embeddings (RAG) (or leave it blank to "
                "reuse the chat key when both are the same vendor).",
                provider=dict(EMBEDDING_PROVIDERS).get(provider, provider)))
        doc_prefix, query_prefix = embedding_prefixes(embedding_model)
        prefix = query_prefix if is_query else doc_prefix
        vectors = []
        try:
            for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
                chunk = [prefix + text
                         for text in texts[start:start + EMBEDDING_BATCH_SIZE]]
                vectors.extend(caller(api_key, embedding_model, chunk, base_url,
                                      is_query=is_query))
        except requests.RequestException as error:
            raise UserError(_("Could not reach the AI provider: %s", error)) from error
        return vectors

    def _rerank_config(self):
        get = self.env["ir.config_parameter"].sudo().get_param
        return ((get(RERANK_API_KEY_PARAM) or ""),
                (get(RERANK_BASE_URL_PARAM) or "").rstrip("/"),
                (get(RERANK_MODEL_PARAM) or ""))

    def current_rerank_model(self):
        _api_key, base_url, model = self._rerank_config()
        return model if (model and base_url) else False

    def rerank_documents(self, query, documents, top_n=None):
        if not documents:
            return []
        api_key, base_url, model = self._rerank_config()
        if not (model and base_url):
            return []
        payload = {"model": model, "query": query, "documents": list(documents)}
        if top_n:
            payload["top_n"] = int(top_n)
        try:
            response = requests.post(
                f"{base_url}/rerank",
                headers={"Authorization": f"Bearer {api_key or 'not-needed'}",
                         "Content-Type": "application/json"},
                json=payload,
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as error:
            raise UserError(_("Could not reach the reranker: %s", error)) from error
        data = self._extract_json(response, lambda payload_data: payload_data)
        rows = data.get("results") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise UserError(_("The reranker returned an unexpected response shape."))
        ranked = []
        for row in rows:
            try:
                index = int(row["index"])
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= index < len(documents):
                ranked.append((index, float(row.get("relevance_score", row.get("score", 0.0)))))
        ranked.sort(key=lambda pair: pair[1], reverse=True)
        return ranked

    def _embed_openai(self, api_key, model, texts, base_url="", is_query=False, extra=None):
        root = base_url or "https://api.openai.com/v1"
        response = requests.post(
            f"{root}/embeddings",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"model": model, "input": texts, **(extra or {})},
            timeout=REQUEST_TIMEOUT,
        )

        def pluck(data):
            ordered = sorted(data["data"], key=lambda item: item["index"])
            return [item["embedding"] for item in ordered]

        return self._extract_json(response, pluck)

    def _embed_openai_compatible(self, api_key, model, texts, base_url="", is_query=False):
        if not base_url:
            raise UserError(_(
                "Set the OpenAI-compatible embeddings base URL in "
                "Settings > MCP Server > Embeddings (RAG)."))
        return self._embed_openai(api_key or "not-needed", model, texts, base_url)

    def _embed_voyage(self, api_key, model, texts, base_url="", is_query=False):
        return self._embed_openai(
            api_key, model, texts, base_url or "https://api.voyageai.com/v1",
            extra={"input_type": "query" if is_query else "document"})

    def _embed_google(self, api_key, model, texts, base_url="", is_query=False):
        response = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents",
            params={"key": api_key},
            headers={"Content-Type": "application/json"},
            json={"requests": [
                {"model": f"models/{model}", "content": {"parts": [{"text": text}]},
                 "taskType": "RETRIEVAL_QUERY" if is_query else "RETRIEVAL_DOCUMENT"}
                for text in texts
            ]},
            timeout=REQUEST_TIMEOUT,
        )
        return self._extract_json(
            response, lambda data: [item["values"] for item in data["embeddings"]])

    def _extract(self, response, pluck):
        return self._extract_json(response, pluck).strip()

    def _extract_json(self, response, pluck):
        if response.status_code >= 400:
            raise UserError(_(
                "The AI provider rejected the request (HTTP %(code)s): %(detail)s",
                code=response.status_code, detail=response.text[:300]))
        try:
            data = response.json()
        except ValueError as error:
            _logger.warning("AI provider returned non-JSON.", exc_info=True)
            raise UserError(_("The AI provider returned an unexpected response.")) from error
        self._remember_usage(data)
        try:
            return pluck(data)
        except (KeyError, IndexError, TypeError) as error:
            _logger.warning("AI provider response shape unexpected: %s",
                            json.dumps(data)[:500], exc_info=True)
            raise UserError(_("The AI provider returned an unexpected response.")) from error

    def _remember_usage(self, data):
        if not isinstance(data, dict):
            return
        usage = data.get("usage") or data.get("usageMetadata") or {}
        prompt = (usage.get("prompt_tokens") or usage.get("promptTokenCount")
                 or usage.get("input_tokens") or 0)
        completion = (usage.get("completion_tokens") or usage.get("candidatesTokenCount")
                     or usage.get("output_tokens") or 0)
        total = usage.get("total_tokens") or usage.get("totalTokenCount") or (prompt + completion)
        _LAST_USAGE.value = {"prompt_tokens": prompt, "completion_tokens": completion,
                            "total_tokens": total}

    def last_usage(self):
        return getattr(_LAST_USAGE, "value",
                       {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})
