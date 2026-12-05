# Technical report - SFS Product Lookup

- **Challenge partner:** SFS
- **Challenge:** SFS Product Knowledge Assistant - Trusted answers from technical product documentation
- **Event:** Hack Apertus Basel, 4-5 December 2026
- **Team and members:** David Bonaccorsi, Emanuel Bumbuta, Victor Iojiban
- **Demo video:** Not recorded
- **Status:** First milestone: local product lookup with document evidence

## 1. Summary

The prototype converts explicitly labelled product-range tables into a local
SQLite catalogue. Users search by article number, product code/name or basic
requirements. Results retain original identifiers, known attributes and supporting
document/page references. A browser interface, CLI and JSON API share the same
search implementation. This milestone supplies the evidence layer for a later
Apertus assistant; it does not call a language model.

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

The record identity is **article number plus normalized product code**. Different
article numbers remain distinct even if their codes match across document
editions. Contradictory attributes on the same identity are shown and excluded
from filters. Blank/merged cells are never forward-filled. A dimension in a code
is not used to fill a blank length cell. Complex assembly dimensions remain unknown.

### Target architecture

The application supports **a) on-premise** and **b) air-gapped runtime**. Documents,
derived data, database and HTTP service stay on the host. There are no outbound
runtime calls, telemetry, external fonts or CDN assets. The HTTP bind address is
`127.0.0.1`. Authentication and production network hosting are outside this scope.

Setup requires Python 3.10+ with SQLite FTS5 and `PyMuPDF==1.26.7` from
[requirements.txt](requirements.txt). PyMuPDF is used for ingestion; ordinary
lookup uses the standard library and SQLite. Review PyMuPDF's AGPL/commercial
licensing before redistributing a packaged application.

## 3. Use of Apertus

**Not integrated yet.** No endpoint, model weights or credentials are required for
this milestone. The project is not yet a complete Apertus-based submission.

The next stage can use Apertus v1.5 to translate multilingual requests into
validated search filters. Product facts must come from the catalogue with their
evidence. Endpoint integration, prompts, multilingual answer generation and
abstention evaluation remain future work. The prescribed environment variables
`LLM_NAME`, `LLM_BASE_URL` and `LLM_API_KEY` are reserved for that stage and are
not read by the current implementation.

## 4. Data

The source is the downloaded `SFS_HackApertus_Basel_2026` event dataset. The
[official download](https://we.tl/t-kNrVE1Boqb4Vxx0g) was advertised as valid through
10 December 2026. Read the included terms before use.

Ingestion covers English product-sheet PDFs and German standalone catalogue
ranges. French/Italian catalogues, declarations, approvals, warranties, Word,
Excel, PowerPoint, images and transcripts are not indexed in this milestone.
The practice training and held-out question sets were not used for tuning or
scoring this lookup implementation.

Documents are read in place. The catalogue and detailed coverage report live under
`data/`. Source datasets, extracted data, temporary renders and runtimes are
excluded by [.gitignore](.gitignore). The dataset is restricted to this event and
its directly related follow-up events; it is not covered by the code license.
Follow its retention/deletion terms. Document contents are not sent to an external
service by this application.

## 5. Validation and limitations

Ten automated tests use synthetic PDFs only. They check exact identifiers,
normalization, packing-versus-length column separation, blank dimensions,
multiple tables, combined filters, absent identifiers, conflicting source values,
input validation, HTTP responses, HTML escaping and source-route confinement.

A local audit checked all 579 records: exact article queries returned their
indexed variants and each code/article occurred on the cited PDF page. For 507
records with an unambiguous dimensional code and extracted length, those dimensions
agreed. No discrepancies were found in these checks. This is a consistency audit,
not independent SFS expert validation. Representative tables were also rendered
for visual inspection.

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
  vocabulary and exact lengths, not general multilingual semantic understanding.
- Matching a documented record does not establish suitability for an engineering
  application. Review source conditions, currency and combinations.
- No practice-set accuracy, latency benchmark, Apertus evaluation or final
  hackathon assessment is claimed.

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
API key or random seed is required. Development validation used Python 3.11.9 on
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

The API is `GET /api/search?q=...`, with optional `length_mm`, `substrate`,
`material`, `limit` and `offset`. Invalid constraints return HTTP 400.
`GET /api/stats` returns build counts and scope. Search returns a total count,
paginated product records, evidence and source URLs with PDF page anchors.

## License and references

Code follows [LICENSE](LICENSE); the SFS dataset retains its own event terms.
This report follows the template's CC-BY-4.0 notice. See
[challenge_description.md](challenge_description.md) and [README.md](README.md)
for challenge scope and remaining submission requirements.
