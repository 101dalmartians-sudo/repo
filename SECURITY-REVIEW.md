# Directors Portal security review summary

Date: 6 December 2026

This review covers the local working tree, including uncommitted remediation.
The deployment and its storage, proxy, credentials and database were not
inspected. A commit containing only this report does not include those fixes.

## Findings

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟠 HIGH | `.env`, `aspireacademy/settings.py` | 2; 25 | A Django key remains tracked and in reachable Git history; it also matches the pre-existing DEBUG-only fallback. Actual deployment usage is unknown. | 10/10 |
| 2 | 🟠 HIGH | `render.yaml` | 9, 29 | The checked-in production blueprint automatically deploys and runs migrations. The live configuration and target were not verified. | 10/10 |
| 3 | 🟠 HIGH | `aspireacademy/media_views.py` | 27-40 | Path checks and file opening are separate, allowing a potential filesystem race if an attacker can change checked paths. Hard-link and external delivery bypasses are also unverified. | 9/10 |
| 4 | 🟠 HIGH | `aspireacademy/media_views.py` | 15-24 | Anonymous assignment-file delivery was reproduced before the local denylist fix. Administrator, Student and Teacher workflows and external delivery controls require deployment verification. | 10/10 |
| 5 | 🟠 HIGH | `apps/leadership/views.py`, `apps/leadership/models.py` | 11-24; 125-158 | Finance-category filtering cannot identify misclassified financial content. All Director Leadership access is blocked locally; the unconnected review mechanism depends on human classification and is not sufficient to restore access. | 10/10 |
| 6 | 🟠 HIGH | `Dockerfile`, `Dockerfile.prod` | — | Both images copy their build context. The untracked `.dockerignore` is intended to exclude secrets and private data, but its effective context and existing images were not verified because Docker is unavailable. | 10/10 |
| 7 | 🟠 HIGH | `apps/accounts/models.py` | 24-36 | Director profile creation previously stripped privileges from an existing Administrator. The local model now rejects privileged accounts; bulk changes, legacy overlap and the User-save signal still need review. | 10/10 |
| 8 | 🟡 MEDIUM | `apps/accounts/management/commands/migrate_staging.py` | 12-31 | The local staging guard detects target mismatches, but cannot distinguish production if the expected values themselves identify it, and ordinary `migrate` bypasses the guard. Separate credentials, networking and independent target verification are required. | 10/10 |
| 9 | 🟡 MEDIUM | `aspireacademy/media_views.py` | 15-24 | The generic Finance receipt URL is denied to Administrators; an alternative authorized uploaded-receipt endpoint has not been established. | 9/10 |

The original static symlink-alias bypass returned private synthetic bytes.
Local changes reject static symlinks, nested links, traversal and resolved
paths outside the media root; the race above remains. Invalid database URLs
also previously fell back silently to SQLite; the local settings now fail
explicitly. External proxy or object-storage bypasses remain unverified.

## Verification and release decision

- Focused local security and migration-guard tests: 38/38 passed.
- Full local regression suite: 130/132 passed. The two failures match the
  previously documented assignment-notification and reports-text baseline.
- Django checks and migration consistency checks passed; an isolated SQLite
  migration preserved an existing synthetic Leadership resource and made it
  restricted by default.
- YAML parsing and static Compose assertions passed. No Docker build, runtime
  Compose validation, PostgreSQL connection or production access was performed.
- GitHub push, isolated staging and production release remain **not ready**.
  Staging requires separate credentials and database, verified target and
  recovery point, working media permissions, HTTPS and storage/proxy controls.

Credential rotation, removal of `.env` from the index, history cleanup and
production migration changes require separate authorization. Removing the
file from the index alone would not erase history or copied credentials.
