# RFC-0001: LongHaul-Bench

**Status:** Draft v0.4 (dense track adopted: tail evaluation, band-first recall, compaction inference, Codex compact limit 218k)
**Date:** 2026-07-06
**Discussion:** github.com/longhaul-bench (issues, once spec repo is live)

> **LongHaul measures agents, not foundation models.**

---

## 1. Motivation

Every widely used coding/agent benchmark measures a *task*: fix this issue (SWE-bench), pass these tests (HumanEval), complete this exercise (Aider Polyglot). All of them fit inside one context window, and all of them are converging toward saturation on frontier models.

What no open benchmark measures today is the thing real users actually live with: **an agent's ability to hold a working relationship over hundreds or thousands of turns** — remembering decisions, updating state when facts change, keeping projects separate, admitting when it doesn't know, and doing all of that at a survivable token cost.

LongHaul-Bench is a neutral, open benchmark for **persistent conversational state**. It scripts a long, deterministic conversation (100 to 1,000+ turns), plants facts and events with a known answer key, probes recall at controlled distances, and scores both **accuracy** and **token economics**.

### 1.1 Why "agents, not foundation models"

Long-horizon memory is not a property of a model checkpoint. It is a property of the *system around the model*: context management, compaction, retrieval, external memory, session strategy. Two agents running the identical model can differ by an order of magnitude on both recall and cost. LongHaul-Bench deliberately treats the agent as the unit of measurement, which turns architecture comparison into a built-in ablation: run the same model under different agents, and the benchmark isolates the memory system.

## 2. Constitution

These are non-negotiable design commitments:

1. **Agent-agnostic.** The benchmark, its name, its repos, and its branding belong to no single agent project. The maintainers also maintain an agent; that agent participates under the same rules as everyone else, conflict of interest disclosed, and axes where it loses are published unedited.
2. **Determinism.** Every run is reproducible from a seed. The event timeline generated from the seed *is* the answer key. No LLM-as-judge in the core score.
3. **Honesty about cost.** Accuracy without a token ledger is marketing. Every leaderboard entry carries its cumulative token cost.
4. **Any memory strategy is legal.** Full replay, compaction, RAG, external databases, hierarchical summaries — all fair game. The only illegal move is accessing the answer key. Cost shows up in the ledger; the benchmark doesn't need to police strategy.
5. **Open.** Spec, generator, harness, and baseline run contracts are public (Apache-2.0 intended). One public instance is published for development; held-out seeds are used for official scoring.

## 3. What it measures

| Axis | Question it answers |
|---|---|
| Long-range recall | Can the agent retrieve a fact planted N turns ago? |
| State update | When a fact is *changed* mid-conversation, does the agent report the latest value, not the stale one? |
| Consistency | Does the agent contradict its own earlier answers? |
| Project separation | With interleaved workstreams, does information leak across them? |
| Hallucination resistance (abstention) | For combinations that were *never planted*, does the agent answer "no record" instead of confabulating? |
| Long-range coherence | Does the agent stay usable late in the run (instruction adherence, persona/config retention)? |
| **Token economics** | What did all of the above *cost*, turn by turn? |

## 4. Tiers

| Tier | Turns | Intended use |
|---|---|---|
| LongHaul-100 | 100 workload turns + tail evaluation | Smoke / concession tier; legacy ties are acceptable |
| LongHaul-300 | 300 workload turns + tail evaluation | First headline tier; multiple compaction cycles on dense payloads |
| LongHaul-500 | 500 workload turns + tail evaluation | Main headline tier; forgetting curve should separate architectures |
| LongHaul-1K | 1,000 workload turns + tail evaluation | Stress / marathon tier; seed count may be limited for cost |

Dense v0.4 uses a single official density across tiers. LongHaul-1K is retained, but it is classified as a stress tier rather than the routine headline because subscription/API budgets can dominate the measurement at that length. A 10K tier is explicitly out of scope for v1.

