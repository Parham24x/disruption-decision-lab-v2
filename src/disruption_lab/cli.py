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
_DEFAULT_OOD_DATA = _REPO_ROOT / "data" / "parser_messages_ood_fa_en.csv"


def _load_network(path: str) -> NetworkState:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return NetworkState.model_validate(data)


def _load_rows(path: str | Path) -> list[dict]:
    with Path(path).open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _rounded(metrics: dict) -> dict:
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in metrics.items()}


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
        override_plan_id=args.override_plan_id,
        feedback_path=args.feedback_file,
        audit_path=args.audit_file,
    )
    print(json.dumps(result.to_demo_dict(), ensure_ascii=False, indent=2))
    return 0


def _cmd_parser_eval(args: argparse.Namespace) -> int:
    rows = _load_rows(args.data)
    report: dict[str, dict] = {
        "overall": _rounded(evaluate_messages(rows, parse_message)),
        "fa": _rounded(
            evaluate_messages([r for r in rows if r["language"] == "fa"], parse_message)
        ),
        "en": _rounded(
            evaluate_messages([r for r in rows if r["language"] == "en"], parse_message)
        ),
    }
    ood_path = Path(args.ood_data) if args.ood_data else _DEFAULT_OOD_DATA
    if ood_path.exists():
        ood_rows = _load_rows(ood_path)
        report["ood_overall"] = _rounded(evaluate_messages(ood_rows, parse_message))
        report["ood_fa"] = _rounded(
            evaluate_messages([r for r in ood_rows if r["language"] == "fa"], parse_message)
        )
        report["ood_en"] = _rounded(
            evaluate_messages([r for r in ood_rows if r["language"] == "en"], parse_message)
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _cmd_calibrate(args: argparse.Namespace) -> int:
    all_rows = _load_rows(args.data)
    val_rows = [r for r in all_rows if r.get("split") == args.split]
    test_rows = [r for r in all_rows if r.get("split") == args.test_split]
    val_pred = [parse_message(r["text"]).type_probabilities for r in val_rows]
    val_true = [DisruptionType(r["true_type"]) for r in val_rows]
    if test_rows and args.test_split != args.split:
        test_pred = [parse_message(r["text"]).type_probabilities for r in test_rows]
        test_true = [DisruptionType(r["true_type"]) for r in test_rows]
        report = calibration_report(
            val_pred,
            val_true,
            test_predicted=test_pred,
            test_true_types=test_true,
        )
    else:
        report = calibration_report(val_pred, val_true)
    scores = [1.0 - float(p.get(t, 0.0)) for p, t in zip(val_pred, val_true, strict=True)]
    cutoff, calibrated = (None, False)
    if scores:
        cutoff = round(1.0 - conformal_threshold(scores, alpha=0.1), 4)
        calibrated = True
    out = {
        "fit_split": args.split,
        "test_split": args.test_split,
        "n_fit": len(val_rows),
        "n_test": len(test_rows),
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


def _cmd_sensitivity(args: argparse.Namespace) -> int:
    from disruption_lab.benchmark import run_pareto_sensitivity

    summary = run_pareto_sensitivity(
        message_file=args.message_file,
        network_file=args.network,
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
    demo.add_argument("--feedback-file", default=None)
    demo.add_argument("--human-decision", choices=["approve", "reject", "override"], default=None)
    demo.add_argument("--override-plan-id", default=None)
    demo.set_defaults(func=_cmd_demo)

    bench = sub.add_parser("benchmark", help="Run the synthetic benchmark")
    bench.add_argument("--scenarios", type=int, default=200)
    bench.add_argument("--reps", type=int, default=300)
    bench.add_argument("--seed", type=int, default=123)
    bench.add_argument("--out-dir", default=str(_REPO_ROOT / "results"))
    bench.set_defaults(func=_cmd_benchmark)

    peval = sub.add_parser("parser-eval", help="Evaluate the rule parser on datasets")
    peval.add_argument("--data", default=str(_DEFAULT_DATA))
    peval.add_argument("--ood-data", default=str(_DEFAULT_OOD_DATA))
    peval.set_defaults(func=_cmd_parser_eval)

    cal = sub.add_parser(
        "calibrate", help="Fit temperature calibration on validation and evaluate on test"
    )
    cal.add_argument("--data", default=str(_DEFAULT_DATA))
    cal.add_argument("--split", default="validation")
    cal.add_argument("--test-split", default="test")
    cal.set_defaults(func=_cmd_calibrate)
    sens = sub.add_parser(
        "sensitivity", help="Generate Pareto front and weight-sensitivity artifacts for the demo"
    )
    sens.add_argument("--message-file", default=str(_REPO_ROOT / "examples" / "message_en.txt"))
    sens.add_argument("--network", default=str(_REPO_ROOT / "examples" / "network.json"))
    sens.add_argument("--reps", type=int, default=500)
    sens.add_argument("--seed", type=int, default=42)
    sens.add_argument("--out-dir", default=str(_REPO_ROOT / "results"))
    sens.set_defaults(func=_cmd_sensitivity)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
