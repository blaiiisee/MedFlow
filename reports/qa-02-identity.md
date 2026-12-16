# QA-02 · Candidate identity

16 December 2026 · Backend baseline `81d645ed1ed904f4332dd8cf27112d533cc07d59`

MedFlow now identifies **Mara Villanueva** from the original résumé. Her advertised role remains Healthcare Recruitment Associate at Harbor Vale Clinician Placement. The first review timed out. A separate live check with the same extracted documents succeeded in 10.192 seconds. Both WPF screens displayed the corrected identity.

## Results

| Cohort | Correct before | Correct after | Accuracy after | One-sided 95% lower bound |
| --- | ---: | ---: | ---: | ---: |
| Synthetic stress cases with known names | 3,079/4,750 | 4,750/4,750 | 100% | 99.94% |
| Additional holdout with distinct names and 12 layouts | 500/1,200 | 1,200/1,200 | 100% | 99.75% |
| Live PDF pipeline, excluding one timeout | 300/499 | 499/499 | 100% | 99.40% |
| Repository fixtures with known names | 55/59 | 59/59 | 100% | 95.05% |

The two acceptance cohorts, holdout and live PDF, cleared the 98% threshold under the exact binomial model. The 59 named repository fixtures alone are too few to demonstrate that threshold. Reused templates, synthetic names and a limited range of scans can make errors correlated. These results describe the tested distributions. Production accuracy remains unmeasured.

The scorer compares full names after NFC normalization, case folding and whitespace normalization. Missing names on known cases and non-timeout errors count as incorrect. Unknown identities are separate. Each PDF has one scored attempt. No pooled or repeated observations increase the sample size.

| Stress category | Correct before | Correct after |
| --- | ---: | ---: |
| Standard headings | 500 | 500 |
| Professional subtitles | 79 | 750 |
| Locations and contacts | 500 | 500 |
| Credentials and suffixes | 413 | 500 |
| International and compound names | 750 | 750 |
| OCR variations | 153 | 750 |
| Distractors | 375 | 500 |
| Unconventional layouts | 309 | 500 |
| Missing or conflicting names, scored separately | 156 | 250 |

The 13 unnamed repository fixtures also remained unavailable. The four corrected fixture identities were Mara Villanueva, Celina Ong, Maya Patel and Adriana Mercer. The last required recovering an omitted first-page OCR header corroborated by a matching email. Missing header evidence or conflicting names can still leave a name unavailable.

## Pipeline and regression checks

- Exercised both FastAPI routes in process with the configured OCR and Hermes services. All 500 packets passed OCR. Eligible results comprised 249 text PDFs and 250 raster PDFs across five layouts. The previous extractor was replayed against the identical OCR inputs. The final extractor matched all eligible API identities. No generated PDF began at a résumé section that would trigger the later header recovery change. That path was verified separately on the scanned repository fixture.
- No previously correct names regressed. The job title and facility were correct in all 499 eligible PDF responses and unchanged across the fixture comparisons. A WPF harness deserialized those responses, displayed each through the installed Release assembly and checked visible name and role text on the workspace and summary. The original sample was also checked separately.
- All 400 backend tests passed. No desktop binary, API schema, model request or production timeout was changed. The production fix adds no dependencies.

## QA-06 · Backend processing timeouts — open

| Case | Stage | Deadline | Elapsed | Result |
| --- | --- | ---: | ---: | --- |
| pdf000, text PDF, professional subtitle with city | Preparedness, Hermes | 24 s | 24.029 s | Coverage fallback returned after a timeout |
| Original sample packet, separate diagnostic | Preparedness, Hermes | 24 s | 24.046 s | HTTP 504 |

The generated PDF cohort had one timeout in 500 attempts (0.20%). The original sample had one timeout on its initial attempt and was outside this cohort. Both incidents remain recorded despite the successful fallback or subsequent diagnostic. No OCR timeout was observed. The cause of the delays remains unconfirmed.

## Reproduction

Run from the project root in the project Python environment. Use the same benchmark scripts against the baseline and updated backend. Save the baseline JSON first, then use `--baseline` for the corresponding run. Add `--holdout` to both commands for the reserved cases.

```powershell
python scripts/benchmark_identity.py before.json
python scripts/benchmark_identity.py after.json --baseline before.json
python scripts/benchmark_identity.py before-holdout.json --holdout
python scripts/benchmark_identity.py after-holdout.json --holdout --baseline before-holdout.json
```

For the live benchmark, use a fresh results directory with the configured services available. PDF generation used Pillow 13.0.0, ReportLab 5.1.3 and Windows Arial. Existing per-stage results are reused when resuming. The score command compares the saved endpoint responses with the extractor in the current environment. Use the baseline environment for the before replay.

```powershell
python scripts/identity_pdf_benchmark.py results extract
python scripts/identity_pdf_benchmark.py results evaluate
python scripts/identity_pdf_benchmark.py results score
python -m pytest
```

[Machine-readable results](qa-02-identity.json) include cohort hashes, category scores, fixture changes, timeout details and replay comparisons.
