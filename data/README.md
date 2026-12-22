# Parser datasets

Two synthetic datasets are included in this directory:

1. **`parser_messages_fa_en.csv`** (120 rows: 60 Persian, 60 English)
   - Synthetic **template-generated** data produced deterministically with:
     ```bash
     python data/generate_parser_dataset.py
     ```
   - Columns: `id, language, text, true_type, true_node, true_duration_hours, true_severity, split`
   - Splits: `train` (~60%), `validation` (~20%), `test` (~20%).
   - Temperature calibration is fitted on `validation` and evaluated strictly on `test` (no in-sample leakage).

2. **`parser_messages_ood_fa_en.csv`** (40 rows: 20 Persian, 20 English)
   - Synthetic **out-of-template** evaluation set written independently of `generate_parser_dataset.py` to test generalization beyond rigid templates.
   - Covers natural/colloquial phrasing (`بسته شده`, `پنچر`, `flooding`, `flat tire`, `landslide`), temporal contrast/resolution cues (`قبلاً بسته بود ولی باز شده`, `was blocked earlier, but it has reopened`), explicit edge IDs (`H-B`, `D-C`), explicit vehicle IDs (`V1`, `V2`, `truck 1`), and ambiguous/unknown reports.
   - **Provenance note**: This set is **not** collected from real human operators or live industrial logs; every row is explicitly labeled `provenance=synthetic_ood_handwritten`. For industrial validation, replace this file with anonymized operator logs.
