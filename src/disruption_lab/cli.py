"""Command-line interface: demo, benchmark, parser-eval, calibrate."""

import argparse
import csv
import json
from pathlib import Path

from disruption_lab.calibration import (
    calibration_report,
    conformal_threshold,
    evaluate_messages,
)
from disruption_lab.models import DisruptionType, NetworkState
from disruption_lab.parser import parse_message
from disruption_lab.pipeline import run_pipeline

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_DATA = _REPO_ROOT / "data" / "parser_messages_fa_en.csv"


def _load_network(path: str) -> NetworkState:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return NetworkState.model_validate(data)


def _load_rows(path: str) -> list[dict]:
    with Path(path).open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _rounded(metrics: dict) -> dict:
    return {
        k: (round(v, 4) if isinstance(v, float) else v) for k, v in metrics.items()
    }


def _cmd_demo(args: argparse.Namespace) -> int:
    if args.message_file:
        message = Path(args.message_file).read_text(encoding="utf-8").strip()
    elif args.message:
        message = args.message
    else:
        raise SystemExit("demo requires --message-file or --message")
    network = _load_network(args.network)
    result = run_pipeline(
        message,
        network,
        reps=args.reps,
        seed=args.seed,
        human_decision=args.human_decision,
        audit_path=args.audit_file,
    )
    print(json.dumps(result.to_demo_dict(), ensure_ascii=False, indent=2))
    return 0


def _cmd_parser_eval(args: argparse.Namespace) -> int:
    rows = _load_rows(args.data)
    report = {
        "overall": _rounded(evaluate_messages(rows, parse_message)),
        "fa": _rounded(
            evaluate_messages([r for r in rows if r["language"] == "fa"], parse_message)
        ),
        "en": _rounded(
            evaluate_messages([r for r in rows if r["language"] == "en"], parse_message)
        ),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _cmd_calibrate(args: argparse.Namespace) -> int:
    rows = [r for r in _load_rows(args.data) if r.get("split") == args.split]
    predicted = [parse_message(r["text"]).type_probabilities for r in rows]
    true_types = [DisruptionType(r["true_type"]) for r in rows]
    report = calibration_report(predicted, true_types)
    scores = [
        1.0 - float(p.get(t, 0.0)) for p, t in zip(predicted, true_types, strict=True)
    ]
    cutoff, calibrated = (None, False)
    if scores:
        cutoff = round(1.0 - conformal_threshold(scores, alpha=0.1), 4)
        calibrated = True
    out = {
        "split": args.split,
        "n": len(rows),
        "calibration": report,
        "conformal_confidence_cutoff": cutoff,
        "conformal_calibrated": calibrated,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _cmd_benchmark(args: argparse.Namespace) -> int:
    from disruption_lab.benchmark import run_benchmark

    summary = run_benchmark(
        scenarios=args.scenarios,
        reps=args.reps,
        seed=args.seed,
        out_dir=Path(args.out_dir),
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="disruption-lab")
    sub = parser.add_subparsers(dest="command", required=True)

    demo = sub.add_parser("demo", help="Run the pipeline demo and print JSON")
    demo.add_argument("--message-file", default=None)
    demo.add_argument("--message", default=None)
    demo.add_argument("--network", required=True)
    demo.add_argument("--reps", type=int, default=500)
    demo.add_argument("--seed", type=int, default=42)
    demo.add_argument("--audit-file", default=None)
    demo.add_argument("--human-decision", choices=["approve", "reject"], default=None)
    demo.set_defaults(func=_cmd_demo)

    bench = sub.add_parser("benchmark", help="Run the synthetic benchmark")
    bench.add_argument("--scenarios", type=int, default=200)
    bench.add_argument("--reps", type=int, default=300)
    bench.add_argument("--seed", type=int, default=123)
    bench.add_argument("--out-dir", default=str(_REPO_ROOT / "results"))
    bench.set_defaults(func=_cmd_benchmark)

    peval = sub.add_parser("parser-eval", help="Evaluate the rule parser on the dataset")
    peval.add_argument("--data", default=str(_DEFAULT_DATA))
    peval.set_defaults(func=_cmd_parser_eval)

    cal = sub.add_parser("calibrate", help="Fit temperature calibration on a split")
    cal.add_argument("--data", default=str(_DEFAULT_DATA))
    cal.add_argument("--split", default="validation")
    cal.set_defaults(func=_cmd_calibrate)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
