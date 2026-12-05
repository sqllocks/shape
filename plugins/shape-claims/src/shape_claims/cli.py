"""Experimental claim plugin command discovery."""

from __future__ import annotations

import json
from typing import Any

SHAPE_API = "1.0"


class ClaimsCommand:
    """Experimental synthetic claim verification fixtures."""

    name = "claims"
    help = "(experimental) synthetic claim verification fixtures"

    def configure(self, parser: Any) -> None:
        sub = parser.add_subparsers(dest="claims_command", required=True)
        sub.add_parser("kinds", help="(experimental) list claim corruptions")

    def run(self, args: Any) -> int:
        from shape_claims.corruptions import KINDS

        print(json.dumps({"experimental": True, "kinds": list(KINDS)}, sort_keys=True))
        return 0
