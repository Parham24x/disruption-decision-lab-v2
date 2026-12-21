# Parser dataset

`parser_messages_fa_en.csv` is **synthetic template-generated data** (120 rows:
60 Persian, 60 English). It is not collected from any real company or operator.

Regenerate deterministically with:

```bash
python data/generate_parser_dataset.py
```

Columns: `id, language, text, true_type, true_node, true_duration_hours,
true_severity, split` where `split` is one of `train`, `validation`, `test`
(roughly 60/20/20). Benchmark reporting uses the held-out `test` split;
thresholds must be tuned on `validation`/`train`, not on `test`, to avoid
leaking test information into headline results.
