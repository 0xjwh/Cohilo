"""Source layout shared by the server, desktop tools and storage configuration."""

# Compute filesystem paths portably without assuming the current working directory.
from pathlib import Path

# Resolve this module's actual location: the app/backend directory in the source tree.
BACKEND = Path(__file__).resolve().parent
# The frontend sources and built dist directory are a sibling of backend under app/.
FRONTEND = BACKEND.parent / "frontend"
# Move up through app/ to the Chat repository root containing compose.yaml.
ROOT = BACKEND.parent.parent
# Native execution keeps its default writable data here; containers override paths.
DATA = ROOT / "data"
