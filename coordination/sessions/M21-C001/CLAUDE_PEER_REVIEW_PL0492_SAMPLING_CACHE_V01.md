# CLAUDE_PEER_REVIEW: PL-0492 surface sampling cache (V01)

Reviewer: independent Claude Code reviewer subagent (did not author the change).
Scope: staged, uncommitted diff in worktree `povu-mandate-f058dc` on top of ff8ccfbb
(`core/src/packlab_core/cad_adapter.py`, new `tests/core/test_cad_surface_sampling_cache.py`).
Task item: PL-0492 "~10 s label add (double CAD sampling)".

## Verdict: CHANGES_REQUIRED (test only; production change is sound)

The production change is safe. The new test is tautological: it still passes when the
production cache is removed. Fix the test and this becomes a PASS.

## Findings

### MEDIUM-1: the new test does not test the production cache (tautological). Mutation-verified.
`tests/core/test_cad_surface_sampling_cache.py:19-21` replaces `cad_adapter._sample_regions` with
`functools.lru_cache(maxsize=8)(fake)`. That wraps a cache the test built itself, so the
"reused" and "sampled again" checks (lines 22-26) test the test's own `lru_cache`, not the
`@functools.lru_cache` at `cad_adapter.py:1093`. The faked digest (line 13) also means the
digest part of the key is never checked.
Mutation: I replaced `@functools.lru_cache(maxsize=8)` at cad_adapter.py:1093 with a comment
and ran the test. Result: `1 passed`. I then restored the file exactly. `git diff` (unstaged) was
empty and the staged diff was unchanged.
Fix: do not wrap the fake. Instead count calls one level down on a real registered shape, for
example the `_box()` helper from `tests/core/test_cad_label_surface_analysis.py`. Call
`_sample_regions.cache_clear()`, sample twice, then assert `a is b` and that
`_sample_regions.cache_info().hits == 1`, or monkeypatch `_shape_for_handle` with a counter.
I ran that probe and the production code passed it: `same True 150 CacheInfo(hits=1, misses=1, maxsize=8, currsize=1)`.
The bad-bounds check on line 28 is valid and still needed: validation stays outside the cache.

### LOW-1: test fixtures can bypass the collision guard, which matters more now
`tests/core/test_cad_boolean.py:37` writes `_SHAPE_REGISTRY["cad-shape:test-box"] = ("test-fixture", shape)`
directly, with a constant digest, for boxes of different sizes. If a future test samples that
handle, the cache key (handle, "test-fixture", bounds) would return regions from an earlier box.
Today nothing samples it: there are no sampling callers in cad_adapter or in that test. This is a
test-hygiene note. A cache-correctness note at that line, or a real digest, would avoid surprises.

### INFO-1: re-registering the same handle returns faces from the earlier shape object
`_registered_shape_build` (cad_adapter.py:1281-1285) replaces the registry's shape object when
the digest matches. The cache then still returns `_runtime_face`s from the previous object,
which the cache also keeps alive. The probe confirmed this: re-registering an identical box
returned the cached tuple. The two shapes are byte-identical BREP, and no caller compares a
cached face with faces explored from `_shape_for_handle(...)`. All `IsSame` comparisons
(label_metric_surface_binding.py:1052, 1092; blender_label_render_overlay.py:351) stay within one
sampling result. So this is harmless today.

## Checks performed (answers to the coordinator's questions)
1. Cache safety
   - The key is the frozen `CadShapeHandle` plus the registry digest plus 4 validated ints.
   - `cad_shape_geometry_digest` runs first. Unregistered or popped handles still raise before
     any cache lookup, and `test_cad_validation.py:118` (pop/restore) is unaffected.
   - The collision guard (1283-1284) means one handle_id always maps to one digest.
   - Exceptions are not cached.
   - `CadSurfaceRegionSample` is `frozen=True, slots=True` and the result is a tuple. Callers
     only use `replace(...)`, which makes copies (test_label_metric_surface_binding.py:291).
   - `_runtime_face` usage in the three callers is read-only: IsSame, Orientation(),
     BRepAdaptor_Surface, BRepTools.UVBounds_s, TopExp_Explorer. A grep found no Reverse,
     Orientation(set), Location(set), BRepMesh, Move or Nullify on these faces.
   - Threads: these faces already shared TShape/Geom handles with the registry shape that worker
     threads used before this change, so the cache adds no new kind of sharing. CPython's
     `lru_cache` is thread-safe. A concurrent miss can compute twice, which is benign.
