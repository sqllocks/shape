"""Experimental claim plugin command discovery."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

SHAPE_API = "1.0"


class ClaimsCommand:
    """Experimental synthetic claim verification fixtures."""

    name = "claims"
    help = "(experimental) synthetic claim verification fixtures"

    def configure(self, parser: Any) -> None:
        sub = parser.add_subparsers(dest="claims_command", required=True)
        sub.add_parser("kinds", help="(experimental) list claim corruptions")
        fetch = sub.add_parser("download", help="(experimental) explicitly download ontology data")
        fetch.add_argument("--source", choices=["onet", "esco"], required=True)
        fetch.add_argument("--url", required=True)
        fetch.add_argument("--sha256", required=True)
        fetch.add_argument("-o", "--output", required=True, type=Path)
        prepare = sub.add_parser(
            "prepare-ontology", help="(experimental) prepare local synthetic facts"
        )
        prepare.add_argument("input", type=Path)
        prepare.add_argument("--source", choices=["onet", "esco"], required=True)
        prepare.add_argument("--source-version", required=True)
        prepare.add_argument("--seed", required=True, type=int)
        prepare.add_argument("-o", "--output", required=True, type=Path)
        coverage_map = sub.add_parser(
            "coverage", help="(experimental) show attack registry coverage"
        )
        coverage_map.add_argument("--format", choices=("json", "markdown"), default="json")
        markers = sub.add_parser("canaries", help="(experimental) list sealed claim canaries")
        markers.add_argument("items", type=Path)
        holdout = sub.add_parser(
            "check-holdout", help="(experimental) check sealed split integrity"
        )
        holdout.add_argument("items", type=Path)
        z = sub.add_parser("z", help="(experimental) calculate the required independent item count")
        z.add_argument("--target", type=float, required=True)
        z.add_argument("--error-share", type=float, default=0.0)
        scoring = sub.add_parser("score", help="(experimental) score construction labels")
        scoring.add_argument("items", type=Path)
        scoring.add_argument("verdicts", type=Path)
        scoring.add_argument("--compare", type=Path)
        generate = sub.add_parser("generate", help="(experimental) render synthetic fact claims")
        generate.add_argument("input", type=Path)
        generate.add_argument("-o", "--output", type=Path, required=True)
        generate.add_argument("--seed", type=int, required=True)
        generate.add_argument("--difficulty", type=float)
        generate.add_argument("--model")
        generate.add_argument("--cache", type=Path)
        generate.add_argument("--backend", choices=("codex-cli", "openai-api"))

    def run(self, args: Any) -> int:
        if args.claims_command in {"download", "prepare-ontology"}:
            try:
                if args.claims_command == "download":
                    from shape_claims.fetch_ontology import download

                    download(
                        source=args.source, url=args.url, sha256=args.sha256, output=args.output
                    )
                else:
                    from shape_claims.ontology import prepare

                    doc = prepare(
                        args.input, source=args.source, version=args.source_version, seed=args.seed
                    )
                    args.output.write_text(
                        json.dumps(doc, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
                    )
                return 0
            except (ValueError, OSError) as exc:
                print(f"shape claims: {exc}", file=sys.stderr)
                return 2
        if args.claims_command == "coverage":
            from shape_claims.coverage import coverage, render_markdown
            from shape_claims.registry import load_cards

            try:
                report = coverage(load_cards())
                print(render_markdown(report) if args.format == "markdown" else json.dumps(report))
                return 0
            except (ValueError, OSError) as exc:
                print(f"shape claims: {exc}", file=sys.stderr)
                return 2
        if args.claims_command == "canaries":
            from shape_claims.score import read_jsonl
            from shape_claims.splits import canaries

            try:
                print(
                    json.dumps(
                        {"experimental": True, "canaries": canaries(read_jsonl(args.items))},
                        sort_keys=True,
                    )
                )
                return 0
            except (ValueError, KeyError, OSError) as exc:
                print(f"shape claims: {exc}", file=sys.stderr)
                return 2
        if args.claims_command == "check-holdout":
            from shape_claims.score import read_jsonl
            from shape_claims.splits import check_holdout

            try:
                report = check_holdout(read_jsonl(args.items))
                print(json.dumps(report, sort_keys=True, ensure_ascii=False, allow_nan=False))
                return 1 if report["leaks"] else 0
            except (ValueError, KeyError, TypeError, OSError) as exc:
                print(f"shape claims: {exc}", file=sys.stderr)
                return 2
        if args.claims_command == "z":
            from shape_claims.score import required_z

            try:
                n = required_z(args.target, error_share=args.error_share)
            except ValueError as exc:
                print(f"shape claims: {exc}", file=sys.stderr)
                return 2
            print(
                json.dumps(
                    {
                        "experimental": True,
                        "target": args.target,
                        "error_share": args.error_share,
                        "z": n,
                    }
                )
            )
            return 0
        if args.claims_command == "score":
            from shape_claims.score import read_jsonl, score

            try:
                report = score(
                    read_jsonl(args.items),
                    read_jsonl(args.verdicts),
                    compare=None if args.compare is None else read_jsonl(args.compare),
                )
                print(json.dumps(report, sort_keys=True, allow_nan=False))
                return 0
            except (ValueError, KeyError, TypeError, OSError) as exc:
                print(f"shape claims: {exc}", file=sys.stderr)
                return 2
        if args.claims_command == "generate":
            try:
                return self._generate(args)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                print(f"shape claims: {exc}", file=sys.stderr)
                return 2
        from shape_claims.corruptions import KINDS

        print(json.dumps({"experimental": True, "kinds": list(KINDS)}, sort_keys=True))
        return 0

    def _generate(self, args: Any) -> int:
        from shape_claims.corruptions import ClaimCorruption, ClaimPlan
        from shape_claims.render import dumps, render
        from shape_claims.temporal import input_tables

        doc = json.loads(args.input.read_text(encoding="utf-8"))
        if (
            not isinstance(doc, dict)
            or doc.get("format") != "shape-claim-input"
            or type(doc.get("version")) is not int
            or doc.get("version") != 1
        ):
            raise ValueError("expected shape-claim-input version 1")
        if (
            not isinstance(doc.get("tables"), dict)
            or not isinstance(doc.get("corruptions"), list)
            or not isinstance(doc.get("keys", {}), dict)
        ):
            raise ValueError("input needs tables and keys objects and a corruptions array")
        tables = input_tables(doc["tables"], doc.get("column_types", {}))
        strategy = None
        if bool(args.model) != bool(args.cache):
            raise ValueError("--model and --cache must be supplied together")
        if args.backend and not args.model:
            raise ValueError("--backend needs --model and --cache")
        if args.model:
            from shape_claims.paraphrase import CachedModelStrategy

            strategy = CachedModelStrategy(
                model_id=args.model, cache=args.cache, backend=args.backend or "codex-cli"
            )
        plan = ClaimPlan(
            tuple(ClaimCorruption(**spec) for spec in doc["corruptions"]), keys=doc.get("keys", {})
        )
        if args.difficulty is not None:
            from shape_claims.difficulty import with_difficulty

            plan = with_difficulty(plan, args.difficulty)
        # Prepared ontology inputs from earlier versions only carry source_data.
        source = (
            doc.get("source_data", {}).get("source")
            if isinstance(doc.get("source_data"), dict)
            else None
        )
        default_group = "real_niche" if source in ("onet", "esco") else "invented"
        items = render(
            tables,
            plan,
            seed=args.seed,
            subject_column=doc["subject_column"],
            topic_group=doc.get("topic_group", default_group),
            entity_fact_columns=doc.get("entity_fact_columns"),
            strategy=strategy,
        )
        if doc.get("evidence"):
            from shape.generation.schema import Relationship
            from shape_claims.structure import structure

            options = dict(doc["evidence"])
            if "relationship" in options:
                options["relationship"] = Relationship(**options["relationship"])
            items = structure(
                items,
                tables,
                **options,
            )
        from shape_claims.splits import partition

        items = partition(items, **doc.get("split", {}))
        if doc.get("attribution"):
            for item in items:
                item["attribution"] = doc["attribution"]
                item["source_data"] = doc.get("source_data", {})
                item["synthetic"] = True
        args.output.write_text(dumps(items), encoding="utf-8", newline="\n")
        return 0
