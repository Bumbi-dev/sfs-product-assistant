"""Apertus-only client for a self-hostable chat-completions HTTP interface.

This protocol does not require an OpenAI account or any proprietary AI SDK.
"""
from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import re
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT / "config" / "apertus.local.jsonc"
MODEL_PATTERN = re.compile(r"(?:^|/)apertus-v1[.-]5-(?:8b|70b)(?:$|[-_])", re.I)


class AssistantError(Exception):
    """A user-facing error that never includes tokens or raw provider responses."""
    status_code = 502


class ConfigurationError(AssistantError):
    status_code = 503


def read_json(text):
    def invalid_constant(_):
        raise ValueError("Non-finite JSON number")
    return json.loads(text, parse_constant=invalid_constant)


@dataclass(frozen=True)
class Settings:
    base_url: str = ""
    model: str = "swiss-ai/Apertus-v1.5-8B"
    api_key: str = field(default="", repr=False)
    timeout_seconds: float = 60

    @classmethod
    def load(cls, path=None):
        explicit = path is not None
        path = Path(path or DEFAULT_CONFIG)
        if not path.is_file() and not explicit:
            path = PROJECT / "config" / "apertus.example.jsonc"
        values = {}
        if path.is_file():
            try:
                # JSONC supports full-line // comments; URLs inside strings stay intact.
                text = path.read_text(encoding="utf-8-sig")
                values = read_json("\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//")))
                if not isinstance(values, dict) or set(values) - {"base_url", "model", "api_key", "timeout_seconds"}:
                    raise ValueError("Invalid settings")
            except (OSError, ValueError):
                raise ConfigurationError("Cannot read Apertus configuration. Use valid JSON with full-line // comments.") from None
        elif explicit:
            raise ConfigurationError("The selected Apertus configuration file does not exist.")
        for variable, name in [("LLM_BASE_URL", "base_url"), ("LLM_NAME", "model"), ("LLM_API_KEY", "api_key")]:
            if variable in os.environ:
                values[name] = os.environ[variable]
        try:
            settings = cls(**values)
            settings.validate()
        except (TypeError, ValueError):
            raise ConfigurationError("Invalid Apertus configuration values.") from None
        return settings

    def validate(self):
        if not all(isinstance(value, str) for value in [self.base_url, self.model, self.api_key]):
            raise ConfigurationError("Apertus URL, model ID and API token must be strings.")
        if not MODEL_PATTERN.search(self.model) or self.model.strip() != self.model:
            raise ConfigurationError("Only Apertus v1.5 8B/70B model IDs are permitted. Set the exact served Apertus model ID.")
        if not self.base_url.strip():
            raise ConfigurationError("Apertus is not configured yet. Set base_url in config/apertus.local.jsonc (or LLM_BASE_URL).")
        parsed = urlsplit(self.base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ConfigurationError("Use an http(s) Apertus base URL without credentials, query or fragment.")
        if any(char in self.api_key for char in "\r\n"):
            raise ConfigurationError("The Apertus API token contains an invalid newline.")
        if isinstance(self.timeout_seconds, bool) or not isinstance(self.timeout_seconds, (int, float)) or not math.isfinite(self.timeout_seconds) or not 1 <= self.timeout_seconds <= 120:
            raise ConfigurationError("Apertus timeout_seconds must be between 1 and 120.")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ApertusClient:
    def __init__(self, settings):
        settings.validate()
        self.settings = settings

    @property
    def model(self):
        return self.settings.model

    def complete(self, messages, max_tokens=1800):
        base = self.settings.base_url.rstrip("/")
        url = base if base.endswith("/chat/completions") else base + "/chat/completions"
        payload = {"model": self.model, "messages": messages, "temperature": 0, "max_tokens": max_tokens, "stream": False}
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = "Bearer " + self.settings.api_key
        request = Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST")
        try:
            with build_opener(NoRedirect()).open(request, timeout=self.settings.timeout_seconds) as response:
                body = response.read(2_000_001)
            if len(body) > 2_000_000:
                raise AssistantError("Apertus returned an oversized response.")
        except HTTPError as error:
            code = error.code
            error.close()
            if code in {401, 403}:
                raise ConfigurationError("Apertus rejected authentication. Add or check api_key in config/apertus.local.jsonc.") from None
            if code == 429:
                raise AssistantError("Apertus is busy or rate limited. Please try again shortly.") from None
            raise AssistantError(f"Apertus request failed (HTTP {code}). Check the endpoint and model configuration.") from None
        except (TimeoutError, socket.timeout):
            raise AssistantError("Apertus timed out. Please try again or check the model server.") from None
        except (URLError, OSError, ValueError):
            raise AssistantError("Cannot reach the configured Apertus endpoint. Check its URL and serving status.") from None
        try:
            data = read_json(body.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Invalid envelope")
            if data.get("model") and data["model"] != self.model:
                raise AssistantError("The endpoint returned a different model than configured; the answer was rejected.")
            choice = data["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise AssistantError("Apertus did not finish its answer. Check the endpoint or token budget and try again.")
            content = choice["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Empty content")
            return content.strip()
        except (KeyError, IndexError, TypeError, ValueError, UnicodeError):
            raise AssistantError("Apertus returned an invalid chat-completions response.") from None
