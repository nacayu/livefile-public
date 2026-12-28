# Document Archetypes

Choose the primary archetype from the reader's job. A document can combine types, but state the primary job and order around it.

## Design / architecture

**Reader job:** decide whether a proposed system or option is sound.

Recommended order:

1. Decision summary: problem, recommendation/status, confidence.
2. Context and constraints: users, workload, current architecture, non-goals.
3. Current vs target system and a small data-flow diagram.
4. Options considered, including baseline; compare quality, cost, risk, reversibility.
5. Interfaces and lifecycle: inputs, outputs, state, failure handling, deployment.
6. Validation plan: hypotheses, controls, metrics, thresholds, resource assumptions.
7. Risks, unresolved decisions, confirmed owners only, sources.

Use ADR-style records for decisions after they are made. Mark assumptions, proposals, and accepted decisions visibly. Do not present an experiment hypothesis as a proven root cause.

## Demo / walkthrough / onboarding

**Reader job:** understand the project quickly and reproduce one meaningful path.

Recommended order:

1. One-sentence promise and what the reader will see/do.
2. A short overview: one diagram, system boundary, only the terms needed next.
3. A concrete happy path with input, action, output, expected result.
4. Common failure modes and recovery.
5. Deeper architecture, limitations, prerequisites, and links.

Keep the first viewport short. Put exhaustive history, reference tables, and large glossaries behind navigation or disclosure. Label screenshots and demo outputs with environment and date.

## Plan / roadmap / experiment plan

**Reader job:** know what happens next and what evidence permits progression.

Include:

| Field | Meaning |
|---|---|
| Goal | Observable outcome |
| Current evidence | What is actually implemented or run |
| Step / gate | Ordered action and dependency |
| Owner / date | Confirmed value, otherwise “unassigned” / “not scheduled” |
| Resource | Measured value or explicitly labeled estimate |
| Acceptance | Artifact, metric, control, and threshold |
| Stop / fallback | What result pauses, rejects, or changes the plan |

Separate original schedule from current status. End each gate with a reviewable artifact or a decision.

## Survey / research review

**Reader job:** form a grounded view of a field and its relevance.

Recommended order:

1. Scope, date cutoff, search/source method, coverage limits.
2. Taxonomy or question map.
3. Comparison by mechanism or claim, not a flat paper list.
4. For each claim: source, task/setup, evidence, limitations, transfer boundary.
5. Trends and disagreements.
6. Project implications separated into fact, inference, and proposal.
7. Stable links and access dates.

Do not transfer a paper metric or capability to the local system without a comparable evaluation.

## Experiment report / log

**Reader job:** determine what was actually run, what changed, what the evidence supports, and what should happen next.

Recommended order:

1. Outcome/status summary and the question being tested.
2. Experiment identity: code/config/checkpoint/data versions, environment, dates, owner if confirmed.
3. Hypothesis and competing explanations; distinguish planned from executed.
4. Controls and exact method, including deviations from the plan.
5. Results with metric definitions, units, domains, sample counts, variance, and representative bad cases.
6. Interpretation with evidence strength, limitations, and what the result does not establish.
7. Decision, follow-up experiment, stop/rollback criteria, and links to artifacts.

Never infer a causal explanation from one correlated metric or combine incomparable evaluation domains into a single verdict. Preserve raw artifact locations.

## Status / weekly update

**Reader job:** learn the current state and the next coordination action quickly.

Use a date and clear time boundary. Group by goal or workstream, then label **done**, **in progress**, **blocked**, and **next**. Include an owner only if confirmed, and state the blocker or dependency concretely. Separate a historical plan/date from current status; do not leave expired milestones looking active. Link to evidence or the canonical work item rather than copying long technical detail.

## Decision record / ADR

**Reader job:** understand what was decided, why, and when it should be revisited.

Keep the record compact: status/date, context, decision and scope, alternatives rejected with reasons, consequences/tradeoffs, evidence, and revisit trigger. An unapproved proposal is not an accepted decision. Link the detailed design or experiment rather than duplicating it.

## Reference / handbook

**Reader job:** find a correct answer or procedure while performing a task.

Organize by task or lookup question, not by the order in which the material was collected. Put prerequisites, exact commands/interfaces, expected output, failure recovery, and version scope near each procedure. Provide a concise contents/navigation structure and mark deprecated or version-specific behavior. Keep rationale in a linked design document when it would interrupt lookup.

## Revision / existing document

**Reader job:** find the requested information without losing detail or trust.

1. Reproduce the defect in the actual delivery surface.
2. Locate whether the cause is source content/CSS, reader CSS/sanitization, viewport, or stale delivery.
3. Preserve factual coverage and comments where practical. If source text moves, note which anchors may become stale.
4. Fix the narrowest responsible layer; do not compensate with repeated content or unrelated service changes.
5. Re-render and inspect the opening viewport and affected sections; check links and overflow.
