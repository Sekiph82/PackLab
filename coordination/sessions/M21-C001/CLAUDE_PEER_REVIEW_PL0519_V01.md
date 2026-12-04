CLAUDE_PEER_REVIEW PL-0519 V01 — PR #120 head 58f94360 base 906f261a — CHANGES_REQUIRED
Evidence (reviewer-run): pytest print_fit+label suites 116 passed; ruff clean; mypy 354 files clean.
Mutations 13: 10 killed; survived M3 (>= vs >), M6 (wrap angle <= vs <), M12 (unprojected wrapped panel-edge QZ).
Geometry: projection r(sin((w/2+g)/r)-sin(w/2r)) and cos(w/2r) X-dim independently derived CORRECT; front-view is a conservative supplement, not the GS1/ISO substrate (arc, X-multiple) metric.
MEDIUM: M1 record not bound to artwork/elements/dieline geometry (free sha + id string match); M2 public ctor bypasses PASS/CONFIRMED/panel gates, record lacks gate facts, integrity-only (forgery reproduced); M3 cap-height only, placeholder 1.2 = EU x-height value; M4 PLANAR_DISC/PRISM/origin mishandled in panel_from_label_dieline.
LOW: OverflowError/duplicate keys in loader; projected-mm unlabelled; orientation implicit; no text-text overlap; test gaps.
Honesty flags PASS. Core-only scope acceptable after fixes; owner rule confirmation and print evidence remain external.
PL-0519 remains [ ].