2. Tamper checks are unchanged
   - label_metric_surface_binding.py:276-282 still recomputes the analysis and refuses
     `verified_analysis != analysis`. The cache can only be filled from the registry, so a
     tampered analysis object still differs.
   - Digest refusal is still in place: binding :1069-1070, analysis :274-278.
3. No existing test is masked. Tests that patch sampling do it at the caller module level
   (test_cad_label_surface_analysis.py:208-229, test_label_metric_surface_binding.py:162-165,
   271-293), above the cache. No test injects an OCP failure on a later call.
4. Memory: at most 8 tuples, each bounded by `maximum_regions` (default 8192 regions with up to 5
   points each). Worst case is tens of MB, typically far less (box: 150 regions). The shapes are
   pinned by the never-evicted registry anyway, which is a pre-existing unbounded registry, not
   introduced here.

## Tests run by the reviewer (worktree source; pytest pythonpath from pyproject)
- tests/core/test_cad_surface_sampling_cache.py, test_cad_label_surface_analysis.py,
  test_label_metric_surface_binding.py, test_blender_label_render_overlay.py,
  test_cad_validation.py, test_cad_boolean.py: 46 passed.
- tests/studio/test_labels_per_part.py, test_label_open_off_ui_thread.py,
  test_labels_export_library.py, tests/core/test_pl0391_label_mockup_demo.py,
  test_cad_adapter.py: 48 passed, 3 skipped.
- Mutation (decorator removed): new test still passes, so the test is tautological.
- Real-box probe: cache hit with identical tuple; bounds refusal still raised.
Basetemp removed afterwards. Working tree matches the staged index.

## Not verified
- The author's timings (1.46 to 0.77 s, 1.19 to 0.40 s) were not re-measured.
- No real-app check was done.
- No CI run was checked.

## R1 (re-review after the test rewrite)

### Verdict R1: PASS_WITH_FINDINGS (LOW-1 and INFO-1 accepted as recorded limits)

- **Production code is unchanged since V01.** `cad_adapter.py` still has staged blob index `bb9d6643..13d97171`, so the V01 findings on cache safety, tamper checks, masking and memory still apply.
- **MEDIUM-1 is resolved.** `tests/core/test_cad_surface_sampling_cache.py` (staged blob `1b36d3a4`) now uses a real registered box (`_box`) and the real `_sample_regions` cache. It checks:
  - `cache_clear()` works.
  - Sampling twice returns the same tuple (`is`), with `hits == 1`.
  - Different bounds give a different tuple, with `misses == 2`.
  - The bool bound (`maximum_faces=True`) is still refused before the cache.
  - The analysis built from cached sampling equals an analysis built after `cache_clear()`.

### Mutation checks (my own; each file restored from the index with `git checkout --`)
After each mutant, `git diff` (unstaged) was empty and the staged diff was unchanged.

| Variant | Result |
|---|---|
| No mutation (baseline) | 1 passed |
| `@functools.lru_cache(maxsize=0)` (decorator kept, caching disabled) | 1 failed |
| Decorator removed | 1 failed |

The `maxsize=0` mutant is the meaningful one: it fails on the caching behaviour (`is` / hits), not just on the missing `cache_clear` attribute.

### Tests run
- Label surface analysis, the new cache test, metric surface binding and Blender label overlay suites, run together: 35 passed. The global `cache_clear()` causes no ordering interference.
- Basetemp removed afterwards.

### Remaining limits
- **LOW-1 (open):** `test_cad_boolean.py:37` writes to the registry directly, bypassing the guard, with a constant fake digest.
- **INFO-1 (open):** re-registering a byte-identical shape keeps returning the cached faces from the earlier shape object.
- **Not verified:** the author's timings were not re-measured, there was no real-app check, and no CI run was checked.
