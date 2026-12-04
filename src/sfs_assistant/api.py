import json
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import prompts
from .config import settings
from .engine import Engine

STATIC = Path(__file__).parent / "static"
engine = None


@asynccontextmanager
async def lifespan(app):
    global engine
    engine = Engine()
    yield


app = FastAPI(title="SFS Product Knowledge Assistant", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class Turn(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[Turn] = []


def sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    return engine.health()


@app.get("/api/examples")
def examples():
    return prompts.EXAMPLES


@app.post("/api/chat")
async def chat(request: ChatRequest):
    history = [t.model_dump() for t in request.history]

    async def events():
        async for event, data in engine.respond(request.message, history):
            yield sse(event, data)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/ask")
async def ask(request: ChatRequest):
    result = await engine.ask(request.message, [t.model_dump() for t in request.history])
    return JSONResponse(result)


def resolve(doc_id):
    if engine is None or not engine.ready or doc_id not in engine.store.docs:
        raise HTTPException(404, "Document not found")
    root = settings.docs_dir.resolve()
    path = (root / engine.store.docs[doc_id]["path"]).resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(404, "Document file not available")
    return path


@lru_cache(maxsize=96)
def render(path, page, terms, zoom):
    import pymupdf as fitz

    with fitz.open(path) as pdf:
        if page < 1 or page > pdf.page_count:
            raise IndexError(page)
        target = pdf[page - 1]
        budget = 80
        for term in terms:
            for rect in target.search_for(term):
                if budget <= 0:
                    break
                target.add_highlight_annot(rect)
                budget -= 1
        return target.get_pixmap(matrix=fitz.Matrix(zoom, zoom), annots=True).tobytes("png")


@app.get("/api/page/{doc_id}/{page}.png")
def page_image(doc_id: int, page: int, terms: str = Query(""), zoom: float = Query(1.6, ge=0.8, le=3.0)):
    path = resolve(doc_id)
    if path.suffix.lower() != ".pdf":
        raise HTTPException(400, "Only PDF pages can be rendered")
    wanted = tuple(t for t in dict.fromkeys(x.strip() for x in terms.split("|")) if t)[:10]
    try:
        data = render(str(path), page, wanted, round(zoom, 1))
    except IndexError:
        raise HTTPException(404, "Page not found")
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/file/{doc_id}")
def original(doc_id: int):
    path = resolve(doc_id)
    return FileResponse(path, filename=path.name, content_disposition_type="inline")
