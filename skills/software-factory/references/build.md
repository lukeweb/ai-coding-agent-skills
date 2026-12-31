# Build phase

The lead's steps in a feature run once the spec and design are approved (`roles/lead.md`, step 6): tasks, results,
tests, code reviews and delivery. Read this file only then; spec and analysis runs never need it. Everything in
`roles/lead.md` still applies (*Run state*, *Reviews*, *Gates*, *Calling a peer*, *Rules*).

## Steps

1. **Baseline.** Before the first task. With no `checks` configured every gate fails: ask the user for the project's
   test, lint and build commands first. Run the gate once as a baseline where every task will run, in a fresh worktree
   of the base: `git worktree add --detach .agent-workflow/worktrees/baseline BASE`, `python3 scripts/gate.py
   .agent-workflow/worktrees/baseline BASE RUN/gates/baseline.md`, then remove that worktree. A failing baseline is
   reported, not fixed: a check that passes in the primary tree but fails there needs something a worktree lacks
   (installed dependencies, a gitignored local file such as `.env`); tell the user, and never copy a secret file into a
   worktree. If a check's output lists files under `.agent-workflow/` (a tool that does not read `.gitignore` scans the
   worktrees), tell the user to exclude that folder in the tool's config.
2. **Tasks.** Own the task list and order. Each task holds: the task and its acceptance criteria, the requirements it
   covers, files in scope (including the supporting files it needs: tests, shared helpers, config, `.env.example`, docs,
   changelog, migrations; a task that changes an exported name has every file that uses it in scope, tests included:
   search for them before the brief), out of scope, the `protected_paths` (and any of them the task may change),
   constraints, base commit, and tests that must pass. Give each task to one implementer entry (*Assigning tasks*) and
   append `references/roles/implementer.md` to its `impl` or `fix` brief without reading it. A worktree has no
   uncommitted spec, so the brief carries the text of the requirements and acceptance criteria the task covers, not a
   path to the spec. A worktree sees committed files only: prepare it as in *Worktrees for dependent tasks*. Register
   each task with its risk (`roles/lead.md`, *Run state*: `add TASK --title --risk`, the rating from *Assigning tasks*).
   Parallel tasks only in `advanced` (`roles/lead.md`, *Calling a peer*: `limits.parallel_tasks`); a task whose peers
   start a dev server gets its own port, `dev_ports.base + dev_ports.step × task number` (the next ports for its
   reviewers and testers), named in the brief. With testers configured, run them around each task (*Testing*).