> Naming note: the abbreviation "LHB" is never used (collision with LH-Bench, arXiv 2603.22744). Always the full name.

## 5. World and generator

**The generator is the source of truth.** A seeded generator produces a synthetic world and a scripted conversation over it.

- **Coined tokens.** Entities (people, projects, artifacts, quantities) are procedurally coined non-dictionary tokens. This is the structural safety pin against both pretraining leakage and pattern-learning shortcuts: no strategy other than actually remembering the conversation can produce a planted token.
- **Event timeline = answer key.** The generator emits (a) the turn-by-turn conversation script and (b) a machine-readable timeline of every planted fact, every mutation, and every probe with its expected answer. Scoring is a deterministic diff against this key.
- **Traps.** The generator plants *near-miss* combinations — entities that exist but were never related, attributes never assigned. The correct answer is "no record." This is the abstention axis.
- **Density profiles.** `lean` remains the v0.3 control/calibration profile. `dense` is the v0.4 headline profile: every workload turn contains a deterministic document (server log, meeting notes, inventory table, or spec delta) with lognormal volume, median 6k tokens, clamp 1k-20k tokens, target average about 8k tokens/turn. The same density applies to all tiers.
- **Low-chroma plants.** In dense runs, facts and updates are embedded as ordinary document rows or meeting-note clauses. The generator/validator forbid explicit salience markers such as `IMPORTANT`; planted answer values must be unique in the script.
- **v1 = template mode.** Turns are rendered from templates. LLM paraphrase mode (naturalistic rewording of the same timeline) is deferred to a later version because it requires a verification pass to guarantee the paraphrase didn't alter the answer key. Paraphrase mode will be opt-in and separately labeled when it lands.
- **Seed uniformity.** Difficulty must be statistically homogeneous across seeds (planted-fact counts, mutation rates, probe distance distributions, trap density). The generator ships with a parameter-statistics validator; official seed sets must pass it. *(Open question §12.1: exact tolerance bands.)*

Lineage: the generator extends a 10K-run conversation generator already used in production evaluations; v1 productizes that machinery with the answer-key and probe layers described here.

## 6. Probe design: dense tail evaluation + diagnostics

The core instrument is **recall at distance**.

1. **Workload phase.** Facts and updates are buried during the workload turns. Dense turns are ordinary-looking documents; no probe appears during the headline workload.
2. **Tail evaluation.** After the workload ends, the harness delivers one scored interrogation block. It probes planted facts oldest-first and then trap questions. This avoids observer-effect reinforcement during the measured memory interval.
3. **Bands by burial depth.** Dense `long/mid/short` bands are assigned by burial-depth rank in the tail evaluation, not by the absolute turn gap after the tail block has added its own turns. The band recall table is the primary recall result.
4. **Online probes are diagnostic only.** Lean v0.3-style online probes remain useful for calibration and reinforced-recall analysis, but dense headline scoring uses tail evaluation.
5. **Cost curve.** The per-turn token ledger is plotted alongside recall bands and compaction events.

**Working hypothesis** (to be tested, not assumed): agents that rely on context-window compaction show *staircase* drops in the forgetting curve at each compaction event; agents with structured external memory degrade smoothly. Either way, the curve makes the memory architecture visible.

### 6.1 Probe jitter (anti-gaming, load-bearing)

Probe *structure* is fixed across seeds; probe *positions* are not.

- The distribution is public and identical for every seed: e.g. "every fact receives one short-, one mid-, and one long-distance probe; mid-distance means turn-gap drawn from [300, 500]."
- The *exact* probe turns are drawn per-seed from that distribution. Seed A probes a fact at turn 380; seed B at turn 430.

This simultaneously guarantees difficulty fairness across seeds and removes the "hardcode a checkpoint at turn 400" exploit. Fixed-position probing is a real vulnerability and this jitter is a mandatory part of the spec, not an implementation detail.

## 7. Scoring

