# CLAUDE_PEER_REVIEW - Build smoke manifest: PL-0444 engines listed as bundled (PR #113)

- Reviewer: Claude Code independent peer reviewer (did not author the change)
- Source: Sekiph82/PackLab PR #113, branch fix/build-smoke-bundled-engines, head b8f412a7, base e9b5d4a1
- Verdict: CLAUDE_PEER_AUDITED_PASS (no blocking findings; 2 LOW advisories)

## Change
apps/windows-studio/src/packlab_studio/build_smoke.py: EXTERNAL_DEPENDENCIES_NOT_BUNDLED=("Blender",),
BUNDLED_EXTERNAL_PROCESS_ENGINES=("COLMAP","OpenMVS"); manifest adds key bundled_external_process_engines.
tests/studio/test_build_smoke.py: new test ties names to tools/packaging/engine_bundle_manifest.json engine ids.

## Verification
- Claim true: windows-studio-build.yml:1096-1106 stages engines into build\windows-studio\PackLabStudio\engines
  and executes colmap.exe; PackLabStudio.iss:27 recursively packages StageDir, so engines\ is installer input.
- Redistribution remains blocked: "Enforce redistribution clearance" (:1192-1206) gates installer; engine
  registry entries unresolved pending legal review (:1098-1100). The manifest key does not assert licence clearance.
- Consumers: no workflow/tool/test reads external_architecture_dependencies_not_bundled; installed smoke
  (:1328-1347) and pl0351 clean installer smoke (:154-196) read only status/network/revision/version/groups;
  no strict schema, so the new key is compatible. Historical PL-0349/0350/0351 records are superseded evidence.
- Mutation: revert to old literal, old constant, drop OpenMVS, drop new key, full base revert -> new test fails (5/5).

## Evidence (reviewer-run, local worktree at b8f412a7)
- pytest tests/studio/test_build_smoke.py tests/ci/test_windows_studio_build_workflow.py: 22 passed
- ruff check core apps server tools tests: All checks passed
- mypy --no-incremental core apps server tools: no issues in 352 source files
- GitHub Actions run for b8f412a7: NOT_VERIFIED by this reviewer (coordinator checks PR CI before merge)

## Advisories (follow-up, non-blocking)
- A1 LOW tests/studio/test_build_smoke.py:313-315 - source-text inspect assertions are brittle; replace with a
  behavioural test that runs run_frozen_capability_smoke() with patched probes and asserts the written JSON.
- A2 LOW build_smoke.py:53-54,403-404 - bundled list is a static declaration; the pre-staging packaged smoke
  (workflow :1023) writes it before engines exist (:1096). Optionally verify engines/ presence in frozen mode or
  label the field as declared packaging intent plus redistribution NOT_CLEARED.
