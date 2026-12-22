"""OpenAI-compatible LLM client, configured only through environment variables.

LLM_API_KEY   required
LLM_BASE_URL  optional, any OpenAI-compatible endpoint (default: OpenAI)
LLM_MODEL     optional, default gpt-4o-mini
LLM_VISION    optional, "auto" (default), "1" or "0". auto sends page images and falls back to
              text only if the endpoint rejects them.
LLM_TIMEOUT   optional, seconds per request, default 180. Raise it for slow local models.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Optional, Protocol, Sequence

from pydantic import BaseModel

from co_extract.proposal import ValidationError, errors_for_model

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


class Extractor(Protocol):
    """Anything that answers one prompt with JSON of a given Pydantic shape."""

    def ask(self, system: str, user: str, shape: type[BaseModel], images: Sequence[tuple[int, str]] = (),
            required: Sequence[str] = ()) -> tuple[dict, bool]:
        """Return (validated reply as a dict, whether images were actually used).

        `required` names keys that must be present under the reply's `fields`.
        """


class ShapeError(ValueError):
    """The reply parsed and validated, but left out fields that were asked for."""


@dataclass
class Settings:
    api_key: str
    base_url: Optional[str]
    model: str
    vision: str  # auto | 1 | 0
    timeout: float = 180.0
    max_tokens: Optional[int] = None  # cap on the reply; the answer is a small JSON object
    reasoning: Optional[str] = None  # reasoning_effort, e.g. "none" so a local thinking model answers directly

    @classmethod
    def from_env(cls) -> "Settings":
        key = os.environ.get("LLM_API_KEY", "").strip()
        if not key:
            raise LLMError("LLM_API_KEY is not set (see .env.example)")
        vision = os.environ.get("LLM_VISION", "auto").strip().lower() or "auto"
        if vision not in {"auto", "1", "0"}:
            raise LLMError("LLM_VISION must be auto, 1 or 0")
        try:
            timeout = float(os.environ.get("LLM_TIMEOUT", "").strip() or 180)
        except ValueError:
            raise LLMError("LLM_TIMEOUT must be a number of seconds") from None
        raw = os.environ.get("LLM_MAX_TOKENS", "").strip()
        try:
            max_tokens = int(raw) if raw else None
        except ValueError:
            raise LLMError("LLM_MAX_TOKENS must be a whole number") from None
        if max_tokens is not None and max_tokens <= 0:
            raise LLMError("LLM_MAX_TOKENS must be positive")
        return cls(
            max_tokens=max_tokens,
            reasoning=os.environ.get("LLM_REASONING", "").strip().lower() or None,
            timeout=timeout,
            api_key=key,
            base_url=os.environ.get("LLM_BASE_URL", "").strip() or None,
            model=os.environ.get("LLM_MODEL", "").strip() or "gpt-4o-mini",
            vision=vision,
        )


def parse_json(text: str) -> dict:
    """Parse a model reply that should be JSON but may be fenced or wrapped in prose."""
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    try:
        out = json.loads(s)
    except json.JSONDecodeError:
        start, end = s.find("{"), s.rfind("}")
        if start == -1 or end <= start:
            raise
        out = json.loads(s[start : end + 1])
    if not isinstance(out, dict):
        raise json.JSONDecodeError("top level is not an object", s, 0)
    return out


class OpenAICompatible:
    def __init__(self, settings: Settings):
        from openai import OpenAI

        self.s = settings
        self.client = OpenAI(api_key=settings.api_key, base_url=settings.base_url, max_retries=3, timeout=settings.timeout)
        self._json_mode = True

    def _call(self, messages: list[dict]) -> str:
        from openai import BadRequestError

        kwargs = {"model": self.s.model, "messages": messages, "temperature": 0}
        if self._json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if self.s.max_tokens:
            kwargs["max_tokens"] = self.s.max_tokens
        if self.s.reasoning:
            kwargs["reasoning_effort"] = self.s.reasoning
        try:
            r = self.client.chat.completions.create(**kwargs)
        except BadRequestError as e:
            if self._json_mode and "response_format" in str(e):
                log.info("endpoint does not support JSON mode, retrying without it")
                self._json_mode = False
                return self._call(messages)
            raise
        return r.choices[0].message.content or ""

    def ask(self, system: str, user: str, shape: type[BaseModel], images: Sequence[tuple[int, str]] = (),
            required: Sequence[str] = ()) -> tuple[dict, bool]:
        from openai import BadRequestError

        use_images = bool(images) and self.s.vision != "0"
        try:
            return self._ask(system, user, shape, list(images) if use_images else [], required), use_images
        except BadRequestError as e:
            if use_images and self.s.vision == "auto":
                log.warning("endpoint rejected page images (%s); retrying text only", str(e)[:120])
                return self._ask(system, user, shape, [], required), False
            raise

    def _ask(self, system: str, user: str, shape: type[BaseModel], images: list[tuple[int, str]],
             required: Sequence[str]) -> dict:
        content: list[dict] = [{"type": "text", "text": user}]
        for n, b64 in images:
            content.append({"type": "text", "text": f"Image of page {n}:"})
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
        log.info("LLM request: ~%d tokens of text, %d images", (len(system) + len(user)) // 4, len(images))
        reply = self._call(messages)
        try:
            return validated(reply, shape, required)
        except (json.JSONDecodeError, ValidationError, ShapeError) as e:
            problem = errors_for_model(e) if isinstance(e, ValidationError) else str(e) or "not valid JSON"
            log.warning("reply did not fit the expected shape, asking once more: %s", problem)
            messages += [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": f"Your reply did not match the required shape:\n{problem}\nReply with the corrected JSON object only."},
            ]
            second = self._call(messages)
            try:
                return validated(second, shape, required)
            except (json.JSONDecodeError, ValidationError, ShapeError) as e2:
                rescued = lenient(second, shape, required)
                if rescued is not None:
                    log.warning("reply still lacked self-confidence values; kept the answers at 0.5")
                    return rescued
                raise LLMError(f"model reply still invalid after one retry: {e2}") from e2


def lenient(reply: str, shape: type[BaseModel], required: Sequence[str] = ()) -> Optional[dict]:
    """Last resort after the retry: a reply whose only fault is a missing "confidence" keeps its answers,
    each trusted at 0.5 (below most review lines once grounded). Anything else wrong: None."""
    try:
        data = parse_json(reply)
    except json.JSONDecodeError:
        return None
    fields = data.get("fields")
    if not isinstance(fields, dict):
        return None
    for a in fields.values():
        if isinstance(a, dict):
            a.setdefault("confidence", 0.5)
    try:
        return validated(json.dumps(data), shape, required)
    except (json.JSONDecodeError, ValidationError, ShapeError):
        return None


def validated(reply: str, shape: type[BaseModel], required: Sequence[str] = ()) -> dict:
    """JSON parse, then Pydantic shape check (the Zod step), then the asked-for fields are all there."""
    out = shape.model_validate(parse_json(reply)).model_dump()
    missing = [k for k in required if k not in (out.get("fields") or {})]
    if missing:
        raise ShapeError("fields missing from the reply: " + ", ".join(missing))
    return out
