# Review criteria

Shared criteria for the three review axes. When the review runs in sub-agents, the lead pastes the sections
each one needs into its prompt, because sub-agents cannot see this file.

## Severity

- **Critical:** breaks the build, wrong results, data loss, a security hole, or a missing core requirement. Blocks merge.
- **Important:** likely bug in a realistic case, missing error handling or tests for risky code, a broken documented
  standard, or a partly done requirement. Should be fixed before merge.
- **Minor:** a smell, naming, small clarity or consistency issue. Mark non-blocking comments `Nit:`, `Optional:` or
  `FYI:` so the author can tell what is required.

## Do not flag

- Problems that existed before this change (check the merge-base version, `git show MB:<path>`), unless the
  change makes them worse.
- Anything a configured linter, formatter or type checker enforces.
- Nitpicks a senior engineer would not raise, and personal preferences not backed by a documented standard.
- Code deliberately silenced with an ignore or suppression comment.
- Issues that depend on specific inputs or state, unless you can name a realistic input or state that triggers them.
- Anything you cannot verify from the code you read. "If you are not certain an issue is real, do not flag it."

## Risk triage (Correctness axis)

Rate each changed file before reviewing it, and spend the depth on High:

- **High:** authentication, authorization, cryptography, secrets, external calls, money or value transfer,
  concurrency, data deletion or migration, and any removed validation or check.
- **Medium:** business logic, state changes, new or changed public APIs.
- **Low:** tests, documentation, comments, logging, formatting.
- **Not reviewed line by line:** generated, vendored and lock files, and binaries. List them; flag only
  unexpected ones (for example a lock file changed with no dependency change).

Classify by risk, not by size. Treat "small change" and "just a refactor" as High until the code shows otherwise.

Raise severity one level when:

- a new function has no tests, or validation changed while its tests did not;
- a removed check came from a commit whose message mentions fix, security or CVE (`git log -S'<code>'`,
  `git blame MB -- <file>`), or code removed for security comes back (regression);
- a modified function has many callers (count with `git grep -n '<name>('`); say how many.

## Smell baseline (Standards axis)

From Fowler, *Refactoring* (2nd ed.), ch. 3. Each smell is a judgement call (Minor unless it clearly hurts),
never a hard violation. A documented repo standard always wins. Skip smells that do not fit the language.
Scope-related findings (features nobody asked for) belong to the Spec axis, not here.

- **Mysterious Name:** the name doesn't say what the thing does or holds. Fix: rename it.
- **Long Function:** a function too long to understand at a glance. Fix: extract well-named pieces.
- **Long Parameter List:** many parameters, often passed through. Fix: group them or pass an object.
- **Large Class:** a unit with too many fields or responsibilities. Fix: split it.
- **Duplicated Code:** the same logic in several hunks or files. Fix: extract it and call it from both.
- **Global Data / Mutable Data:** state changed from many places. Fix: encapsulate it, limit who can change it.
- **Feature Envy:** code uses another unit's data more than its own. Fix: move it to that data.
- **Data Clumps:** the same few fields or parameters always travel together. Fix: bundle them into one type.
- **Primitive Obsession:** a primitive stands in for a domain concept. Fix: give the concept a small type.
- **Repeated Switches:** the same switch on the same type in several places. Fix: polymorphism or a shared map.
- **Shotgun Surgery:** one logical change needs scattered edits. Fix: put what changes together in one place.
- **Divergent Change:** one module is edited for unrelated reasons. Fix: split it by reason to change.
- **Message Chains:** long `a.b().c().d()` navigation. Fix: hide the walk behind one method.
- **Middle Man:** a unit that mostly delegates onward. Fix: call the real target directly.
- **Refused Bequest:** an implementer that ignores most of what it inherits. Fix: use composition instead.

## Excuses to reject

| Excuse | Response |
| --- | --- |
| "Small change, quick look" | Severity comes from risk, not size; a two-line change can be critical. |
| "I know this code" | Familiarity hides problems; read the changed code and its callers. |
| "Just a refactor" | Refactors break invariants; treat as High until the code shows otherwise. |
| "No tests, not my problem" | Missing tests on risky code raise severity. |
| "Looks good" | Never conclude without having read every changed hunk in scope. |
