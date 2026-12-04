import asyncio
import re
import time

from . import prompts
from .config import settings
from .embed import make_embedder
from .lang import LANG_NAMES, detect_query
from .llm import LLM
from .retrieve import Retriever, analyse
from .store import Store

STATUSES = {"ANSWERED", "NOT_DOCUMENTED", "NEEDS_CLARIFICATION", "OUT_OF_SCOPE"}
STATUS_LINE = re.compile(r"^\s*\**\s*STATUS\s*\**\s*[:：]\s*\**\s*([A-Za-z_]+)\**[ \t]*\n?")
CITATION = re.compile(r"\[(\d{1,2}(?:\s*[,;]\s*\d{1,2})*)\]")


def split_status(buffer):
    match = STATUS_LINE.match(buffer)
    if not match:
        return "ANSWERED", buffer
    status = match.group(1).upper()
    rest = buffer[match.end():].lstrip("\n")
    return (status if status in STATUSES else "ANSWERED"), rest


def cited_numbers(text):
    numbers = []
    for group in CITATION.findall(text):
        for part in re.split(r"[,;]", group):
            value = int(part.strip())
            if value not in numbers:
                numbers.append(value)
    return numbers


def clean_history(history):
    turns = []
    for turn in (history or [])[-6:]:
        role = turn.get("role")
        content = str(turn.get("content", "")).strip()
        if role not in ("user", "assistant") or not content:
            continue
        if role == "assistant":
            content = CITATION.sub("", content)
        turns.append({"role": role, "content": content[:1500]})
    return turns


