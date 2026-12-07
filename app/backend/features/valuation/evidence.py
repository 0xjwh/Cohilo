"""Link an explicit Hub export to a valuation record as attributed reading."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from research_workspace.features.hub.domain.contracts import validate
from research_workspace.features.hub.domain.library import ItemNotFound, Library


class MissingReading(LookupError):
    """The selected valuation or source revision is unavailable."""


class UnverifiedReading(ValueError):
    """The source did not produce an intact export."""


@dataclass(frozen=True)
class PinnedBundle:
    hub_id: str
    revision: int
    linked_at: datetime
    bundle: dict

    def __post_init__(self):
        validate("bundle", self.bundle)
        items = self.bundle["items"]
        if (self.bundle["count"] != 1 or len(items) != 1 or
                (items[0]["id"], items[0]["revision"]) != (self.hub_id, self.revision)):
            raise ValueError("The pinned bundle does not contain the requested source revision.")

    def attribution(self):
        item = self.bundle["items"][0]
        source = item["source"]
        return {
            "hub_id": self.hub_id, "revision": self.revision, "linked_at": self.linked_at,
            "role": "attributed_context", "title": source["title"], "url": source["url"],
            "author": source["author"], "summary": item["summary"],
            "weight": item["weight"], "weight_reason": item["weight_reason"],
        }


class ValuationContextStore(Protocol):
    def get(self, record_id: str, /) -> dict: ...
    def linked_bundles(self, record_id: str) -> list[PinnedBundle]: ...
    def pin_bundle(self, record_id: str, hub_id: str, revision: int, bundle: dict) -> list[PinnedBundle]: ...
    def unpin_bundle(self, record_id: str, hub_id: str, revision: int) -> list[PinnedBundle]: ...


class ResearchContext:
    def __init__(self, workspace: ValuationContextStore, library: Library):
        self.workspace = workspace
        self.library = library

    def _require_record(self, record_id):
        try:
            self.workspace.get(record_id)
        except KeyError as exc:
            raise MissingReading("Unknown valuation record.") from exc

    def list_links(self, record_id):
        self._require_record(record_id)
        return self.workspace.linked_bundles(record_id)

    def pin(self, record_id, hub_id, revision):
        self._require_record(record_id)
        try:
            bundle = self.library.export_revision(hub_id, revision)
        except ItemNotFound as exc:
            raise MissingReading("Unknown Hub record revision.") from exc
        except (ValueError, OSError) as exc:
            raise UnverifiedReading("The Hub revision or an attachment could not be verified.") from exc
        return self.workspace.pin_bundle(record_id, hub_id, revision, bundle)

    def unpin(self, record_id, hub_id, revision):
        self._require_record(record_id)
        return self.workspace.unpin_bundle(record_id, hub_id, revision)
