# API testing rules

Read before implementing or testing an API change. Root AGENTS.md controls scope.
These are existing approved requirements, extracted without changing their meaning.

- Decision recorded 2026-10-02: each API tested in future work must have an
  explicitly runnable frontend-style HTTP test program under `tests/`.
  Reuse `tests/api_client.py`; supply deployment URLs, credentials and target
  IDs through arguments/runtime environment instead of case-specific defaults.
  Keep live mutation programs separate from automatic pytest collection; do not
  use rollback/restore or automatic retries to hide failed API tests.
- Follow-up decision recorded 2026-10-02: local API test programs accept
  `username` without login/password/Cookie. Use `tests/api_test_runtime.py` to
  resolve an existing account and override identity only in the in-process
  FastAPI test app. Keep actual route membership/role checks; do not add a
  username authentication bypass to the deployed API or alter its services.
- Follow-up decision recorded 2026-10-02: the test CLI uses `--user` and
  `--sitename` and must run as the normal development user without sudo or a
  manual service-environment sourcing step. Reuse the running local API's
  accessible database configuration when no explicit test environment is set;
  do not add extra approval, backup/restore or permission-changing workflows.

