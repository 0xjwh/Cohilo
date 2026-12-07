"""Portfolio endpoints used by the deployed browser workspace."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .repository import DraftConflict


class PlanEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    quantity: int | float | None
    unit_price: int | float | None


class DraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0)
    draft: dict[str, dict[str, PlanEntry]]


class SavedDraft(DraftRequest):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


Fingerprint = Annotated[str, Query(pattern=r"^[0-9a-f]{64}$")]


def create_router(repository):
    router = APIRouter(prefix="/portfolio/api", tags=["Portfolio"])

    @router.get("/portfolio")
    @router.head("/portfolio", include_in_schema=False)
    def snapshot():
        return repository.snapshot()

    @router.get("/draft", response_model=SavedDraft)
    def draft(fingerprint: Fingerprint):
        try:
            return repository.get_draft(fingerprint)
        except KeyError as exc:
            raise HTTPException(404, exc.args[0]) from exc

    @router.put("/draft", response_model=SavedDraft)
    def save(fingerprint: Fingerprint, request: DraftRequest):
        try:
            return repository.save_draft(fingerprint, request.revision, request.model_dump()["draft"])
        except DraftConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router
