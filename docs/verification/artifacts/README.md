# Failure artifact (TEST-5)

`e2e-99-trace.zip` is the Playwright trace of **E2E-99** (`e2e/tests/artifact.spec.ts`): a copy of the
two-browser spec E2E-22 that deliberately asserts the wrong section (Conclude instead of IDS) after the
facilitator advances, so it fails and Playwright keeps the trace. It is excluded from the normal run.

Reproduce and open:
```
cd e2e
E2E_ARTIFACT=1 npx --no-install playwright test --grep @artifact     # fails by design
npx --no-install playwright show-trace ../docs/verification/artifacts/e2e-99-trace.zip
```
The trace shows both browsers, every action and network call, and the failing assertion:
`agenda-item-conclude` expected `aria-current="step"`, received `""` (the follower is correctly in IDS).
