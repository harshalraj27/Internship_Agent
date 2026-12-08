# 010 — Eligibility rules, open-role scoring, speculative signals

**Context.** SPEC §6 Phase 2 asks for deterministic eligibility (with per-rule reasons and the
quoted JD line), deterministic scoring with 30/25/20/15/10 default weights, and a hiring-signal
score for speculative targets with a per-signal breakdown.

## Eligibility (`opportunities/eligibility.py`, rules `e1`)
The worst verdict wins (INELIGIBLE > UNCERTAIN > ELIGIBLE). Rules:
- **Degree programme.** A title for PhD, MBA or high-school students → INELIGIBLE.
- **Location and work authorization.**
  - In India → ELIGIBLE.
  - Outside India with a work-authorization quote → INELIGIBLE, with the quote.
  - "Remote" with no country → UNCERTAIN.
  - Outside India with no quote → UNCERTAIN ("check before applying").
- **Graduation year.**
  - Years stated without 2028 → INELIGIBLE.
  - 2028 among the stated years → ELIGIBLE.
  - Not stated → UNCERTAIN.
- **Branch.** A degree field named in the JD (CS, ECE…) → UNCERTAIN with the quote. Never
  auto-decided (SPEC).
- **Export control.** The extractor's quotes, plus the shared regex run over the raw JD as a
  backstop → UNCERTAIN with the quote. Never ELIGIBLE or INELIGIBLE (SPEC).
- **Season.** Winter, fall or spring in the title without summer → UNCERTAIN.
- **Research.** A research role is flagged and hidden by default; it is not a verdict.

Candidate facts (graduation year 2028, home country India) live in `config/scoring.yaml`
`candidate:`. They come from SPEC §2.2, which is already committed.

## Open-role scoring (`opportunities/scoring.py`)
Each dimension scores 0 to 1.
- **skill_overlap**: units covered / units.
  - A one-of group is one unit, met by any option.
  - A preferred skill counts 0.5.
  - "Mentioned" skills are never counted as missing.
  - With no skills extracted the score is a neutral 0.5, labelled as such.
- **project_relevance**: the share of required units covered by the single best project.
- **role_alignment**: a table per family (targets 1.0, data_science 0.8, … other_eng 0.3).
- **experience**: an internship with no "2+ years experience" requirement scores 1.0.
- **preference**: India 1.0, remote with no country 0.5, outside India 0.2.

The owner's skills are those of CONFIRMED claims, **excluding caveat claims** (a limitation is
never a selling point; decision 007). The variant pick looks for role-tag overlap with the title
family first, then bullet-skill overlap with the JD. Ties keep the `variants.yaml` order.
`weights_version` is a hash of the weights section, so every stored score says which weights
produced it.

## Speculative signals (`opportunities/targets.py`)
Each signal scores 0 to 1. Weights are 35/25/15/15/10.
- ft_roles_india: n/10.
- india_presence.
- intern_history: 1.0 if a target-family intern posting was seen in India, 0.5 if elsewhere.
- size_stage: only when the owner supplies it.
- skill_overlap: rules-based taxonomy skills from the company's relevant India FT JDs and
  approved pages.

**A signal with no data is left out, and the weights are renormalized over the rest.** So a
no-board company is ranked on what we know, not penalized for what we can't see. The breakdown
stores each signal's value, note, weight and share.

**Why.** Every number is reproducible from stored data, and every verdict carries the line that
caused it. When the owner labels 30 JDs, wrong rules and weights can be found and tuned instead
of guessed at.