3. **Results.**
   - A `write` result: peers never commit, so read its work with `git -C WORKTREE status --porcelain` and `git -C
     WORKTREE diff` plus every untracked file it lists (never a secret file: one there is a finding; empty dotfiles such
     as `.bashrc` or `.gitconfig` that a `claude` sandbox leaves are placeholders: never stage them). Check that only
     files in scope changed (a protected file included only if the scope names it). An `impl` or `fix` result must show
     under *Verification* the task's tests, lint and type check run with the brief's commands and exit 0: a `COMPLETE`
     without them is not accepted, so no tester or reviewer ever sees code its author has not run. Record `REVIEWED TNN:
     accepted|rejected — reason` in `decisions.md`. A rejected result: `reject TASK TNN` (`roles/lead.md`, *Run state*).
   - **In one command.** Accepted and recorded as `REVIEWED`: `scripts/integrate.py RUN TASK TNN WORKTREE FROM [--allow
     GLOB]… -- PATHS` with exactly the paths you reviewed does the next three points (commit, `accept`, gate, apply
     with the before-tests first, `apply`) and stops at the first failure, saying what is left. Before-tests stop after
     `accept`. Record the range it prints in `state.md`. The points below are its rules, and for the cases it leaves to
     you (after-tests; a fix of a task whose first gate failed; `advanced` with several results).
   - **Result commit.** In the worktree, stage exactly the reviewed paths, compare `git diff --cached
     --name-only` with them, run `scripts/check-staged.sh` there (by its absolute path) and commit only when it exits
     0, as `result: TNN` on the worktree's own branch, never the run's branch. Commit in worktrees with `git -c
     core.hooksPath=/dev/null commit`: the project's hooks would run peer-written code with your rights. Record the
     range `FROM..RESULT` in `state.md` (`FROM`: the seed commit, else the base commit) and run `accept TASK TNN
     --commit RESULT --from FROM`. Every later step uses that range: the gate, reviews, the after-tests' seed, and
     applying.
   - **Gate.** `factory_state.py RUN gate TASK WORKTREE` runs `scripts/gate.py` on the task's commit itself and writes
     `RUN/gates/TASK-rN.md`. It runs the `checks` defined in `factory.yml` (never commands a peer suggests), fails
     when there are none, and fails when the range changes a `protected_paths` file; pass `--allow GLOB` only for a
     protected file the approved task scope names (one `--allow` per file), and record why in `decisions.md`. FAIL
     (exit 3): no tester or reviewer is called on that commit; give a fix task to the author (the gate file is its
     input) or reject the result. A FAIL that was not the commit's fault (a missing `--allow`, a wrong check in
     `factory.yml`): run `gate` again on the same commit with `--reason TEXT`; it counts no fix round. A gate that
     could not run at all (invalid config) is refused and records nothing: fix the cause and run it again. Only real
     exit codes count, never a peer's claim.
   - **Apply** with `git -C WORKTREE diff --binary FROM RESULT | git apply --check`, then without `--check`, to the
     primary tree; record it in `state.md`. Several results (`advanced`): one at a time in task order, running the
     checks after each. A diff that does not apply: do not merge it by hand; give the task again, prepared on top of
     the work already applied (*Worktrees for dependent tasks*), or stop and ask the user. Before-tests are the
     exception (*Testing*). Then `apply TASK`.
   - Per task, in this order: the browser check, if the task needs one, and the testers' *after* phase (*Testing*), then
     the reviews (`roles/lead.md`, *Reviews*, and
     *Code reviews*), each call registered first (`call TASK TNN test|review`); when every result is in, `reviewed
     TASK`; then fixes and fix reviews, or `done TASK`. `reviewed` needs every result `COMPLETE`; for one that is not
     (*Testing*, 4), call again or record `INCOMPLETE TNN: accepted — reason` in `decisions.md` and report the gap.
     Verify each tester and reviewer finding in the code before accepting or rejecting it, with a reason in
     `decisions.md`; verify only what you act on.
   - The author of the code or test fixes accepted findings, in the same worktree on top of its `result: TNN` commit
     (create a new one, seeded with that work as below, if the old one is gone). Accept, commit (`fix: TNN round N`)
     and apply the fix like a result; the fix review gets the range from the previous commit (`result: TNN`, or the
     last fix) to the new fix. Register the call as `fix` and accept it like a result; it then goes through the gate,
     apply and reviews again. Rounds count per task: at most `limits.fix_rounds`, then *After the fix-round limit*.
