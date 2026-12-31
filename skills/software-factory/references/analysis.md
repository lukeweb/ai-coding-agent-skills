# Analysis runs

The lead reads this for an analysis run (the user asks to analyse an existing project or part of it, or to write
missing specs) and when a feature touches an area without a spec (*Baseline*). An analysis run changes no code: it
delivers specs of the current behaviour and a report of findings.

## Flow

1. **Set up** as in a feature run (lead step 1). Agree the spec format (lead step 3).
2. **Capability map.** Read the docs, the entry points and the project structure, then list the capabilities (for
   example auth, billing, the public API, the CLI), each with its main paths, whether a spec exists and a size
   estimate. The user chooses which to cover and how deep (gate `idea`). Nothing chosen: stop.
3. **Analyse.** A separate architect (`roles.architect.separate_agent`): `true`, always; `false`, never; `auto`, when
   the user chose more capabilities than `auto_above_tasks` (each capability counts as one task; record the count in
   `state.md`). Without an
   architect, do the architect's *Analysis work* yourself. Use the first architect entry; with a large map, send one
   brief per group of capabilities (task `analysis-architect`), one after another: finish the first group, its
   review included, before the next, so a problem shows early and a usage limit loses at most one call. Other
   architect entries take groups only when the user asks; then each gets a different set, not the same brief. Save
   each peer's specs yourself where the spec format keeps them, and its report items in `analysis-report.md`.
4. **Review.** Each spec goes to one `reviewer.spec` entry (`reviewer.design`, else `code`) of another agent, or
   another model, than the one that wrote that spec (task `spec-review-reviewer`, `references/roles/reviewer.md`
   appended), in at most `limits.design_rounds` rounds (`roles/lead.md`, step 5). It checks each claim against
   the code: true, false or unsupported, with `path:line`, and important behaviour missing. Decide on each finding as
   usual. Analysis runs change no code, so no tester runs; test gaps go into the report (`T` items).
5. **Approve.** Show the user the specs and the report. The user approves the specs (gate `spec`) and picks which
   report items, if any, should become feature runs later. Mark approved specs as describing the current behaviour.
6. **Deliver.** Commit the approved specs (gate `final`, `scripts/check-staged.sh`, explicit paths; push only after
   separate approval). The report stays
   in the run folder; commit it (for example to `docs/analysis/`) only if the user asks.

This flow replaces lead steps 4–6 (questions, spec and design, build); steps 1 and 3 still apply, and no baseline gate
runs: an analysis run builds nothing. Ask open questions in one batch at step 5. An analysis run never changes code,
even to fix a bug it finds.

## Report

`analysis-report.md` in the run folder. One table per category; empty categories are left out.

| Category | What goes in |
| --- | --- |
| Bugs | behaviour that is wrong or contradicts docs, specs or obvious intent |
| Security | unsafe input handling, secrets in code, weak authentication or authorisation, exposed data |
| Performance | N+1 queries, unbounded loops or loads, missing pagination, caching or indexes, blocking calls |
| Missing features | what the docs, the UI or the data model promise but the code does not do; half-finished flows |
| Feature proposals | additions that would clearly add value, given what the project already does |
| Maintainability | duplication, dead code, outdated dependencies, missing error handling, unclear structure |
| Test gaps | important behaviour without tests |

Each item: an ID (`B1`, `S1`, `P1`, `M1`, `F1`, `D1`, `T1`), a one-line description, the evidence (`path:line`),
`confirmed` (seen in code or a test) or `suspected`, severity or value (High, Medium, Low), a rough effort (S, M, L)
and a suggested next step. Never include a secret: name the file and line, write `[secret]`.

Order the summary at the top by what the user should look at first: High bugs and security items, then the rest.

## Baseline

In a feature run, when the area the feature changes has no spec: before the feature's spec, write a short spec of the
current behaviour of that area only (the architect's *Analysis work*, limited to it, without a report beyond what is
found along the way). With OpenSpec, the feature then becomes a change against that baseline. The baseline is approved
together with the feature's spec.
