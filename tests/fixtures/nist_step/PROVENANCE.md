# NIST FTC-11 STEP fixture (PUBLIC_REAL, external CAD)

- File: `nist_ftc_11_asme1_rb.stp` (7,634 bytes), SHA-256 `a5abfea460499dc31bc812aca68917948a117565fea4f5a080e36eb32f39650d`
- From: `NIST-PMI-STEP-Files/AP203 geometry only/` in NIST-PMI-STEP-Files.zip
  (https://www.nist.gov/system/files/documents/noindex/2024/06/19/NIST-PMI-STEP-Files.zip,
  13,976,599 bytes, SHA-256 `8fa78429e6d8d9b0d7681d223b6aa9ec98c3772185c55b1a0e3679b21c181911`),
  linked from https://www.nist.gov/ctl/smart-connected-systems-division/smart-connected-manufacturing-systems-group/mbe-pmi-0
- Downloaded 2026-12-03 with the owner's approval (PL-0498).
- Terms (NIST page, "Disclaimers"): "The test cases, CAD models, and STEP files can be used without
  any restrictions." NIST asks for acknowledgement and does not allow its logo in promotion. This
  file comes from the NIST MBE PMI Validation and Conformance Testing Project.
- Written by a commercial CAD system; NIST removed which one (zip README). AP203
  (CONFIG_CONTROL_DESIGN), geometry only, millimetres. Stored byte-exact (`-text`).
- Use: regression test that PackLab's STEP reader imports a file written by another CAD system.
  It is an EXTERNAL_CAD_REFERENCE; it is not a PackLab measurement or ground truth of any object.
