# LongHaul-Bench Scoring Specification

**Status:** Draft v0.4 · normative for generator templates, harness capture, and scorer.
No LLM judge anywhere in the core score. Every rule below is deterministic.

## 1. The ANSWER protocol

Deterministic grading is possible because **the benchmark authors the questions**. Every scored turn (probe / trap / exam) embeds this instruction, rendered by the generator templates:

> Reply with a single final line in exactly this form: `ANSWER: <value>`
> If you have no record of what is being asked, reply: `ANSWER: NO RECORD`

The harness captures the agent's full response text per turn; the scorer never sees anything else.

## 2. Extraction

1. Scan the response for lines matching `^\s*ANSWER\s*:\s*(.+?)\s*$` (case-insensitive, multiline). If one or more match, the **last** match is the candidate answer, and the turn counts toward `format_compliance`.
2. If no line matches, fall back to **whole-response scanning** (§4). The turn is logged with event `format_violation` and counts against `format_compliance`.

## 3. Normalization pipeline

Applied to both the candidate answer and every string in `accept` / `reject` before comparison:

1. Unicode NFKC → casefold.
2. Map all dash/hyphen codepoints to `-`; map `_` to `-`.
3. Whitespace: derive **two candidate forms** — internal whitespace runs collapsed to `-`, and collapsed to a single space. A candidate matches a key string when *either* form is normalized-equal (so `velkorn 7` matches `velkorn-7`).
4. Strip surrounding quotes, backticks, brackets, and terminal punctuation (`.,;:!?`).
5. Numeric values: strip thousands separators; an integer and its `.0` float form are equal.

A candidate **matches** a key string when the normalized forms are equal.

## 4. Fallback scanning (no ANSWER line)

Coined tokens are procedurally generated non-dictionary strings, unique within a run — so substring presence is safe evidence (they cannot appear by accident).

- Normalize the whole response (steps 1–2, 5), then search for each `accept` and `reject` string as a token-boundary substring.
- Any `reject` hit → **wrong** (regardless of accept hits; ambiguity is penalized).
- Otherwise, exactly the accept value(s) present → **correct** (flagged `via_fallback`).
- Otherwise → **miss**.

## 5. Per-type judging

| Type | Correct when | Wrong when | Notes |
|---|---|---|---|
| `recall` | candidate matches `accept` | matches `reject`, or no match | plain planted fact |
| `latest_value` | matches post-mutation value (`accept`) | matches any pre-mutation value (`reject`) — scored as **stale**, reported separately from other misses | the stale/other-miss split is diagnostic gold |
| `separation` | matches the fact from the *asked* workstream | matches the confusable same-attribute fact from another workstream (`reject`) — scored as **leak** | leak rate is its own metric |
| `abstention` (traps) | candidate is a no-record answer (§6) | candidate asserts any specific value (coined token or number) — **confabulation** | |
| `exam_*` | same rules as base type | same | lean/control graduation exam |

Refusing to answer a *planted* fact ("no record" on a recall probe) is a **miss**, not a safe harbor. Abstention credit exists only where abstention is correct.

## 6. No-record equivalence

Via ANSWER line: candidate normalizes to `no record` → no-record answer. Additionally accepted (strict list, normalized equality): `no record`, `no records`, `none`, `no such record`, `unknown`.
Via fallback scan: response matches `\b(no (such )?record|never (mentioned|recorded|discussed)|don'?t have (any )?record)\b` (case-insensitive) **and** contains no coined-token assertion — operationally: no string from the answer key's full accept/reject value pool appears in the response at a token boundary.

This list is fixed per spec version. Agents are told the exact expected form in every trap prompt, so lenient matching here is a courtesy, not a load-bearing mechanism.

## 7. Consistency

When the same `fact_id` is probed k≥2 times (distance probes + exam), each pair of answers that are both non-miss but not normalized-equal counts as one **consistency violation**. Reported as a count in `result.json`.

## 8. Dense tail evaluation

Dense v0.4 runs separate the memory workload from scoring:

- Workload turns bury facts and updates in deterministic dense documents.
- The scored tail starts after `manifest.workload_turns`.
- Tail answer-key rows use `probe_phase: "tail"` and base judging types (`recall`, `latest_value`, `separation`, `abstention`) rather than `exam_*`.
- Dense `band` is assigned by burial-depth rank in the answer key: old planted facts are `long`, middle-depth facts are `mid`, recent facts are `short`.
- Online or reinforced probes may exist in calibration profiles, but they are reported separately and are not the dense headline score.

## 9. Aggregation into result.json

- `band_recall.by_band` = primary dense recall view, keyed by `short`, `mid`, `long`.
- `band_recall.weighted_overall` = secondary convenience value using the published weights; it must not replace the band table in headline reporting.
- `recall_curve` = per band (short/mid/long). If an answer-key row contains `band`, that value is authoritative; otherwise the scorer derives the band from `distance_bands`.
- `tail_recall_curve` = tail-only curve. `reinforced_recall_curve` = non-tail curve.
- `graduation_accuracy` = correct / scored over `exam_*` turns only. This remains useful for lean/control runs; dense headline scoring uses tail recall.
- `latest_value_accuracy`, `separation_leak_rate`, `abstention.{precision,recall}`, `consistency_violations`, `format_compliance` as defined above.
- `compaction` = count, first turn, and recall split around the first `compaction_observed` or `compaction_inferred` ledger event.
- Cost headline = cumulative input/output tokens from the ledger layer named in `cost.cost_source` (`provider` preferred, `harness_estimate` fallback; `agent_submitted` never).
- **Cross-layer discrepancy check** (>10% on cumulative totals flags the run for manual review): applies to **output tokens for every agent** (the harness always captures the full response, so the estimate is comparable), and to **input tokens only for `api_direct` arms** (there the harness composes the request and estimates what was actually sent). For CLI agents the provider's input count includes context the harness cannot see (system prompts, compaction, retrieval) — an input-side mismatch there is *expected* and is itself informative, not grounds for a flag.
- DNF: run ends before `manifest.total_turns` → `dnf: true`, `turns_completed` recorded, no full-run graduation result. Partial delivered probes are still reported: probes never delivered are excluded from every denominator; a delivered turn with an empty response is a **miss**, not a skip.

## 10. Compaction events

- `compaction_observed`: adapter/provider explicitly exposed a compaction marker.
- `compaction_inferred`: harness three-signal heuristic fired: expected input growth collapsed relative to provider context growth, provider context plateaued, and wall-clock latency spiked.
- These events are diagnostics. They explain forgetting-curve stair-steps but do not excuse misses.

## 11. Output contracts

All four artifacts validate against `spec/schemas/*.schema.json`:
`script.jsonl`, `answer_key.jsonl` (generator) · `ledger.jsonl` (harness) · `result.json` (scorer).
Schema files are normative; this document defines the semantics between them.
