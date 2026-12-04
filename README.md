# Hack Apertus Basel — Challenge Partner: SFS

`team name`

Template repository for [Hack Apertus](https://hackapertus.ch/) submissions.
Every project keeps the same layout, so organizers and judges find the same
things in the same place.

Submissions must use the v1.5 Apertus model family.
The submission must comply with the [HackApertus T&C](https://hackapertus.ch/terms-and-conditions) and the [model and challenge requirements](https://hackapertus.notion.site/basel-challenges-model-requirements)

## 🎯 The Challenge

SFS Product Knowledge Assistant -
Trusted answers from technical product documentation

## 🔧 Resources & Tools

Check our resources & tools page for detailed information:
[Resources & Tools](https://hackapertus.notion.site/basel-resources-tools)

| Models           | URL                                      |
|------------------|------------------------------------------|
| Apertus v1.5 8B  | [huggingface.co/swiss-ai/Apertus-v1.5-8B](https://huggingface.co/swiss-ai/Apertus-v1.5-8B)  |
| Apertus v1.5 70B | [huggingface.co/swiss-ai/Apertus-v1.5-70B](https://huggingface.co/swiss-ai/Apertus-v1.5-70B) |

## 📂 SFS Dataset

Download: **https://we.tl/t-kNrVE1Boqb4Vxx0g** (zip, 1.05 GB, 819 files; link valid until 10 Dec 2026)

- PDF, Word, Excel and PowerPoint documents in their original format; training videos are provided as transcripts (.txt/.srt).
- Personal and commercial data are blacked out in the documents.
- Read `DISCLAIMER_READ_FIRST.txt` in the zip before use: Hack Apertus use only, no other use without written approval of SFS Group Schweiz AG.
- **Do not commit the documents, extracted text or embeddings to your repository.** Link to this download instead.

### Workshop slides

`slides/SFS_Challenge_DeepDive_2026-12-04.pdf`: the SFS deep-dive deck from Friday (products, dataset walkthrough, gotchas, questions and judging).

### Practice set: training and test questions with golden answers

15 real questions in DE, EN, FR and IT, each with a golden answer, must-have facts, must-not-say facts and the source document + page. They include "not in the documents", out-of-scope and clarifying-question cases.

- `practice_set/SFS_training_set_10.xlsx` (+ `.jsonl`): 10 questions to build and tune your assistant
- `practice_set/SFS_test_set_5.xlsx` (+ `.jsonl`): 5 questions to test it; do not tune on them
- `practice_set/SFS_extra_training_set_10.xlsx` (+ `.jsonl`): 10 more real questions with answers reviewed as correct by SFS experts (no must-have facts or page references)

### Final assessment

SFS keeps a separate final question set that is not shared. At the end of the hackathon, when your bot is ready, you receive the final questions without answers. Run them through your bot and hand the answers (with sources and response time) back to the SFS mentor, who scores them for the final presentation.

## The structure

Keep the files and directories as shown below — don't rename or move them.

| Path | What it is |
| --- | --- |
| `README.md` | The submission requirements |
| `technical_report.md` | The deeper write-up: architecture, evaluation, limitations |
| `challenge_description.md` | Complete Challenge description incl. deliverables 
| `LICENSE` | Apache-2.0 |
| `src/` | Your code |

## Environment

### Run the product lookup

The first milestone includes article-number lookup, normalized product-code/name
search, basic requirement filters, PDF source links, a browser interface and a
JSON API. Everything runs locally; no model endpoint or API key is needed yet.

Use Python 3.10+ with SQLite FTS5 support. From the repository root:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe sfs.py ingest --dataset "C:\path\to\SFS_HackApertus_Basel_2026"
.\.venv\Scripts\python.exe sfs.py serve
```

Open **http://127.0.0.1:8765**. Try `1814780`, `BS-6,1`, or
`fasteners for concrete, 100 mm`. Results show original identifiers, known
attributes, source rows and links to their PDF pages. Identical codes with
different article numbers remain separate records. Blank attributes stay unknown
and cannot satisfy filters.

```powershell
.\.venv\Scripts\python.exe sfs.py search "1814780" --json
.\.venv\Scripts\python.exe sfs.py search "BS-6.1" --length-mm 100
.\.venv\Scripts\python.exe sfs.py stats
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

On macOS/Linux create the environment with `python3 -m venv .venv` and use
`.venv/bin/python` for the remaining commands. On the current development machine,
the ignored portable interpreter `.runtime/python.exe` is also available.

Scope: English product sheets and standalone ranges in the German catalogue.
The local coverage report lists unsupported tables and documents. Source PDFs are
read in place; the generated catalogue and report under `data/` are ignored by
Git. Never commit source documents or extracted data. Set `SFS_DATASET_DIR` or
pass `--dataset` to locate the download; worktrees can discover data in the original
checkout. Use `SFS_DB_PATH` or `--db` to choose the database.

API endpoints: `GET /api/search?q=1814780`, `GET /api/stats`, and source links
returned by search. Optional search parameters: `length_mm`, `substrate`,
`material`, `limit` (1–100), and `offset`. The server binds to the local machine.
See [technical_report.md](technical_report.md) for validation and offline setup.

### Future model environment

- Include instructions for running the project in your technical report.
- Use the following environment variables:
```
LLM_NAME — name and version of the model
LLM_BASE_URL — endpoint base URL
LLM_API_KEY — your API key
```

## 📦 Submission Requirements & Deliverables

The submission must:
1. follow the template repo and include all prerequisite files and definitions
2. run end-to-end when judges try to run it

### Git repo (URL)
- Create your repo from this template (**Use this template**).
- Keep the layout as it is: don't rename or move its files.
- Set the repo to PUBLIC (Settings --> Collaborators --> Manage Visibility)
- Submit the URL of YOUR Git repo.

### Technical Report (pdf)
- Update [technical_report.md](technical_report.md) in this repository with all the details for your submission.
- Upload a pdf of your technical report to the root of the repo, named as `TeamName_Report.pdf`.
- Format: pdf, max. 6 pages w/o references
- Submit the pdf of the technical report.

### Demo video (URL)
- Max. 2 min demo video of your prototype
- Add the link to the **Demo** field at the top of [technical_report.md](technical_report.md)
- Submit the URL of the video.

### Pitch deck (pdf)
- Max. 10 slides

## Getting started

1. Click **Use this template** to create your own repository.

## License

All Hack Apertus projects are open-sourced. Please check our Terms & Conditions for specific licensing details (6. What you build is open source): https://hackapertus.ch/terms-and-conditions

## Support

### FAQ
💡 https://hackapertus.ch/faq

### Contact

💬 In case you have questions, join the conversation on Discord. Alternatively, send an email to “hello@hackapertus.ch”.
