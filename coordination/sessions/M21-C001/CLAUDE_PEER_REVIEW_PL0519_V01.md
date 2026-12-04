CLAUDE_PEER_REVIEW PL-0519 V01 — PR #120 head 58f94360 base 906f261a — CHANGES_REQUIRED
Evidence (reviewer-run): pytest print_fit+label suites 116 passed; ruff clean; mypy 354 files clean.
Mutations 13: 10 killed; survived M3 (>= vs >), M6 (wrap angle <= vs <), M12 (unprojected wrapped panel-edge QZ).
Geometry: projection r(sin((w/2+g)/r)-sin(w/2r)) and cos(w/2r) X-dim independently derived CORRECT; front-view is a conservative supplement, not the GS1/ISO substrate (arc, X-multiple) metric.
MEDIUM: M1 record not bound to artwork/elements/dieline geometry (free sha + id string match); M2 public ctor bypasses PASS/CONFIRMED/panel gates, record lacks gate facts, integrity-only (forgery reproduced); M3 cap-height only, placeholder 1.2 = EU x-height value; M4 PLANAR_DISC/PRISM/origin mishandled in panel_from_label_dieline.
LOW: OverflowError/duplicate keys in loader; projected-mm unlabelled; orientation implicit; no text-text overlap; test gaps.
Honesty flags PASS. Core-only scope acceptable after fixes; owner rule confirmation and print evidence remain external.
PL-0519 remains [ ].

## Fix verification (V01-R1) — head f849f53e (fixes 7ed77aba) — PASS
Reviewer-run: pytest print_fit+label suites 164 passed 2 skipped; ruff clean; mypy 354 files clean.
V01 survivors now killed: M3 (>= vs >) 3 failed, M6 (wrap angle) 1 failed, M12 (wrapped edge QZ) 1 failed.
New mutations 12: 10 killed (ctor CONFIRMED/PASS gates, verify compare, zero-limit skip, overlap, origin, disc/prism refusal, dup-key hook); N4/N5 (record panel/elements hash constant) survive, binding still held by report_sha256.
Binding probes: verify refused (mismatch) element cap/id/x-dim/height/added, artwork other SVG, dieline height/origin/cylinder radius, rules version/confirmed_by; from_dict 12/12 single-field edits refused; reordered JSON reload OK.
M1-M4, L1-L5 resolved. Residual LOW: R1 report hash depends on element order (fail-safe refusal); R2 no direct panel/elements hash assertion; R3 elements caller-declared, artwork not linked to dieline zone (disclose).
Core-only acceptable; limits: placeholder rules until owner confirms, print_fit_verified/regulatory_approval False, no physical print evidence, front-view projection is a conservative supplement.
