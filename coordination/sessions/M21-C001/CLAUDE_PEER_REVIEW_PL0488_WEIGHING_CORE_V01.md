# CLAUDE_PEER_REVIEW - PL-0488 weighing core (slice 1, core only) - V01

Reviewer: independent Claude reviewer subagent (did not author the code). Base HEAD 547feef7, staged uncommitted diff:
`core/src/packlab_core/cad_adapter.py` (+11), `core/src/packlab_core/interior_from_weighing.py` (new, 138), `tests/core/test_interior_from_weighing.py` (new, 109).

## Verdict: CHANGES_REQUIRED (one MEDIUM input-validation finding; physics otherwise sound)

## Evidence run by the reviewer
- `pytest tests/core/test_interior_from_weighing.py -p no:cacheprovider`: 9 passed.
- Mutation check (each restored with `git checkout --`; staged diff confirmed unchanged at 3 files, +258):
  - water density 0.998 -> 1.0: SURVIVED (tests derive the fill mass from the same imported constant).
  - `abs(mismatch) > MAX` -> `mismatch > MAX`: SURVIVED (no over-full / outer-model-too-large case tested).
  - drop opening from area: killed. `empty * density`: killed. threshold 0.05 -> 0.5: killed. cavity without material subtraction: killed. `not value > 0` -> `value < 0`: killed.
- Probes (direct calls): `filled_mass_g=inf` -> inner_volume inf, mismatch NaN, **no warning**, record hashed with `Infinity`/`NaN`; `outer_area_mm2=inf` -> wall 0 mm, no warning; `density_g_cm3=True` and `opening_area_mm2=True` accepted; `density_g_cm3="1.0"` -> raw TypeError; `material=["x"]` -> raw TypeError; NaN inputs are refused (via `not value > 0`, range checks).

## Findings

**MEDIUM-1 interior_from_weighing.py:88-90, 97, 111 - infinities pass validation and yield a silent, warning-free record.**
`not value > 0` rejects NaN but accepts `inf`. With `filled_mass_g=inf`, `mismatch = (-inf)/inf = NaN`, `abs(NaN) > 0.05` is False, so the result has no warning and `as_dict()` emits non-standard JSON (`Infinity`, `NaN`) into the sha'd provenance record. `outer_area_mm2=inf` gives a 0 mm wall with no warning. Fix: `math.isfinite(value)` in the loop, and the same for `density` and `opening_area_mm2`; also reject `bool` for `density_g_cm3`/`opening_area_mm2` and non-number density with a typed refusal rather than TypeError (and non-str `material`). Add one parametrized case for `inf`.

**LOW-2 tests/core/test_interior_from_weighing.py:29-31,44 - water density is tautologically tested.** `_weigh` uses the imported `WATER_DENSITY_G_ML`, so any value passes. Pin it: assert a literal (e.g. 100 g of water -> 100.2 ml at 0.998) once.

**LOW-3 tests - mismatch sign untested.** Only the under-fill (positive mismatch) path is covered; add an outer-model-too-small/over-weighed case (negative mismatch) so `abs()` is pinned.

**LOW-4 interior_from_weighing.py:8-11,122-123 - the cross-check barely sees the material.** Mismatch = (V_outer - m/rho - V_water)/V_water; the material volume is a few % of the cavity (synthetic jar: 21 cm3 vs 262 ml), so picking HDPE instead of PET moves mismatch by ~1-3 % and will not trip 5 %. The cross-check mainly validates the Design Model outer size and the brim fill; the wall thickness is directly proportional to 1/density and is not checked by it. Docstring and warning text say "wrong material"/"check the material" as if detected - reword (e.g. "mainly checks the outer size and the fill; the wall depends directly on the material you chose") so the owner does not read a clean result as a material confirmation.

**LOW-5 interior_from_weighing.py:115 - mean-wall approximation biases thin.** Spreading volume over the OUTER area (instead of the mid-surface) underestimates thickness by about t/(2R) per curved wall and counts corners once; the lip-top annulus sits in the brim disc. Synthetic 1 mm jar gives 0.977 mm (-2.3 %), test tolerance 0.9-1.1 accepts it. Acceptable for a mean, but state it in the docstring/as_dict (e.g. "mean over the outer surface, slightly low on small radii") so no-one reads it as a local thickness.

**LOW-6 interior_from_weighing.py:52 - `scale_state: METRIC_UNVERIFIED` is ambiguous.** In a kitchen-scale record "scale" reads as the weighing scale. Rename to e.g. `outer_model_scale_state` or add `scale_reading_state: OWNER_ENTERED_UNVERIFIED`. Provenance otherwise honest: DERIVED_FROM_OWNER_WEIGHING, DEFERRED_OWNER_VALIDATION, nothing claims measured/verified.

