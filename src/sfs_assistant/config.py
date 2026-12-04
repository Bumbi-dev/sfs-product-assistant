import os
from dataclasses import dataclass
from pathlib import Path


def _get(name, default):
    value = os.environ.get(name, "").strip()
    return value or default


@dataclass(frozen=True)
class Settings:
    docs_dir: Path
    index_dir: Path
    practice_dir: Path
    llm_name: str
    llm_base_url: str
    llm_api_key: str
    embed_backend: str
    embed_model: str
    embed_device: str
    top_k: int
    min_dense: float
    temperature: float
    max_tokens: int
    shop_url: str
    host: str
    port: int

    @classmethod
    def load(cls):
        return cls(
            docs_dir=Path(_get("DOCS_DIR", "data/documents")),
            index_dir=Path(_get("INDEX_DIR", "data/index")),
            practice_dir=Path(_get("PRACTICE_DIR", "practice_set")),
            llm_name=_get("LLM_NAME", "swiss-ai/Apertus-v1.5-70B"),
            llm_base_url=_get("LLM_BASE_URL", ""),
            llm_api_key=_get("LLM_API_KEY", "EMPTY"),
            embed_backend=_get("EMBED_BACKEND", "bge-m3"),
            embed_model=_get("EMBED_MODEL", "BAAI/bge-m3"),
            embed_device=_get("EMBED_DEVICE", "auto"),
            top_k=int(_get("TOP_K", "8")),
            min_dense=float(_get("MIN_DENSE", "0.30")),
            temperature=float(_get("LLM_TEMPERATURE", "0.1")),
            max_tokens=int(_get("LLM_MAX_TOKENS", "900")),
            shop_url=_get("SHOP_URL", ""),
            host=_get("HOST", "0.0.0.0"),
            port=int(_get("PORT", "8000")),
        )


settings = Settings.load()
