# Technical report - SFS Product Lookup

- **Challenge partner:** SFS
- **Challenge:** SFS Product Knowledge Assistant - Trusted answers from technical product documentation
- **Event:** Hack Apertus Basel, 4-5 December 2026
- **Team and members:** To be supplied by the project owner
- **Demo video:** Not recorded
- **Status:** Exact lookup verified in Edge. First live training benchmark completed. Final evaluation pending.

## 1. Summary

The prototype converts explicitly labelled product-range tables into a local
SQLite catalogue. Users search by article number, product code/name or basic
requirements. Results retain original identifiers, known attributes and supporting
document/page references. The browser interface, CLI and JSON API now include an
Apertus v1.5 assistant: it plans catalogue searches, retrieves evidence and writes
answers/comparisons. The local deployment uses Keera. Credentials live in ignored
configuration. Direct lookup remains available offline.

The initial build contains **579 distinct article/code records** from **56 of 58
scanned PDFs**: 57 English product-sheet PDFs and one German catalogue. The overview
and consolidated tools document have no supported rows. Five German catalogue
tables are skipped with warnings. These are coverage counts, not accuracy scores.

## 2. Architecture

The entry point is [sfs.py](sfs.py). Code is under [src/sfs_lookup](src/sfs_lookup):

1. `extract.py` uses PyMuPDF word coordinates to locate the product-code and
   article-number columns in standalone ranges. It supports multiple tables on a
   page and excludes combination tables. English material cells and labelled
   substrate rows are extracted separately, with their own page references.
2. `catalogue.py` builds SQLite products, identifier indexes and an FTS5 text
   index. Records retain source rows, attribute evidence and conflicts. A staging
   database is built before replacing the active catalogue.
3. Search prioritizes exact article numbers, normalized codes/families, then
   text/requirements. Case, decimal commas/points, multiplication signs and code
   spacing are normalized only for matching. Original spellings are displayed.
4. Requirement searches support one exact length in mm, one substrate and material
   substring matching. Conditions use AND. Unknown or conflicting values cannot
   satisfy filters. Range or exclusion language requests clarification.
5. `server.py` supplies responsive HTML and JSON endpoints using the standard
   Python HTTP library. Requests open read-only SQLite connections. The PDF route
   permits only referenced documents within the configured dataset. Page links
   use one-based PDF page indexes, not inferred printed page labels.
6. `llm.py` reads JSONC configuration or the prescribed environment variables and
   calls the configured Apertus chat-completions endpoint using the standard
   library. It rejects non-Apertus-v1.5 model IDs, mismatched returned model names,
   incomplete responses and unexpected endpoint redirects.
7. `assistant.py` orchestrates two Apertus calls: a bounded search plan, then answer
   synthesis from retrieved evidence. Only supported catalogue filters can execute.
   Each paragraph declares facts and citations; field values, product identities
   and supporting source IDs are checked against the retrieved records. Source
   URLs are constructed by the application. There is no closed-model fallback.

Assistant responses use a single bordered card containing product headings in
`Product title - Common name` format, the answer, article identifiers and
collapsible supporting evidence. Common names use the indexed category, refined
only by an explicit fastener noun in the description's subject; absent categories
remain "Common name unknown". This is presentation logic, not additional model
inference. Lookup cards use the same heading format. Citations are preserved.

The record identity is **article number plus normalized product code**. Different
article numbers remain distinct even if their codes match across document
editions. Contradictory attributes on the same identity are shown and excluded
from filters. Blank/merged cells are never forward-filled. A dimension in a code
is not used to fill a blank length cell. Complex assembly dimensions remain unknown.

### Target architecture

The lookup supports **a) on-premise** and **b) air-gapped runtime**. For the full
assistant, deploy Apertus in the same permitted environment and configure its
local/private endpoint. AI mode sends the question and bounded retrieved records
and source excerpts to that model service; direct lookup has no outbound calls.
There are no external fonts, CDN assets or telemetry. The application binds to
`127.0.0.1`; authentication and production network hosting are outside this scope.
Operator-selected remote infrastructure must independently satisfy the target
on-premise, air-gapped or sovereign Swiss deployment requirements.

Setup requires Python 3.10+ with SQLite FTS5 and `PyMuPDF==1.26.7` from
[requirements.txt](requirements.txt). PyMuPDF is used for ingestion; ordinary
lookup uses the standard library and SQLite. Review PyMuPDF's AGPL/commercial
licensing before redistributing a packaged application.

## 3. Use of Apertus

The integration uses Apertus v1.5 for the core product-question answering and
comparison task. Prompts are versioned as `PLANNER_PROMPT` and `ANSWER_PROMPT` in
[assistant.py](src/sfs_lookup/assistant.py). Temperature is 0; output budgets are
900 tokens for planning and 2600 for answers. A question can request up to four
queries with six records each. Context above 100,000 characters requires a narrower
question. Truncated retrieval is disclosed. No fine-tuning, embeddings, reranker
or automatic model judge is integrated.