**LOW-7 API fit for the Studio slice (not blocking slice 1).**
- The record has no outer-geometry identity; when Studio feeds it from the saved Design Model BREP, include `cad_shape_geometry_digest(handle)` (exists in cad_adapter.py) in `inputs` for traceability.
- Studio must supply `opening_area_mm2` and guarantee the solid is closed at the brim; for a neck/closure model (threads, support ring, or a solid that includes a cap) outer V and area include non-cavity features: threads/ring are material and count correctly in V, but a cap modelled as part of the solid would inflate V and area. Document that the input must be the body without closure, closed at the brim (the water level).
- `cad_shape_volume_and_area` (cad_adapter.py:1371-1379) returns signed BRepGProp volume without checking solid closure/validity; a shell or reversed solid gives 0/negative and is then refused as `input_not_positive` with a generic message. Acceptable; a typed "outer model is not a closed solid" check would read better in Studio.
- Material keys are case-sensitive (`"pet"` -> material_unknown); fine if Studio uses a picker.

## Physics/units check (OK)
- Water 0.998 g/ml at 20 C (0.9982): correct; ml == cm3, `*1000` to mm3 correct; using 1.0 would be a 0.2 % error, harmless either way. Air buoyancy (~0.1 %) and kitchen-scale resolution (1 g on a 20-30 g part is 3-5 % of the wall estimate) are not modelled; worth one line in the owner text later.
- Cavity identity V_outer(closed at brim) = V_material + V_cavity(to brim) is correct when "brim full" means filled to the same plane that closes the solid. A narrow neck makes brim-fill meniscus/overflow error larger relative to nothing; fine.
- Densities PET 1.38, HDPE 0.95, PP 0.90 g/cm3 match the task line and common grades.
- 5 % threshold: reasonable vs scale and model error; warning text is owner-readable.

## Required before PASS
MEDIUM-1 (finite checks + typed refusals + an inf test). LOW-2/3 strongly recommended (two tiny tests). LOW-4..7 may be follow-ups.

---

# R1 re-review (staged diff now 3 files, +304)

## Verdict R1: PASS_WITH_FINDINGS (no blocking findings)

Evidence run by the reviewer:
- `pytest tests/core/test_interior_from_weighing.py -p no:cacheprovider`: 16 passed.
- Mutations (each restored with `git checkout --`; staged-diff sha256 identical before/after; basetemp deleted): water density 0.998 -> 1.0 killed; `abs()` removed killed; `isfinite` check removed killed (2); case-folding removed killed; water `/` -> `*` killed (2). The V01 survivors are now killed.
- Probes: `opening_area_mm2=inf` and `density_g_cm3=NaN` -> `input_not_positive`.

Resolution of V01 findings:
- MEDIUM-1 RESOLVED. interior_from_weighing.py:89-106: every number, including density and opening, must be a finite, non-bool int/float > 0 (opening 0 allowed via the substitution at :95). A non-str material gives `material_unknown` (:105). The record can no longer carry inf/NaN.
- LOW-2 RESOLVED. The test pins `WATER_DENSITY_G_ML == 0.998`. The `/` vs `*` formula is also killed through the fixture.
- LOW-3 RESOLVED. There are now over and under cases; the 10 % small model pins `abs()`.
- LOW-4 RESOLVED. :8-12 and :140-144 no longer claim the material is checked; the docstring states the wall scales with 1/density.
- LOW-5 RESOLVED. :14-15 documents the thin bias (about 2 %) and that the value is an average.
- LOW-6 RESOLVED. `outer_model_scale_state` is used at :59 and asserted in the test.
- LOW-7 DEFERRED as agreed. The docstring (:16-17) documents the input contract: body without closure, closed at the brim, caller passes the mouth disc. The geometry digest and closed-solid check move to the Studio slice and must be tracked there.

Remaining findings (non-blocking):
- INFO-R1-1 interior_from_weighing.py:95: `opening_area_mm2=False` passes, because `False == 0` substitutes 1.0. It is recorded as 0, which equals the default, so this is harmless. A bool check before the substitution would make it strict.
- INFO-R1-2 interior_from_weighing.py:104: density and opening failures share the code `input_not_positive`. The message names the field, so this is acceptable. Studio may want field-specific messages later.
- Carry-forward to the Studio slice: include `cad_shape_geometry_digest` in the inputs, and give a typed refusal for a non-closed or reversed outer solid (`cad_adapter.py:1371-1379` returns signed BRepGProp values without checks).

Scope reminder: this is core slice 1 only, on synthetic exact shells. PL-0488 stays unchecked until the Studio slice, neck-finish recognition (b) and owner real weighing evidence exist. Nothing in this code claims a measured or physically verified result.
