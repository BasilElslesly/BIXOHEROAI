# Review Snapshot Status

- Snapshot date: 2026-12-03
- Repository: BasilElslesly/BIXOHEROAI
- Purpose: initial source publication for independent external review
- Branch: main
- This is a source snapshot, not a claim that the platform is production-ready or fully verified.

## Publication boundaries

Excluded intentionally: .project personal/project memory, .bixo-backups, backups (including database dumps), data, var, logs, .state, .bixo-lab, projects generated sandboxes, local env files, local virtual environments, node_modules, model weights, local service overrides, and runtime secrets.

## Verification state at publication preparation

- GitHub CLI authentication is available to Linux account basil through the OS keyring.
- The owner account has repo scope. workflow scope was not confirmed.
- A transient systemd --user process successfully ran gh auth status; the orchestrator runs under the same Linux user. This proves account-level CLI access in the user service environment, not that every BIXO agent has an authorized GitHub tool exposed.
- Live user services and machine-specific configuration are not represented by this source snapshot.
- No full test-suite result is claimed here.

## Reviewer cautions

- This publication is an independent source snapshot; excluded personal data and database backups are not part of its history.
- Architecture documents may be proposals, historical reports, or status snapshots. Verify dates and code before relying on them.
- Report missing evidence explicitly. Do not convert unknown status into a pass.

## Initial local validation (2026-12-03)

- Python compile check: passed for core/agent-orchestrator/app, apps/assistant, apps/fino/backend/app, apps/sira, shared, kernel, and services.
- Full pytest collection: blocked because openpyxl is missing from the available test environment (tests/unit/test_workspace_indexer.py).
- Retry excluding that collection blocker: 1,213 passed, 10 failed; pytest stopped at the configured maximum of 10 failures. The failures include stale source assertions, missing optional Hermes vendor source (excluded from this snapshot), and capability/skill inventory expectations. These are recorded as unresolved, not waived.
- The test suite emitted 17 warnings.
- git diff --check reports existing whitespace issues in imported/updated files; they are not automatically rewritten as part of publication.
- Secret-pattern scan found no production credential file or key. One match is in tests/unit/test_content_guard.py and is test fixture content; it must be inspected as a false positive by reviewers.
