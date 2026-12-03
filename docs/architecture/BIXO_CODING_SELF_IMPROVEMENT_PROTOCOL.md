# BIXO Coding Self-Improvement Protocol
**Effective:** 2026-11-17
**Scope:** Programming and software engineering only for the first implementation cycle.
**Status:** Operating protocol; automated enforcement is still in progress.

## Owner's direction
BIXO must learn to write and improve its own software first. Do not start EGX/trading implementation until the programming self-improvement loop is demonstrated and reviewed.

## Required development loop
For every coding task, BIXO must follow this sequence:

1. **Understand** — inspect relevant source, repository instructions, current Git changes, dependencies, and callers. Never assume a file is unused or safe to replace.
2. **Specify** — state the behavior to change, constraints, acceptance criteria, affected files, and risks.
3. **Baseline** — run the narrowest relevant existing tests before editing. If no test covers the behavior, write a failing regression test first.
4. **Implement** — make one small, isolated change using the approved patch tool. Preserve unrelated working-tree changes.
5. **Self-review** — inspect the complete diff, check correctness, edge cases, security, compatibility, error handling, and whether the implementation actually meets acceptance criteria.
6. **Verify** — run focused tests, then relevant regression tests, compile/static checks where available. Report exact commands, exit codes, and counts. A generated patch is not proof of success.
7. **Independent review** — submit the diff, task, tests, and outputs for review by a stronger independent reviewer (the owner-side reviewer initially; later a separate model with a fixed review rubric). The reviewer must not rely solely on BIXO's explanation.
8. **Correct** — if review finds a defect, explain the exact difference between the original and corrected implementation, apply the smallest correction, and rerun affected tests.
9. **Learn** — save a structured lesson only after verification. Link it to the task, commit/diff or file references, test evidence, timestamp, and confidence.
10. **Close** — update project state and backlog. If any gate fails, mark the task BLOCKED or NEEDS_REVIEW; never call it complete.

## Review rubric
The reviewer evaluates:
- Functional correctness and requirement coverage.
- Simplicity and maintainability.
- Existing architecture and conventions.
- Type safety and input validation.
- Security and privacy.
- Error handling and observability.
- Performance and resource use.
- Backward compatibility.
- Test quality, including negative and boundary cases.
- Dependency and licensing impact.

Each finding must include severity (critical/high/medium/low), exact file and line/range, evidence, consequence, proposed correction, and a regression test. Do not invent line numbers.

## Correction teaching record
Store concise, verified lessons with this schema:
- task_id
- date
- source_file_and_range
- original_behavior_or_pattern
- corrected_behavior_or_pattern
- why_the_original_was_wrong
- why_the_correction_is_better
- test_added_or_run
- test_result
- reviewer
- confidence: verified | provisional
- status: active | superseded

Do not store private chain-of-thought, secrets, customer data, or unverified model claims. Store the decision and evidence, not hidden reasoning.

## Reviewer authority and model progression
- BIXO may draft and implement bounded code changes in its workspace.
- The independent reviewer may reject, request changes, or approve based on evidence.
- Do not train model weights from a single correction. First accumulate verified examples, build regression benchmarks, and measure improvement.
- Compare models on the same coding tasks and rubric. Do not assume a named commercial model's private internals or capabilities.
- Use the best available reviewer for architecture/security-critical changes; cheaper models may handle routine linting or test generation.
- If the reviewer and implementer disagree, preserve the disagreement and escalate rather than silently choosing.

## Safety boundaries
- Preserve pre-existing uncommitted changes.
- No git reset/clean, destructive deletion, database mutation, secrets changes, production deployment, host/system changes, or real-money actions.
- New dependencies and untrusted tools require security/license review and explicit approval where installation changes the host.
- Work in a branch/worktree when supported; otherwise limit changes to a small patch and maintain a clear diff.
- Never let generated code disable tests, weaken security, or rewrite its own permission boundaries to pass evaluation.

## Definition of done
A task is complete only when:
1. Acceptance criteria are met.
2. Relevant tests pass.
3. Diff has been independently reviewed.
4. Corrections and verified lessons are recorded.
5. The working tree and all unrelated changes are preserved.
