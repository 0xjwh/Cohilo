from fastapi import APIRouter, Response
from pydantic import Field

from research_workspace.api.common import Command

from .domain.engine import configurations, save_configuration
from .domain.proposal import propose
from .domain.server import refresh_many


class Proposal(Command):
    intent: str
    url: str | None = None


class SaveWatch(Command):
    definition: dict
    id: str | None = Field(None, min_length=1)
    revision: str | None = Field(None, min_length=1)


class Refresh(Command):
    id: str | None = None


class Position(Command):
    id: str
    x: int
    y: int


class Acknowledge(Command):
    id: int


def router(store):
    api = APIRouter(prefix="/dashboard/api", tags=["Dashboard"])

    @api.get("/board")
    def board() -> dict:
        store.check_calendar()
        return store.board()

    @api.get("/configurations")
    def definitions() -> dict:
        return {"configurations": configurations(store)}

    @api.get("/changes")
    def changes(id: str) -> dict:
        return {"changes": store.changes(id)}

    @api.get("/history")
    def history(id: str) -> dict:
        return {"history": store.history(id)}

    @api.post("/configurations/propose")
    def proposal(body: Proposal) -> dict:
        return propose(body.url, body.intent)

    @api.post("/configurations/save", responses={201: {"description": "Monitor created"}})
    def save(body: SaveWatch, response: Response) -> dict:
        if body.model_fields_set & {"id", "revision"} and not (body.id and body.revision):
            raise ValueError("An edit needs its monitor ID and revision.")
        monitor = save_configuration(store, body.definition, key=body.id, revision=body.revision)
        response.status_code = 200 if body.id else 201
        return {"monitor": monitor}

    @api.post("/refresh")
    def refresh(body: Refresh) -> dict:
        keys = ([store.get(body.id)["id"]] if "id" in body.model_fields_set
                else [item["id"] for item in store.board()["monitors"]])
        results = refresh_many(store, keys)
        store.check_calendar()
        return {"results": results}

    @api.post("/move")
    def move(body: Position) -> dict:
        return store.move(body.id, body.x, body.y)

    @api.post("/read")
    def acknowledge(body: Acknowledge) -> dict:
        return store.read_notice(body.id)

    return api
