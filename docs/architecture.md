# Architecture

```mermaid
flowchart LR
    subgraph Build["Build time (ingest)"]
        D["SFS documents<br/>PDF, DOCX, XLSX, PPTX, SRT/TXT"] --> P["Parsers<br/>row-aware PDF tables,<br/>sheet rows with column letters"]
        P --> C["Chunker<br/>header-repeating table chunks,<br/>language filter, dedupe"]
        C --> L["Product-code lexicon<br/>BS-6,1 = BS-6.1"]
        C --> E["bge-m3 embeddings"]
        C --> F["SQLite FTS5<br/>BM25 + code tokens"]
        E --> I[("Index<br/>vectors.npy + index.sqlite")]
        F --> I
        L --> I
    end
    subgraph Run["Runtime (serve)"]
        Q["Question + chat history"] --> A["Analysis<br/>language, product codes,<br/>intent, glossary terms"]
        A --> R["Hybrid retrieval<br/>BM25 + dense, exact-product boost,<br/>language and recency rules"]
        I --> R
        R --> G{"Evidence gate<br/>price rule, no-hit rule"}
        G -->|documented| M["Apertus v1.5<br/>numbered sources, STATUS line"]
        G -->|not documented| N["Fixed not-documented answer<br/>DE, EN, FR, IT"]
        M --> S["Streaming answer<br/>citations [n] mapped to document + page"]
        N --> S
        S --> U["Web UI<br/>chat + source viewer with highlighted PDF page"]
    end
```

## Components

| Component | Where | Role |
| --- | --- | --- |
| `ingest/loaders.py` | build | Reads PDF, DOCX, XLSX, PPTX, SRT and TXT into page-level blocks |
| `ingest/chunking.py` | build | Splits blocks into chunks, repeats table headers, detects section headings |
| `ingest/pipeline.py` | build | Dedupes files and chunks, filters multilingual declarations, embeds, writes the index |
| `store.py` | both | Index writer and reader (SQLite FTS5 plus a float16 vector matrix) |
| `retrieve.py` | runtime | Query analysis, hybrid search, boosts, per-product coverage, same-material expansion |
| `engine.py` | runtime | Orchestration, evidence gate, status parsing, citation mapping, timings |
| `api.py` | runtime | FastAPI app: SSE chat, JSON ask, page rendering, original file access |
| `static/` | runtime | Dependency-free web UI |
| `cli.py`, `evaluate.py` | both | `ingest`, `serve`, `ask`, `batch`, `evaluate`, `stats` |
