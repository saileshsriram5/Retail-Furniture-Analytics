from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from collections import Counter

from app import data, rag
from app.config import get_settings
from app.llm import analyze_sku, summarize_overall

settings = get_settings()
STATIC_DIR = Path(__file__).parent.parent / "static"

# Populated on startup.
_state: dict = {
    "returns": [],       # list[Return]
    "aggregates": {},    # sku -> SkuAggregate
    "analyses": {},      # sku -> verdict dict
    "store_rate": 0.0,
    "summary": {},       # overall trend analysis + recommendations
    "error": None,
}


def _monthly_counts(returns) -> list:
    """[(YYYY-MM, count), ...] sorted by month — feeds the trend summary."""
    counts = Counter(r.return_date[:7] for r in returns if r.return_date)
    return sorted(counts.items())


async def build() -> None:
    returns, aggregates, store_rate = data.load()
    rag.reset()
    rag.index(returns)

    analyses = {}
    for sku, agg in aggregates.items():
        analyses[sku] = await analyze_sku(agg, store_rate)

    summary = await summarize_overall(
        aggregates, analyses, store_rate, _monthly_counts(returns)
    )

    _state.update(
        returns=returns,
        aggregates=aggregates,
        analyses=analyses,
        store_rate=store_rate,
        summary=summary,
        error=None,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await build()
    except Exception as exc:  # noqa: BLE001 - surface via /status, don't crash boot
        _state["error"] = str(exc)
    yield


app = FastAPI(title="Furniture Return Analytics", lifespan=lifespan)


class SearchRequest(BaseModel):
    query: str


@app.get("/returns")
def list_returns():
    """Every return row, joined with its SKU's diagnosis + recommendation."""
    rows = []
    for r in _state["returns"]:
        a = _state["analyses"].get(r.sku, {})
        agg = _state["aggregates"].get(r.sku)
        rows.append(
            {
                "id": r.id,
                "sku": r.sku,
                "product_name": r.product_name,
                "reason": r.reason,
                "carrier": r.carrier,
                "route": r.route,
                "days_after_delivery": r.days_after_delivery,
                "return_date": r.return_date,
                "comment": r.comment,
                "disposition": r.disposition,
                "return_rate": round(agg.return_rate, 3) if agg else None,
                "category": a.get("category"),
                "priority": a.get("priority"),
                "diagnosis": a.get("diagnosis"),
                "recommendation": a.get("recommendation"),
            }
        )
    return {"store_rate": round(_state["store_rate"], 3), "returns": rows}


@app.post("/search")
def search(req: SearchRequest):
    matches = rag.search(req.query, settings.top_k)
    return {"matches": [m.__dict__ for m in matches]}


@app.get("/metrics")
def metrics():
    """Overall trend analysis + recommendations for the Metrics tab."""
    return {
        "store_rate": round(_state["store_rate"], 3),
        "total_returns": len(_state["returns"]),
        "sku_count": len(_state["aggregates"]),
        "monthly": _monthly_counts(_state["returns"]),
        "summary": _state["summary"],
    }


@app.get("/status")
def status():
    return {
        "rows": len(_state["returns"]),
        "skus": len(_state["aggregates"]),
        "store_rate": round(_state["store_rate"], 3),
        "analysis_enabled": bool(settings.anthropic_api_key),
        "error": _state["error"],
    }


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")
