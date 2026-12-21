# Limitations

- **Synthetic data only.** Parser messages, benchmark episodes and the
  example network are generated templates with arbitrary parameters. Nothing
  here is validated on a real company, warehouse or carrier.
- **No industrial validation.** Cost rates, penalties, deadlines and
  capacities in `examples/network.json` are illustrative, not calibrated.
- **Parser limitations.** The offline parser is keyword/pattern based: it
  handles the documented Persian/English forms, digits and word numbers, but
  will miss novel phrasings, sarcasm/negation subtleties and domain jargon.
  Ambiguous messages intentionally spread probability mass and lower
  confidence; `unknown` is a real outcome, not a failure to hide.
- **Simulation simplifications.** No vehicle return legs, dock contention
  only while loading, backup vehicle abstracted to the largest fleet
  capacity, disruption effects encoded as documented rules rather than
  physical traffic models.
- **Planner scope.** Full-delivery plans for a small network (one depot,
  three stores, one hub). Larger networks need the solver path exercised at
  scale and multi-commodity constraints.
- **Calibration honesty.** Temperature/conformal helpers are simple
  fallbacks; they do not establish formal coverage guarantees without
  exchangeability, and the parser is labelled uncalibrated unless enough
  validation data is supplied.
- **Novelty limits.** This is a research proof-of-concept scaffold. It makes
  no world-first novelty claim, no live LLM/Jev performance claim (no key
  was used or recorded), and no claim that synthetic benchmark results
  generalise to a real operation.
- **AI-assisted scaffold.** The codebase was drafted with AI assistance from
  the written specification; the student/user should review, understand and
  be able to explain every module before presenting it as their own work.