class Engine:
    def __init__(self):
        self.llm = LLM()
        self.store = None
        self.retriever = None
        self.error = ""
        self.load()

    def load(self):
        self.store = self.retriever = None
        if not Store.exists(settings.index_dir):
            self.error = "Index not built yet. Run the ingest command first."
            return
        try:
            self.store = Store(settings.index_dir)
            backend = self.store.meta.get("embed_backend") or settings.embed_backend
            self.retriever = Retriever(self.store, make_embedder(backend))
            self.error = ""
        except Exception as exc:
            self.store = self.retriever = None
            self.error = f"{type(exc).__name__}: {exc}"

    @property
    def ready(self):
        return self.retriever is not None

    def health(self):
        return {
            "ready": self.ready,
            "error": self.error,
            "llm_configured": self.llm.configured,
            "llm_model": settings.llm_name,
            "index": self.store.stats() if self.store else None,
        }

    async def condense(self, question, history):
        transcript = "\n".join(f"{t['role']}: {t['content'][:400]}" for t in history[-4:])
        messages = [
            {"role": "system", "content": prompts.CONDENSE},
            {"role": "user", "content": f"Conversation:\n{transcript}\n\nLast question: {question}\n\nStandalone question:"},
        ]
        try:
            text = (await self.llm.complete(messages, max_tokens=120, temperature=0.0)).strip().strip('"')
        except Exception:
            return question
        text = text.splitlines()[0].strip() if text else ""
        return text if 3 <= len(text) <= 400 else question

    def source_payload(self, number, hit, terms):
        chunk = self.store.chunks[hit.idx]
        doc = self.store.docs[chunk["doc_id"]]
        return {
            "n": number,
            "chunk_id": chunk["id"],
            "doc_id": doc["id"],
            "label": chunk["label"],
            "file": doc["path"],
            "doc_type": doc["doc_type"],
            "product": doc["product"],
            "lang": chunk["lang"],
            "loc": chunk["loc"],
            "page": chunk["page"],
            "section": chunk["section"],
            "snippet": hit.text[:900],
            "score": round(hit.score, 3),
            "viewable": doc["ext"] == ".pdf",
            "terms": terms,
        }

    async def respond(self, question, history=None):
        started = time.perf_counter()
        question = question.strip()
        history = clean_history(history)
        if not self.ready:
            yield "error", {"message": self.error or "The index is not available."}
            return
        if not self.llm.configured:
            yield "error", {"message": "LLM_BASE_URL is not set. Configure the Apertus endpoint in .env."}
            return
        yield "stage", {"name": "analysing"}
        previous = next((t["content"] for t in reversed(history) if t["role"] == "user"), "")
        lang = detect_query(question, detect_query(previous, "en") if previous else "en")
        standalone = question
        if history:
            probe = analyse(question, self.store, lang)
            if not (probe.keys and len(question.split()) >= 5):
                standalone = await self.condense(question, history)
        analysis = analyse(standalone, self.store, lang)
        analysis.lang = lang
        yield "stage", {"name": "retrieving"}
        tick = time.perf_counter()
        retrieval = await asyncio.to_thread(self.retriever.search, standalone, analysis)
        retrieval_s = time.perf_counter() - tick
        yield "meta", {
            "lang": lang,
            "products": [self.store.lexicon[k] for k in analysis.keys],
            "intents": sorted(analysis.intents),
            "standalone": standalone,
            "retrieval_s": round(retrieval_s, 3),
            "candidates": len(retrieval.hits),
        }
        sources = [self.source_payload(n, hit, analysis.highlight) for n, hit in enumerate(retrieval.hits, start=1)]

        if "price" in analysis.intents:
            text = prompts.PRICE.get(lang, prompts.PRICE["en"])
            if settings.shop_url:
                text = f"{text} {settings.shop_url}"
            yield "status", {"status": "NOT_DOCUMENTED"}
            yield "token", {"text": text}
            yield "sources", {"sources": [dict(s, cited=False) for s in sources[:3]], "cited": []}
            yield "done", self._timings(started, retrieval_s, None, "NOT_DOCUMENTED", text)
            return

        if not retrieval.hits or (not analysis.keys and not retrieval.lexical and retrieval.best_dense < settings.min_dense):
            text = prompts.NO_EVIDENCE.get(lang, prompts.NO_EVIDENCE["en"])
            yield "status", {"status": "NOT_DOCUMENTED"}
            yield "token", {"text": text}
            yield "sources", {"sources": [], "cited": []}
            yield "done", self._timings(started, retrieval_s, None, "NOT_DOCUMENTED", text)
            return

        passages = [prompts.passage(s["n"], s["label"], hit.text) for s, hit in zip(sources, retrieval.hits)]
        messages = [{"role": "system", "content": prompts.SYSTEM}]
        messages += history[-4:]
        messages.append(
            {"role": "user", "content": prompts.user_message(standalone, LANG_NAMES.get(lang, "the language of the question"), passages)}
        )
        yield "stage", {"name": "generating", "sources": len(sources)}
        status, buffer, parts, first_token = None, "", [], None
        try:
            async for piece in self.llm.stream(messages):
                if first_token is None:
                    first_token = time.perf_counter() - started
                if status is None:
                    buffer += piece
                    if "\n" in buffer or len(buffer) > 48:
                        status, rest = split_status(buffer)
                        yield "status", {"status": status}
                        if rest:
                            parts.append(rest)
                            yield "token", {"text": rest}
                    continue
                parts.append(piece)
                yield "token", {"text": piece}
            if status is None:
                status, rest = split_status(buffer)
                yield "status", {"status": status}
                if rest:
                    parts.append(rest)
                    yield "token", {"text": rest}
        except Exception as exc:
            if not parts and status is None:
                try:
                    full = await self.llm.complete(messages)
                    status, rest = split_status(full)
                    parts = [rest]
                    yield "status", {"status": status}
                    yield "token", {"text": rest}
                except Exception as inner:
                    yield "error", {"message": f"LLM request failed: {inner}"}
                    return
            else:
                yield "error", {"message": f"LLM stream interrupted: {exc}"}
                return
        answer = "".join(parts).strip()
        cited = [n for n in cited_numbers(answer) if 1 <= n <= len(sources)]
        if status in ("NOT_DOCUMENTED", "OUT_OF_SCOPE"):
            cited = []
        flagged = [dict(s, cited=s["n"] in cited) for s in sources]
        flagged.sort(key=lambda s: (not s["cited"], s["n"]))
        yield "sources", {"sources": flagged, "cited": cited}
        yield "done", self._timings(started, retrieval_s, first_token, status, answer)

    def _timings(self, started, retrieval_s, first_token, status, answer):
        return {
            "status": status,
            "total_s": round(time.perf_counter() - started, 2),
            "retrieval_s": round(retrieval_s, 2),
            "first_token_s": round(first_token, 2) if first_token else None,
            "model": settings.llm_name,
            "answer": answer,
        }

    async def ask(self, question, history=None):
        result = {"question": question, "status": "ERROR", "answer": "", "sources": [], "cited": [], "meta": {}, "timings": {}}
        async for event, data in self.respond(question, history):
            if event == "meta":
                result["meta"] = data
            elif event == "status":
                result["status"] = data["status"]
            elif event == "token":
                result["answer"] += data["text"]
            elif event == "sources":
                result["sources"], result["cited"] = data["sources"], data["cited"]
            elif event == "done":
                result["timings"] = {k: v for k, v in data.items() if k not in ("answer", "status")}
            elif event == "error":
                result["error"] = data["message"]
        result["answer"] = result["answer"].strip()
        return result
