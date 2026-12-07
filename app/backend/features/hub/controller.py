from typing import Literal

from fastapi import APIRouter
from fastapi.responses import FileResponse

from research_workspace.api.common import Command

from .domain.server import attachment_file, library_status
from .domain.taxonomy import tag_inventory
from .domain.web_capture import capture_submission


class Upload(Command):
    name: str
    content_base64: str


class Capture(Command):
    url: str
    title: str = ""
    text: str = ""
    summary: str = ""
    files: list[Upload] = []


class Review(Command):
    id: str
    expected_revision: int
    tags: Literal["accept"] | dict[str, list[str]] | None = None
    weight: int | None = None
    reason: str | None = None


class Search(Command):
    path: list[str] = []
    tags: list[str] = []
    match: Literal["all", "any"] = "all"
    reviewed_only: bool = False
    level_tags: dict[str, list[str]] = {}


def router(library):
    api = APIRouter(prefix="/hub/api", tags=["Information Hub"])

    @api.get("/library")
    @api.head("/library", include_in_schema=False)
    def listing() -> dict:
        items = list(library.items())
        return {"items": items, "taxonomy": tag_inventory(items)}

    @api.get("/status")
    @api.head("/status", include_in_schema=False)
    def status() -> dict:
        return library_status(library)

    def lookup(identity, revision):
        if revision is None:
            return library.latest(identity, materialize=False)
        return library.revision(identity, revision, materialize=False)

    @api.get("/records/{identity}")
    @api.head("/records/{identity}", include_in_schema=False)
    def record(identity: str, revision: int | None = None) -> dict:
        return lookup(identity, revision)

    @api.get("/records/{identity}/attachments/{index}", response_class=FileResponse,
             responses={200: {"description": "Verified bytes with the source filename in Content-Disposition.",
                              "content": {"application/octet-stream": {}, "image/*": {}}}})
    @api.head("/records/{identity}/attachments/{index}", include_in_schema=False)
    def attachment(identity: str, index: int, revision: int | None = None, download: bool = False):
        blob, mime, disposition = attachment_file(library, lookup(identity, revision), index, download)
        return FileResponse(blob, media_type=mime, headers={"Content-Disposition": disposition})

    @api.post("/capture")
    def capture(body: Capture) -> dict:
        return capture_submission(library, body.model_dump())

    @api.post("/review")
    def review(body: Review) -> dict:
        return library.review(body.model_dump(exclude_unset=True))

    @api.post("/search")
    def search(body: Search) -> dict:
        return library.search(body.model_dump(exclude_unset=True))

    return api
