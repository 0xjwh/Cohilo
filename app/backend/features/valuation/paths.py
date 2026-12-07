"""Immutable service specifications and writable valuation records have different roots."""

import os
from pathlib import Path

from research_workspace.paths import DATA

RESOURCE_ROOT = Path(__file__).resolve().parent


def default_data_root():
    return Path(os.getenv("WORKSPACE_VALUATION_ROOT", DATA / "valuation")).resolve()


def service_directory(service):
    return RESOURCE_ROOT / ("orchestrator" if service == "orchestrator" else f"services/{service}")
