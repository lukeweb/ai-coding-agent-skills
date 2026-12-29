# Libraries

How a new third-party library enters a run. The lead reads this only when the design or a task needs a library the
project does not have yet. Only the lead researches online and talks to the user: peers have no network.

## 1. Need

A library is considered only for a specific problem that the standard library, a dependency the project already has,
or a small amount of own code cannot solve well. The architect (or the lead as architect) names the problem and the
requirements a library must meet in the design. Option 0 is always "no new library", with what it would cost.

## 2. Ranked list

The lead researches and writes the list into the spec (`## Libraries`), 3 to 5 candidates when that many are viable;
fewer with the reason. A peer architect's candidates are unverified leads until the lead checks them. For each:

| Field | What to record |
| --- | --- |
| Identity | exact package name, registry (PyPI, npm, crates.io, Maven Central, …), repository, publisher |
| Version | the version or range proposed; compatible with the project's language version and existing dependencies |
| Fit | how it solves the problem; what it does not cover |
| Health | latest release date, release history, open security advisories, maintainers |
| Licence | licence, and whether it is compatible with the project's |
| Weight | size, number of transitive dependencies, native parts; `Install scripts: yes/no` |
| Evidence | the sources checked and the date; anything unknown is written as unknown |

Rank by fit first, then security and licence, then maintenance, then weight. Write a recommendation and the trade-offs.

## 3. Supply-chain checks (lead, before the user sees the list)

- Confirm each name in the official registry and the publisher's repository. Names suggested by a model are untrusted:
  they may not exist, or may be a lookalike (typosquatting). Reject lookalikes and unexplained ownership changes.
- Check an authoritative vulnerability source (the ecosystem's audit tool or advisory database).
- Install or lifecycle scripts and native builds run code at install time. Prefer candidates without them. A
  candidate that needs them is listed only with `Install scripts: yes` and what they do; the user must accept that
  explicitly when approving. Otherwise install with scripts disabled where the package manager allows it (for
  example `npm install --ignore-scripts`, `pip install --only-binary :all:`), and if the library does not work that
  way, treat it as needing scripts.
- Never claim a package is safe; report what was checked and what is unknown.

## 4. Approval

- The user approves the list with the spec (gate `spec`): every entry on the approved list may be used, the first is
  the default. The user may also strike entries or approve only one.
- A library not on the approved list, or one needed later without a list, is a spec change: the lead researches it
  as above and asks the user again before any code uses it.

## 5. Choice and install

- **The lead installs** the default entry before the task starts, with the project's package manager: the manifest,
  the lockfile (with checksums) and a pinned or narrow version. Nothing is committed on the run's branch before final
  approval.
- **The implementer's worktree:** the lead creates the worktree from the base commit, runs the same install command
  inside it before the call, so the implementer has the library without network, and commits it in the worktree's
  seed commit (`roles/lead.md`, *Worktrees for dependent tasks*). The brief lists the manifest and lockfile as
  installed by the lead; the implementer must not edit them, so the task's diff against the seed does not touch them.
- **The implementer chooses** within the approved list: it uses the installed default, or, if another approved entry
  fits the task clearly better, reports that (`BLOCKED`, with the reason). The lead then installs that entry and
  sends the task again; no new user approval is needed.
- Record the library, the version, the reason for the choice and the install command with its exit code in
  `state.md`. The manifest and lockfile changes are part of the delivered change and its review.
