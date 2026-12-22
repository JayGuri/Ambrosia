"""/api/forecast — the public model card for the flood-forecast model."""

from __future__ import annotations

import json

from fastapi import APIRouter

from app.config import BACKEND_DIR
from app.errors import ApiError

router = APIRouter(prefix="/forecast", tags=["forecast"])
MODEL_CARD = BACKEND_DIR / "ml" / "artifacts" / "model_card.json"


@router.get("/model")
def model_card() -> dict:
    if not MODEL_CARD.exists():
        raise ApiError(503, "model_unavailable", "The forecast model has not been trained on this server yet.")
    card = json.loads(MODEL_CARD.read_text(encoding="utf-8"))
    from app.services.forecast.features import FEATURES  # lazily: pandas is slow to import

    labels = {f.name: f.label for f in FEATURES}
    card["features"] = [{"name": n, "label": labels.get(n, n)} for n in card.get("features", [])]
    return card
