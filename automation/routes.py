"""Packaged route metadata used by the desktop and game adapter."""
import json

from .config import ROOT

CATALOG = json.loads((ROOT / "strategy/routes.json").read_text(encoding="utf-8"))
DEFAULT_ID = CATALOG["default"]
DEFAULT_ROUTE = CATALOG["routes"][DEFAULT_ID]
