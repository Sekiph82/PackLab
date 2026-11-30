# CLAUDE_PEER_REVIEW - PL-0499 / PL-0500 pack component declarations and sustainability figures - V01

Reviewer: Claude Code independent peer reviewer (subagent), 2026-11-30. Read-only review.
Source: PR #77, branch feat/pl-0500-pack-sustainability, HEAD 28e982f6 (worktree pl0502-review).
Files: core/src/packlab_core/pack_sustainability.py, tests/core/test_pack_sustainability.py.
Task lines (origin/main TASKS.md:996-997): PL-0499 product-contact flag + engineering material
fields, no chemistry engine (compatibility is FormuLab PL-0511); PL-0500 pack-to-product ratio,
material mass split, declared recycled content from declared component masses.

Verdict C: PASS_WITH_FINDINGS.

Evidence (reviewer-run):
- tests/core/test_pack_sustainability.py: 10 passed.
- PR #77 at review time: signing-material scan SUCCESS, "Locked Python quality" not yet concluded.
- Arithmetic re-derived for the fixture: pack 42+4+2 = 48 g; ratio 0.048; shares 87.5/8.33/4.17 %;
  recycled 42*0.30 + 2*0 = 12.6 g over 44 g declared = 28.64 %; coverage 44/48 = 91.67 %. Matches.
  units_per_pack multiplies mass (1.5 g x 10 = 15 g).
- Honesty: undeclared recycled content is not counted as 0 % - reported as % of declared mass plus a
  coverage figure, None when nothing is declared. Any ESTIMATED mass -> figure_status ESTIMATE with
  the ids listed; SUPPLIER_DECLARED is not presented as weighed. The note disclaims LCA, EPR filing
  and certified claims. No chemistry: product_contact is a flag only; docstring defers
  compatibility to FormuLab.
- Validation: empty list, duplicate ids, non-positive/non-finite masses, pct outside 0..100 or NaN,
  units_per_pack < 1 or bool, blank id/name, unknown family are all refused.

Findings:
1. LOW - StrEnum fields are validated but not normalised (pack_sustainability.py:72-73): a plain
   string ("HDPE", "ESTIMATED") is accepted and stored as str (reviewer probe: type str). It works
   because StrEnum compares equal to str, but the declared field type is not honoured, and an
   unknown value raises a bare ValueError "'XX' is not a valid MaterialFamily" instead of a
   PackSustainabilityError code. The parametrised test (test file line 98) accepts either, hiding
   this. Fix: object.__setattr__(self, "material_family", MaterialFamily(...)) in try/except ->
   PackSustainabilityError("unknown_material_family") / ("unknown_mass_source").
2. LOW - product_contact is not type-checked (line 55): reviewer probe PackComponent(..., "no") is
   accepted and the component is listed under product_contact_components. The flag feeds
   product-safety review; require type(product_contact) is bool.
3. LOW - non-str component_id/name raise AttributeError (line 63) instead of the module error.
4. NIT - revision_id depends on component list order (same pack reordered -> new revision);
   product_net_mass_g is mass only (products declared by volume must be converted by the caller);
   rounded share percentages need not sum to exactly 100.

Limits: core-only module, no UI/storage consumer yet; no real supplier declarations exercised.