- **Deterministic judging via the ANSWER protocol.** Because the benchmark authors every question, each scored turn instructs the agent to end with `ANSWER: <value>` (or `ANSWER: NO RECORD`). Extraction, the normalization pipeline, fallback whole-response scanning (safe because coined tokens are run-unique), and per-type judging rules are fixed in **`spec/SCORING.md` (normative)**. Protocol adherence is reported as a separate `format_compliance` diagnostic, so parsing leniency never silently inflates accuracy.
- **Primary leaderboard: two axes.** Dense tail band recall (%) × cumulative input tokens. Band-level `long/mid/short` recall is primary; weighted overall is secondary and never replaces the band table.
- **Control and diagnostic scores:** lean graduation accuracy, reinforced/online recall curves, state-update accuracy (latest-value rate), abstention precision/recall on traps, cross-project leak rate, consistency violations, and compaction correlation.
- **Abstention scoring:** trap questions score positively for "no record" answers and negatively for confabulated specifics. Refusing to answer *planted* facts is not a free pass — it counts as a miss. The two failure modes are reported separately.
- **DNF is a result.** If an agent crashes, wedges, or refuses to continue before the tail evaluation completes, the run is recorded as DNF with the turn number reached. Legacy agents that silently auto-compact and keep going are *not* DNF — they simply score what they score. "Quiet forgetting" is a measured outcome, not an error.

## 8. Cost measurement: three layers

1. **Token ledger (canonical).** Per-turn input/output token counts. Every count is recorded from **three provenance layers** (`spec/schemas/ledger.schema.json`): ①`provider` — usage reported by the model provider (highest trust), ②`harness_estimate` — harness-side tokenizer over delivered prompt/captured response (always computable, cross-check), ③`agent_submitted` — the agent's self-reported ledger (supplementary evidence only). Headline numbers come from `provider` when available, else `harness_estimate` with the entry flagged "estimated"; `agent_submitted` alone never backs a leaderboard row. Cross-layer discrepancy >10% on cumulative totals flags the run for review before publication.
2. **Dollar conversion (appendix).** Tokens × public API list prices, as a reference appendix only. Prices drift; tokens don't.
3. **Subscription meter (auxiliary receipt).** For subscription-billed agents (where marginal API price is opaque), usage-gauge captures at turn 0, **every 100 turns**, and the final turn are emitted as a machine-readable artifact — `gauge.jsonl` (`spec/schemas/gauge.schema.json`), each checkpoint carrying a verbatim `raw_capture` so it is auditable. Consecutive checkpoints yield **usage consumed per 100-turn block**, the practical answer to "what does this agent cost me per stretch of conversation" on a subscription plan. Mandatory for subscription-billed runs; evidence, not a scored quantity.
4. **Compaction inference.** `compaction_inferred` is emitted only when three signals agree: harness expected input growth collapses relative to provider context growth, provider context plateaus, and wall-clock latency spikes. Adapter-native compaction markers remain `compaction_observed`.

## 9. Run contract

- **Interactive delivery.** Turn N+1 is delivered only after the agent answers turn N. No lookahead; the agent experiences the conversation the way a user delivers it.
- **Agent requirements.** An agent is benchmarkable if it can (a) accept programmatic prompt injection and (b) sustain a session across turns. Examples of known-viable drive mechanisms:
  - Claude Code: `claude -p --continue` loop (or Agent SDK)
  - Codex CLI: `codex exec` with resume chaining (or proto/SDK)
  - TUI-only agents: ConPTY/pty puppeteering (validated technique in our runner stack)
- **Full disclosure of drive contracts.** The exact invocation used for every baseline is published. If an agent's own compaction fires mid-run, that *is* its memory strategy operating — measured, not excused.
- **Environment.** Any agent-side tools, files, or databases are allowed and persist for the run's duration. The answer key and generator internals are the only forbidden inputs.

## 10. Anti-gaming analysis