4. **Deliver.** Every task is `done` or `dropped` (`status`). Check whether the base branch moved since the run's base
   commit (`git fetch` if it has a remote, then compare): if it did, tell the user, bring the run's branch up to date
   with it (a git branching skill if installed; conflicts are the user's call) and treat the result as a new integrated
   change. Build the `final` worktree (*Code reviews*), run the gate on it (`gate.py WORKTREE BASE RUN/gates/final.md`),
   run the `final-review` (registered with `call final TNN review`) and act on its findings like any other. Skip the `final-review` when it would review the same
   code again: one task, no fix round, no base change, and the final range equals the task's reviewed range; the code
   review then counts as the final review (record that in `decisions.md`). Then get the user's final approval (gate
   `final`, `roles/lead.md`, *Gates*), stage explicit paths, run `scripts/check-staged.sh` and commit only when it exits
   0. Push only after separate approval; with `delivery: pr`, after that approval push the run's branch and open a
   pull request (`gh pr create`, the final report as its body); never merge it. When the user leaves the change
   uncommitted, keep the `final` worktree's branch as a backup: after its worktree is removed, `git branch -m BRANCH
   factory/backup-RUN_ID` (local only, never pushed), and name it in the final report. Close the Herdr panes this run
   opened, clean up (*Helper subagents*) and write the final report.

## After the fix-round limit

Show the user the open findings and the rounds so far, and ask: continue (with their guidance), accept the task as it
is, or drop it. Their answer goes verbatim into `RUN/feedback-TASK-N.md`; then `feedback TASK FILE` gives the task a
new budget of `limits.fix_rounds` and the next fix brief carries the file. Accepting as it is: record it in
`decisions.md` and `done TASK`. Dropping: `drop TASK --reason`, undo nothing applied without the user, and say in the
final report what the dropped task leaves out.

## Assigning tasks

An implementer entry is an agent and a model, run as a CLI process or as your subagent, so the same agent on two models
gives two choices. Give each task to one entry and record the entry and a one-line reason in `state.md`:

1. **Decisions first.** A task that needs the conversation or a decision: make the decision and put it into the brief.
2. **Size and risk.** Rate the task: *simple* (small and fully specified: boilerplate, a rename, a config or docs
   change; tests for existing code only when no tester is configured, otherwise that is a regression tester's task),
   *normal*, or *hard* (unclear edge cases, concurrency, security, data migrations,
   several modules). A simple task goes to the cheapest entry that can do it, a hard one to the strongest; when unsure,
   the stronger.
3. **Strengths.** Match the task to `strengths` and `model_strengths` under the entry's agent in `factory.yml`.
   Without them, use what you know of the model; for a model you do not know, ask the user or avoid it for hard tasks.
4. **Files.** Tasks running at the same time never share files.
5. **Rejected work.** When you reject a cheaper entry's result (`REVIEWED … rejected`), give the task again to a
   stronger entry. The author of an accepted result fixes its review findings.
6. **Failed entry.** A failed call drops the entry for the run (`roles/lead.md`, *Calling a peer*, 5): give its
   unfinished tasks and fixes to the next suitable entry by these rules and tell the user. With no implementer left,
   stop and ask.

## Helper subagents

Mechanical jobs that need no project knowledge go to a helper subagent on your tool's smallest model (Claude: Haiku):
each of your own steps re-reads your whole context, a helper's steps do not. Only these jobs, each from the template
`assets/helper-brief.md` with the exact commands and the result you expect from each; never a single command (the
brief costs more than it saves). If your tool cannot start a subagent, do the job yourself.

- **Set-up** (before the first task): create the run's branch, the baseline gate (step 1) and the task worktrees with
  their dependency installs (*Worktrees for dependent tasks*); the helper reports each exit code.
- **Final worktree** (step 4): create it from the base commit and apply every accepted range in order; you check its
  status and commit it as `final: whole change` (*Code reviews*). It may run next to the last reviews.
- **Cleanup** (after delivery): the run's worktrees and their branches hold only work that is already on the run's
  branch, or that was rejected or dropped. The brief lists exactly: each worktree of this run (`state.md`), checked by
  you first with `git -C PATH status --porcelain`, to remove with `git worktree remove PATH` (`--force` only where you
  saw nothing but empty sandbox placeholders such as `.bashrc` or `.gitconfig`; a worktree with any other change stays,
  and you tell the user); each worktree branch whose commits are applied, rejected or dropped, to delete with `git
  branch -D BRANCH`. The run's own branch is never on the list: it holds the delivered change until the user merges it.
  Nor is a `factory/backup-*` branch (*Deliver*).
- **Backup check** (at the next run's set-up, or when the user says the change is committed): for each
  `factory/backup-*` branch, `scripts/backup-check.sh BRANCH` exits 0 when every file the backup changed is the same in
  `HEAD`: then `git branch -D BRANCH`. On any other exit code keep it and tell the user.

A helper runs only the listed commands, one per call, reports each with its exit code and changes nothing else (no
checkout, reset, push or other branch). Check its report (`git worktree list`, `git branch --list`, the gate file)
before you go on, and record what it did in `state.md`.

## Worktrees for dependent tasks

Create each task's worktree from the base commit (`references/handoff-protocol.md`). When the task builds on accepted
work that is not committed yet (earlier tasks applied to the primary tree, or an approved library: install it there
yourself, `references/libraries.md`), apply that work in the new worktree and commit it there as
`seed: TNN builds on TMM, TKK` before the call (stage explicit paths and run `scripts/check-staged.sh`, as for a result
commit). The seed commit stays on the worktree's own branch, never on the run's branch; record it in `state.md` and
take the task's diff against it.

**Dependencies.** A new worktree has no installed dependencies or build output, and peers have no network. Before the
first call in a worktree, install the dependencies there yourself with the project's own command from its lockfile
(for example `npm ci`, `uv sync --frozen`, `go mod download`), never adding or upgrading one, and run the `checks`
once; record the command and its exit code in `state.md`. If it fails or needs something you cannot provide, tell the
user and expect the peer to report its tests as not run.

## Testing

Only when `roles.tester` is configured (required in `advanced`). Before testers run, every acceptance criterion in the
task has an ID; give IDs in the brief where the spec has none. Per task, choose the test types and record them with
the reason in `state.md`:

| Type | When |
| --- | --- |
| `general` | every task |
| `regression` | the task changes existing code (also a bug fix, a migration, a changed public interface); tests for existing code |
| `security` | the change touches `security_paths`, or the spec has security requirements |
| `performance` | the spec has performance criteria, or the task fixes an analysis `P` item |
| `e2e` | the change touches `ui_paths`, or the spec describes user flows the task changes |

Each type is its own dedicated call with its own brief, also when one entry does several types. Resolve each type with
`factory_config.py resolve tester.TYPE [N]`; prefer an entry of another agent or model than the task's implementer
(`roles/lead.md`, *Reviews*, *Eligible*). Append `references/roles/tester.md` to every `test` brief without reading it,
and name the type, the phase, the criteria with IDs, the files in scope (shared fixtures included only when the tester
may change them) and, after the code, which tests the implementer wrote. When tests must start processes and the
tester's sandbox may refuse them (Codex write mode does), or need the network (`yarn` through Corepack downloads Yarn;
Playwright browsers), say in the brief that you run those tests yourself.

1. **Before the code.** For each chosen type, a `test` brief (phase *before*, call kind `test`) on a worktree from the
   base commit: general and e2e tests from the spec, regression characterisation tests, security negative tests, the
   performance baseline. Accept each result like any `write` result, including its result commit, but do not apply it to
   the primary tree: tests meant to fail would break the checks there. Seed the accepted tests into the implementer's
   worktree, and tell the implementer which tests are expected to fail until it is done. A before-test is accepted as
   failing only when it fails because the feature is missing. When the implementer reports a before-test as wrong, check
   it; if it is wrong, its tester fixes it in a `fix` call (the implementer never changes it). When the implementation
   is accepted, apply the before-tests' range first, then the implementation's.
2. **After the code**, only when needed: for a high-risk task, or when the before-tests, a review or the gate leave a
   gap (a criterion no test checks, behaviour the code added that the spec covers); record which and why in
   `state.md`. Otherwise the gate's run of the before-tests and the implementer's tests is the after-code check. A
   needed type gets a second `test` brief (phase *after*) on a worktree seeded with the change and the earlier tests
   (one seed commit); its result range is the after-tests only, applied like any result. A failure is a finding: a fix
   task for the implementer (code wrong) or the tester (test wrong).
3. **Browser check**, between the gate and the review, for a task whose result depends on layout, focus, scrolling or
   timing: a simulated DOM (jsdom) has no layout, so tests and a code review can both pass a rule that fails in a
   browser. It is an `e2e` `test` call (phase *after*): the tester writes a script or test that drives the real
   component in a real browser at several speeds and sizes, runs it, and keeps it for the fix rounds. You never write
   it; where the tester's sandbox cannot start a browser, you run it and give the output to the next call. No `tester`
   or no browser: report the behaviour as not checked. Try a fix for such a finding with the script before the last fix
   round is used.
4. **Results.** `PARTIAL`, `BLOCKED`, `not run` and flaky mean missing coverage, never a pass: record it, and run the
   command yourself where the tester could not (an e2e suite that needs a browser or a running service), or report it
   as untested. A type the tester reports as not applicable needs your acceptance with a reason. Re-run every test the
   `checks` do not include (e2e, performance) after each fix round, yourself or with a new tester call.
5. **Overlap.** Merge a security tester's and a security reviewer's findings about the same problem into one.

Implementer unit tests never count as independent coverage. Without a tester, the final report says that no
independent tests were written.

## Code reviews

What `roles/lead.md`, *Reviews*, leaves to the build phase:

- **What they read:** each part in the worktree that holds its result commit, in read mode (`WORKDIR` = that
  worktree), with its range (`FROM..RESULT`, `RESULT..FIX`); a task whose code and tests are in different worktrees
  gets one range per part, each named in the brief. The seed is context, not the task's work. For `final`, create a
  worktree from the base commit, apply every accepted range in order, commit it there as `final: whole change` and
  give the range `BASE..FINAL`. The brief carries the requirement text with IDs, the authors, the check results and
  the testers' results as facts, never your conclusions; for `final` also the earlier independent review of each part
  (call id, reviewer's model), so a reviewer on an author's model does not report those parts as
  unreviewed. It lists the cases the plan checks by hand (by you or the user) so the reviewer does not spend its call
  re-checking them.
- **Reviewers without a shell** (`claude` in read mode, `antigravity`, `engine: api`) cannot run git: put the diff of
  each range (`git diff FROM RESULT`, which includes new files once committed) in the brief, and for an `api` agent
  the needed surrounding code too. If that is too large, or the runner refuses the brief because the diff holds
  secret-looking test data, use another eligible entry and record why. An `antigravity` reviewer works in the
  project root with the diff inline, never in a worktree: its deny rules are verified only there.

## Final report

For each requirement: the test that covers it, who wrote it (tester or implementer) and its result. Then coverage that
is missing (no tester, `PARTIAL`, `not run`, flaky), accepted and rejected findings with reasons, the checks actually
run with their exit codes, skipped steps, peers used, the run's usage (`factory_state.py RUN usage`), and anything
unresolved.
