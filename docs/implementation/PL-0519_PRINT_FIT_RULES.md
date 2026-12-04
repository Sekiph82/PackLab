# PL-0519 Print-Fit Rules — Standard Defaults and Owner Override

Code: `core/src/packlab_core/print_fit.py` (`DEFAULT_RULES_JSON`, `load_print_fit_rules`,
`load_effective_print_fit_rules`, `export_print_fit_rules`).

## Decision

The owner decided in chat on 2026-12-04 to use standard values that can be changed later. The
built-in rules therefore carry:

- `rules_version`: `standard-defaults-2026-12-04`
- `status`: `CONFIRMED_BY_LABEL_OWNER`
- `confirmed_by`: `OWNER (chat 2026-12-04: adopt standard defaults, editable later)`

The `PLACEHOLDER_LABEL_OWNER_TO_CONFIRM` status is still valid, so rules files and records made
before this change still load. Reports made with the new defaults show the version and status
above and do not contain the word "placeholder".

## Values and sources

| Field | Value | Source |
|---|---|---|
| `min_text_x_height_mm` | 1.2 | Regulation (EU) No 1169/2011, Art. 13(2) and Annex IV. Packs whose largest surface is under 80 cm² may use 0.9 mm. That exception is not applied automatically, because no PackLab input gives the largest pack surface. For such packs, lower the value in the override file. |
| `min_text_cap_height_mm` | 0 | Not required. The x-height governs, and a limit of 0 skips the check. |
| `min_barcode_x_dim_mm` | 0.264 | GS1 General Specifications, EAN-13/UPC-A for general retail POS, at 80 % magnification. At 100 % it is 0.330. |
| `barcode_quiet_zone_mm` | 3.63 | GS1 EAN-13 left quiet zone, 11X at 100 % magnification. The right quiet zone is 7X = 2.31 mm. The checker uses one value for all four sides, so it takes the larger one, which is the conservative choice. 11X scales with the X-dimension: at the 0.264 mm minimum it is 2.90 mm. |
| `safe_margin_mm` | 3.0 | Common printer practice, not a standard. |
| `min_panel_area_mm2` | 1500 | PackLab practice value, no standard; the owner may change it. |
| `max_barcode_wrap_angle_deg` | 30 | PackLab practice value, no standard; the owner may change it. |

The rules contract (`packlab.print-fit-rules.v1`) allows only the rule fields, so the sources are
kept in this document and in the module comment, not in the JSON.

## Changing the rules

1. Export the current effective rules:
   `python -m packlab_core.print_fit --export-rules print-fit-rules.json`
   The command refuses to overwrite an existing file. `--rules PATH` exports a given file
   instead of the owner-local one.
2. Edit the values. Also change `rules_version` (for example `owner-2027-01-15`). Keep
   `confirmed_by` filled in while `status` is `CONFIRMED_BY_LABEL_OWNER`.
3. Place the file at the owner-local override location: `print-fit-rules.json` in the same
   folder as the PackLab user config (`packlab_core.config.user_config_path()`). On Windows this
   is `%APPDATA%\PackLab\print-fit-rules.json`. A caller can also pass a path to
   `load_effective_print_fit_rules(path)`.

An override is validated like any rules file. Invalid values, unknown or missing fields,
duplicate keys and a confirmed status without `confirmed_by` are refused with the existing
`print_fit_rule*` error codes; a named override that cannot be read is refused
(`print_fit_rules_override_unreadable`), not replaced by the defaults. Every report records
`rules_version` and `rules_sha256`, so it shows which rules were used.

## Limits

- This is not legal advice. Kenyan labelling rules (for example KS EAS 38 for prepackaged food)
  have not been checked, and the EU values may not be the ones that apply.
- The printer's specification (margins, minimum line weight, barcode print gain) must still be
  confirmed with the printer.
- The checks are geometric only. `print_fit_verified` and `regulatory_approval` stay `false` in
  every report.
- No Studio UI uses the override yet.