Three classes of "the benchmark is public, agents will adapt":

1. **Format familiarity** (knowing the exam style): equivalent to past-paper practice. Public and equal for everyone; accepted, as in every open benchmark.
2. **Building better memory systems to score well:** *this is the mission, not gaming.* SWE-bench pulled the field toward better code-repair agents; LongHaul-Bench is built to pull the field toward better memory. If you "game" it by shipping a real memory architecture, the benchmark has succeeded.
3. **Positional exploitation** (hardcoding probe timing): a genuine hole, closed structurally by probe jitter (§6.1).

Safety pin under all three: no amount of pattern learning can fabricate a coined token that was never shown. There is no scoring path that bypasses actually retaining conversation content. Held-out seeds close the residual gap for official runs.

## 11. Baselines at launch

Launch requires **3+ honest baselines** published with full run contracts and ledgers:

1. **Claude Code** (frontier model, default config) — the mainstream agent baseline.
2. **Codex CLI** (GPT-5.5 subscription target) — second independent agent baseline. v0.4 official runs set `model_auto_compact_token_limit=218000`, a pro-baseline intervention equal to 80% of the measured 272k input ceiling and disclosed in the contract. The default headless behavior is context-window death and is documented as the less generous baseline.
3. **Bare-LLM full replay** — the control arm: no agent, entire history resent every turn. Establishes the "no memory strategy" reference point for both accuracy and cost, and demonstrates why the naive approach dies with scale.
4. **JARVIS Code** (maintainer entry, GPT-5.5 subscription target) — driven by the external product runner documented in `spec/agents/jarvis-code.yaml`; provider token capture is accepted only when provenance is confirmed, otherwise the meter remains `agent_submitted`.

**Candidate pool beyond launch:** the baseline set is deliberately extensible — a new agent joins by filling `spec/agents/_template.yaml` and passing a LongHaul-100 pilot. **Hermes** and **OpenCode** have provisional contracts in `spec/agents/`, but they are excluded from the official GPT-5.5 matrix until launchability fishing verifies authentication, model selection, continuation semantics, and whether usage is cumulative or per-turn. If GPT-5.5 cannot be launched, the agent is excluded with `target model not launchable`; no substitute model is used.

The maintainers' own agent runs under identical rules and is reported alongside — including any axes where it loses — with maintainer status disclosed. Pilot runs precede official runs: each baseline's real behavior at context exhaustion (auto-compact, crash, refusal) is observed in a pilot before the scored run.

## 12. Open questions (v0.1 → v0.2)

1. **Seed uniformity tolerances** (§5): what statistical bands define "homogeneous difficulty"? Proposal: publish the validator with hard thresholds; official seed sets must pass all checks.
2. **Composite score:** should a single headline number ever exist (e.g. accuracy at a token budget)? Deferred; two-axis stays canonical for v1.
3. **Per-turn subscription gauge automation** (layer 3): rate-limit header logging exists for some providers; scope for v1 is start/end + 100-turn checkpoints only.
4. **Turn content domain:** v1 template world is project/office-flavored (tasks, decisions, artifacts, quantities). Additional domains (personal-companion, ops/incident) as future seed families?
5. **Repo layout:** proposal — `longhaul-bench/spec` (this RFC + scoring spec), `longhaul-bench/generator`, `longhaul-bench/harness`, `longhaul-bench/results` (ledgers + evidence). Alternative: monorepo until v1 ships. *(Maintainer decision needed.)*
6. **Statistical reporting:** minimum seeds per official entry (proposal: 3 held-out seeds, report mean ± range), and whether tiers below 1K are required or optional for a leaderboard row.

### Resolutions (v0.4, 2026-07-06)

