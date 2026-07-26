# Furniture Return Analytics — MVP Plan

A small tool for furniture retailers that takes customer return records and, for
each one, shows a **root-cause diagnosis** and a **recommendation** — telling
apart shipping/handling problems from quality defects from listing/expectation
problems.

Modeled on the "Hearth & Home Furnishings" walkthrough: the sample data is built
so the three signature findings fall out (carrier-damage sofa, durability-defect
bed frame, expectation-mismatch dining set).

## Core UI (what you asked for)

One small HTML/CSS page: a **table of all customer returns**. Each row shows the
return's details **plus its diagnosis and recommendation** side by side:

```
Product / SKU        Reason        Days  Comment                    Diagnosis            Recommendation
Gray Sectional       Damaged        2    "corner bracket broken"    Logistics (carrier)  Switch NE-Route-3 carrier / re-crate
Queen Bed Frame      Not Working   26    "wobbles after weeks"      Quality defect ⚠     Flag to manufacturer — possible bad batch
6-pc Dining Set      Diff. Than…    9    "too big for my room"      Expectation gap      Add dimensions + room-scale visual to listing
...
```

- Color/label the diagnosis category so patterns are scannable (e.g. defect rows
  flagged as higher priority).
- Optional: click a row to expand full comment + the numbers behind the call.
- Plain HTML + a little CSS. No framework.

## How the diagnosis + recommendation are produced

Root cause lives at the **SKU level** (it's a pattern across many returns, not a
single row). So the backend aggregates each SKU's returns — return rate vs. store
average, reason mix, timing cluster, carrier/route concentration, representative
comments — and Claude produces a diagnosis + recommendation + priority per SKU.
Each return row in the table then displays its SKU's diagnosis/recommendation.

Without `ANTHROPIC_API_KEY`, the table still renders with the aggregated stats
(no written narrative) — so the app runs end-to-end with no key.

## Same tech stack as the previous project

| Layer | Choice | Role |
|---|---|---|
| API | FastAPI + uvicorn | endpoints + serves the UI |
| Config | pydantic-settings | `.env` (model, data path) |
| Vector store | Chroma + local MiniLM (CPU) | semantic search over comments |
| LLM | Claude (`claude-opus-4-8`) | per-SKU diagnosis + recommendation |
| UI | one static `index.html` + CSS | the returns table |

`requirements.txt` and `.venv` are reused unchanged (identical dependencies).

## Sample data — `data/returns.csv`

~30-40 rows across ~5 SKUs. Fields:

`sku, product_name, reason, carrier, route, days_after_delivery, comment, disposition`

Reason codes: Fit Inaccuracy · Different Than Described · Item Damaged · Not
Working As Intended · Arrived Late · Wrong Item Sent.

Engineered patterns:
- **SECT-GRY-LF** — damage comments, clustered day 2-3, almost all one
  carrier/route → **logistics**.
- **BED-Q-WAL** — "wobbles after weeks," clustered day 25-28 → **quality defect**
  (higher priority).
- **DINE-6PC-OAK** — "too big for my room" → **listing/expectation** gap.
- 1-2 "normal" SKUs for contrast.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /` | the UI (returns table) |
| `GET /returns` | all return rows, each joined with its SKU's diagnosis + recommendation |
| `POST /search` | semantic search across comments (Chroma) |
| `GET /status` | rows loaded, SKU count, whether Claude is enabled |
| `GET /health` | liveness |

## Files (intentionally small)

```
app/
  main.py       FastAPI: load CSV, build analyses, endpoints, serve UI
  config.py     settings
  data.py       load returns.csv; per-SKU aggregation
  rag.py        Chroma over comments (reused pattern)
  llm.py        Claude diagnosis + recommendation per SKU
data/returns.csv    seeded sample (Hearth & Home)
static/index.html   the returns table (HTML + CSS)
requirements.txt / .venv    unchanged
.env.example
```

## To confirm before I build

1. **Deletion:** OK to delete the old app (`app/`, `static/`, `docs/`,
   `README.md`, `.env.example`) but keep `.venv`, `requirements.txt`, and this
   `PLAN.md`? Irreversible — no git here.
2. Diagnosis/recommendation computed **per SKU** and shown on each return row
   (as above) — good, or do you want each row analyzed independently?
