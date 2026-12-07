"""HTTP contract for version-pinned research context."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel, Field

from research_workspace.api.common import Command

from .evidence import MissingReading, ResearchContext, UnverifiedReading


class LinkRequest(Command):
    hub_id: str = Field(pattern=r"^ih_[a-f0-9]{24}$")
    revision: int = Field(ge=1, le=2_147_483_647)


class EvidenceLink(LinkRequest):
    title: str
    url: str
    author: str | None
    summary: str
    weight: int | None
    weight_reason: str | None
    linked_at: datetime
    role: Literal["attributed_context"]


class EvidenceLinks(BaseModel):
    links: list[EvidenceLink]


RecordId = Annotated[str, Path(pattern=r"^[a-f0-9]{24}$")]
HubId = Annotated[str, Path(pattern=r"^ih_[a-f0-9]{24}$")]
Revision = Annotated[int, Path(ge=1, le=2_147_483_647)]


def router(context: ResearchContext):
    api = APIRouter(prefix="/api/valuation/records/{record_id}/hub-links", tags=["Research context"])

    def result(operation, *args):
        try:
            return {"links": [pin.attribution() for pin in operation(*args)]}
        except MissingReading as exc:
            raise HTTPException(404, detail=str(exc)) from exc
        except UnverifiedReading as exc:
            raise HTTPException(409, detail=str(exc)) from exc

    @api.get("", response_model=EvidenceLinks)
    def list_links(record_id: RecordId):
        return result(context.list_links, record_id)

    @api.post("", response_model=EvidenceLinks)
    def link(record_id: RecordId, selection: LinkRequest):
        return result(context.pin, record_id, selection.hub_id, selection.revision)

    @api.delete("/{hub_id}/{revision}", response_model=EvidenceLinks)
    def unlink(record_id: RecordId, hub_id: HubId, revision: Revision):
        return result(context.unpin, record_id, hub_id, revision)

    return api