Settings live in the ignored `config/apertus.local.jsonc`, with a tracked example
at [config/apertus.example.jsonc](config/apertus.example.jsonc). In the example the API token and
base URL are blank and marked `//TODO`. `LLM_NAME`, `LLM_BASE_URL` and `LLM_API_KEY`
override the file settings. The model endpoint must provide `POST /chat/completions`
beneath its base URL, normally ending in `/v1`. An auth-free internal endpoint can
leave the token empty. No proprietary AI SDK or closed-model service is required.

Serving guidance comes from the
[official Apertus v1.5 model card](https://huggingface.co/swiss-ai/Apertus-v1.5-8B).
Use the compatible Swiss AI serving stack described there and record its exact
version/checkpoint. The application does not download weights or install the model
server. Unit tests use a simulated endpoint. The training benchmark used the
configured Keera gateway. See section 5 for observed performance.

### Model disclosure and eligibility requirements

- **Development:** OpenAI Codex coding assistant, used for implementation,
  debugging, tests and documentation. The exact model identifier/version has not
  been recorded in project metadata and must be confirmed before submission.
- **Core runtime model configuration:** The local integration selects Apertus v1.5 8B
  (`apertus-v1-5-8b`) through the CSCS Keera gateway at `https://gateway.keera.ch/api/v1`
  for query planning and evidence-grounded answers. The self-hosted template uses `swiss-ai/Apertus-v1.5-8B`.
  Live runs reported the requested 8B service identifier. Record the underlying checkpoint/revision, quantization and
  serving software/version before submission.
- **Deterministic lookup:** No AI model required for extraction or direct search.
- **Supporting/evaluation models:** None currently integrated. Record every future
  model's exact version and role. Automatic model judges must be open-weights.

Development may use closed models, but the final application runtime must not use
closed models or proprietary AI APIs. Supporting runtime models must have publicly
downloadable weights and be self-hostable. The completed application, including
its model serving stack, must retain on-premise, air-gapped or sovereign Swiss
cloud deployability. Apertus must perform the core AI task; a decorative or optional
call is insufficient. Rules 1, 3, 5 and 6 are award-eligibility gates.

These project-wide requirements are also stored in
[the persistent eligibility rule](.cursor/rules/apertus-eligibility.mdc).

## 4. Data

The source is the downloaded `SFS_HackApertus_Basel_2026` event dataset. The
[official download](https://we.tl/t-kNrVE1Boqb4Vxx0g) was advertised as valid through
10 December 2026. Read the included terms before use.

Ingestion covers English product-sheet PDFs and German standalone catalogue
ranges. French/Italian catalogues, declarations, approvals, warranties, Word,
Excel, PowerPoint, images and transcripts are not indexed in this milestone.
The two ten-question training sets informed development. The five held-out
questions remain reserved for the final evaluation.

Documents are read in place. The catalogue and detailed coverage report live under
`data/`. Source datasets, extracted data, temporary renders and runtimes are
excluded by [.gitignore](.gitignore). The dataset is restricted to this event and
its directly related follow-up events; it is not covered by the code license.
Follow its retention/deletion terms. AI mode sends the question and bounded
retrieved records/source excerpts to the operator-configured model endpoint.
Use an authorized deployment; the app does not upload the full document set.

## 5. Validation and limitations

Automated tests use synthetic PDFs and simulated HTTP responses.
They check exact identifiers,
normalization, packing-versus-length column separation, blank dimensions,
multiple tables, combined filters, absent identifiers, conflicting source values,
input validation, HTTP responses, HTML escaping and source-route confinement.
Assistant tests cover both inference phases, comparisons, no-match abstention,
clarifications, filter validation, invented facts/citations, empty-token settings,
model-ID checks, authentication failure, missing configuration and cross-origin POSTs.

A local audit checked all 579 records: exact article queries returned their
indexed variants and each code/article occurred on the cited PDF page. For 507
records with an unambiguous dimensional code and extracted length, those dimensions
agreed. No discrepancies were found in these checks. This is a consistency audit,
not independent SFS expert validation. Representative tables were also rendered
for visual inspection.

### First live training benchmark

Run `scripts/training_baseline.py --output data/evaluation/new-run.jsonl` with
the project interpreter. Only the question is passed to the assistant. Each
local result includes the reference, generated answer or error, sources and elapsed
time. Use a new filename for each run. The two training files contain 20 unique IDs.

The initial run produced 12 errors, seven clarifications that echoed the input,
one out-of-scope response and zero sourced answers. Mean time was 465 ms.
After the first changes, four responses contained citations, ten returned errors,
five asked for clarification and one was out of scope. Mean time was 470 ms,
including failed requests. These counts describe response behavior. Each answer
still needs review against the reference facts.

Plain article identification now reads the exact SQLite record. In Edge the
known article returned its product and the unknown article produced no match.
The linked product-sheet pages for the sleeve and a BS-6,1 variant were checked
against the article rows. Product-sheet range citations include the language,
version, page and section. Basic named-system comparisons retrieve the English
overview header by column. Apertus selects a distinguishing heading for each
requested system. The application validates that selection and displays the
method and alternative configurations with their page evidence.

Priority gaps from the training runs:

1. The planner often echoes the question, supplies an empty filter, or mixes
   clarification with a proposed search. Price, stock and design requests need
   appropriate redirects. A compatibility clarification must ask for the missing identifiers.
2. Article lookup and the overview header do not supply installation instructions,
   combination tables, or declared performance. Add page retrieval, retaining the
   conditions for each table value. Keep edition-specific article numbers distinct.
3. Assess answer completeness independently of the presence of a citation. For
   example, the identification response gives the code but omits the packing unit,
   and the overview comparison does not cover the catalogue's application guidance.

Limitations:

- Coverage is partial; the local report lists unsupported tables and documents
  without extracted rows. OCR for image-only PDFs is not implemented.
- Material/substrate extraction uses the English sheet layout. Catalogue-only
  products commonly have unknown material/substrate values.
- Length and thread length are supported where explicitly labelled. Diameter,
  coatings, loads, approvals, installation conditions and complex assembly
  dimensions are not structured filters yet.
- Merged cells stay unknown even when a reader could infer a shared value.
- Product-name search is FTS matching. Requirement parsing supports a small
  vocabulary and exact lengths. Apertus can translate questions into those filters,
  with limited English and German training coverage. French and Italian quality
  require further evaluation.
- Structured fact/citation checks validate references and declared values, not
  full semantic entailment of prose or preservation of every user constraint.
  Generated answers still require evaluation and source review.
- Matching a documented record does not establish suitability for an engineering
  application. Review source conditions, currency and combinations.
- Hidden-set performance and deployment eligibility have yet to be verified.

## 6. Reproducibility

From the repository root on Windows:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe sfs.py ingest --dataset "C:\path\to\SFS_HackApertus_Basel_2026"
.\.venv\Scripts\python.exe sfs.py search "1814780" --json
.\.venv\Scripts\python.exe sfs.py search "BS-6.1" --length-mm 100
.\.venv\Scripts\python.exe sfs.py search "fasteners for concrete, 100 mm"
.\.venv\Scripts\python.exe sfs.py serve --port 8765
```

Open `http://127.0.0.1:8765`. Run tests with:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

On macOS/Linux use `python3 -m venv .venv`, then `.venv/bin/python`. No GPU, model,
API key or random seed is required for direct lookup. Apertus questions require a
configured model service. Development validation used Python 3.11.9 on
Windows x64 and PyMuPDF 1.26.7. This host has an ignored portable interpreter at
`.runtime/python.exe` because the previously installed Python paths were broken;
it is not required on other machines.

Pass `--dataset`, or set `SFS_DATASET_DIR`, to locate the download. Data in the
project or its original Git checkout is discovered automatically. `--db` on each
subcommand, or `SFS_DB_PATH`, chooses the database. `ingest --sheets-only` omits the
German catalogue. `stats` prints the detailed local build report. Defaults are
`data/catalogue.sqlite3` and `data/catalogue.report.json`. Rebuild when documents
change; there is no incremental watcher.

For an air-gapped installation, download compatible wheels on a connected machine
with `python -m pip download --dest wheels -r requirements.txt`. Transfer the code,
wheels and authorized dataset, then install with
`python -m pip install --no-index --find-links wheels -r requirements.txt`.
No external connection is needed to ingest, search or serve after setup.
For air-gapped AI answers, also transfer the authorized Apertus weights and serving
dependencies to an internal model host and configure that endpoint.

To enable AI answers, create/edit `config/apertus.local.jsonc` from the example and
fill the `//TODO` base URL/token fields. Leave `api_key` empty for an auth-free
internal model service. Start the normal server and open `/assistant`, or run:

```powershell
.\.venv\Scripts\python.exe sfs.py ask "What is article 1814780?" --json
```

The default home page is the Apertus assistant; `/lookup` is the direct catalogue
tool. `POST /api/ask` accepts JSON containing `question`. Answers include cited
paragraphs, checked fact declarations, selected records and retrieval counts.
Missing configuration/authentication returns HTTP 503; rejected model output
returns HTTP 502; invalid requests return HTTP 400. No other model is a fallback.

The API is `GET /api/search?q=...`, with optional `length_mm`, `substrate`,
`material`, `limit` and `offset`. Invalid constraints return HTTP 400.
`GET /api/stats` returns build counts and scope. Search returns a total count,
paginated product records, evidence and source URLs with PDF page anchors.

## License and references

Code follows [LICENSE](LICENSE); the SFS dataset retains its own event terms.
This report follows the template's CC-BY-4.0 notice. See
[challenge_description.md](challenge_description.md) and [README.md](README.md)
for challenge scope and remaining submission requirements.