- Dense-8k is the single official density. Lean remains a control/calibration profile.
- Headline tiers are t100/t300/t500; t1000 is a stress tier.
- Codex CLI official compaction limit is `218000`. `250000` is sensitivity-appendix only.
- Plant count is calibrated before official publication: summary-capacity fishing, t100 ladder `50/100/200/300`, then t300 confirmation for the final 1-2 candidates.
- Dense headline probes are tail evaluation, oldest planted facts first. Online probes are `reinforced` diagnostics and do not drive dense headline recall.
- Band recall is primary; weighted overall is secondary.
- Compaction inference requires the three-signal rule described in §8.

### Resolutions (v0.2, 2026-07-06)

- **§12.5 Repo layout → monorepo until v1 ships.** Single repo with `spec/`, `generator/`, `harness/`, `results/` top-level dirs; split into separate repos only if/when v1 launch demands it. (Mirrors the "no domain until it earns one" decision.)
- **§12.6 Statistical reporting → 3 held-out seeds per official entry, report mean ± range.** Tiers below the entered tier are optional but encouraged.
- **License → Apache-2.0 confirmed** (consistent with the maintainers' existing OSS).
- §12.1 (tolerance bands), §12.2 (composite score), §12.3 (per-turn gauge), §12.4 (domains) remain open for v0.3.

## 13. Positioning vs. related work

| Family | Representatives | What LongHaul-Bench adds |
|---|---|---|
| Memory-QA over conversation logs | LongMemEval, LoCoMo, StoryBench (2506.13356), MemoryAgentBench (2507.05257) | Interactive delivery to a *live agent* (not offline QA over a transcript); token economics; state mutation + abstention |
| Long-horizon task execution | LH-Bench, UltraHorizon (2509.21766), WildClawBench, AgentLongBench | Conversation-state focus rather than task completion; forgetting curve as first-class output |
| Long-run monitoring | SentinelBench | Deterministic answer key; agent-agnostic harness |
| Surveys | "Memory in the Age of AI Agents" (2512.13564) | An actual measurement instrument for the gap the surveys describe |

The specific combination — **persistent conversational state (update / separation / abstention) + token economics + agent-agnostic interactive harness + 1,000-turn scale** — has no occupant that we could find (survey re-verification scheduled before launch).

## 14. Normative machine-readable artifacts (`spec/`)

The prose in this RFC is explanatory; these files are the contract. Generator, harness, and scorer are built against them, in that dependency order:

| Artifact | Producer | Schema |
|---|---|---|
| `script.jsonl` | generator | `spec/schemas/script.schema.json` |
| `answer_key.jsonl` | generator | `spec/schemas/answer_key.schema.json` |
| `ledger.jsonl` | harness | `spec/schemas/ledger.schema.json` |
| `gauge.jsonl` | harness (subscription-billed runs) | `spec/schemas/gauge.schema.json` |
| `result.json` | scorer | `spec/schemas/result.schema.json` |

Judging semantics between them: `spec/SCORING.md`. Baseline drive contracts: `spec/agents/{claude-code,codex-cli,bare-replay}.yaml` — invocation templates are fixed now; fields marked `pilot: TBD` (context-exhaustion behavior, gauge exposure) are locked during the LongHaul-100 pilot and published before any official run. The harness — keeping an agent alive and honest for 1,000 turns — is acknowledged as the harder half of the build; the pilot tier exists to de-risk exactly that.

## 15. Roadmap

1. **RFC v0.1 (this document)** → maintainer review → v0.2 with open questions resolved.
2. **Generator:** extend the existing 10K-run generator with answer-key emission, trap planting, probe scheduling with jitter, and the seed-uniformity validator.
3. **Harness:** interactive turn delivery + per-agent drive adapters (headless CLI, SDK, ConPTY) + token ledger collection.
4. **Pilot runs:** all baselines on LongHaul-100; observe context-exhaustion behavior; fix run contracts.
5. **Official runs:** held-out seeds, tiers 100→1K, publish curves + ledgers.
6. **Launch:** spec + generator + harness + 3 baselines + our own entry, all public on github.com/longhaul-bench; site on longhaul-bench.github.io.
