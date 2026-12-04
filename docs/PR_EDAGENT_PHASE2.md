# Pull request text: EDAgent Phase 2

The pull request was not opened automatically (no authenticated GitHub tool was available). To open it:

- Branch: https://github.com/darshantalati23/CrashCross/tree/feature/edagent-production-hardening
- Compare: https://github.com/darshantalati23/CrashCross/compare/main...feature/edagent-production-hardening
- Title: `EDAgent Phase 2: accuracy, generalisation and production readiness`

Delete this file after the pull request is merged if it is no longer wanted.

---

## EDAgent Phase 2: accuracy, generalisation and production readiness

Changes only EDAgent (`api/`, `web/src/edagent/`, their tests and docs). Research pages, data, notebooks and reports are untouched. Not deployed.

**Read this first:** the accuracy targets were **not met**. Independent, sealed question sets scored far below the development sets, and wrong answers that do not say so were observed in every configuration.

### Measured accuracy (supported turns correct · silent wrong answers)

| Sealed set, configuration | Phase 1 (`main`) | Phase 2 |
| --- | --- | --- |
| Set 1, no AI (219 turns) | 34/193 (17.6%) · 8 | candidate `a7f8d19`: 59/193 (30.6%) · 16 |
| Set 1, Groq, random 58 turns | not run | `a7f8d19`: 20/50 (40.0%) · 9 |
| Set 1, interpretation subset (52 turns) | not run | `a7f8d19`: 33/52 (63.5%) · 7 |
| Set 2, no AI (130 turns) | 3/110 (2.7%) · 1 | final: 3/110 (2.7%) · 1 |
| Set 2, Groq, random 65 turns | not run | final: 16/55 (29.1%) · 4 |

- Groq is `openai/gpt-oss-120b`. All 4 silent wrong answers in the final Groq run came from AI-written plans that passed the plan check.
- Model comparison on 11 development questions: gpt-oss-120b 9, gpt-oss-20b 8 (1 provider error), qwen3.8-27b 8; no wrong answers. Groq stays the default; nothing falls back to another provider.
- Set 1 was run against a frozen commit. The wrong answers found were then fixed with general rules, so set 1 results for the final code are not independent and are not claimed.
- Development sets (all previously read; regression only): benchmark 124/124, holdout 75/75, holdout2 62/64, devset 119/120 with no silent wrong answer.
- Targets: ≥95% spelling/context follow-ups, ≥90% complex intentions and zero silent wrong answers were all missed.
- Interpretations: all 117 numbers in 15 shown interpretations traced to computed results; one made a false non-numeric statement (the prompt has since been tightened, not re-measured).

### What changed

- **No partial answers:** conditions (negation, bounds, periods, thresholds, and/or) are read in one place; AI plans must pass a check against the question and the data; pointing words and dropped qualifiers are refused or stated.
- **Provider:** the chosen AI provider is never replaced by another.
- **Conversation:** clarification replies and follow-ups tightened; after an unanswered message, "them/his/that" are not read as older context.
- **Statistics and reports:** Benjamini-Hochberg across all tests, confidence intervals, clearer report wording; 699 values recomputed with SciPy/pandas with no mismatches.
- **AI interpretation:** numbers must belong to the group, column and statistic named; rankings and comparisons are checked.
- **Privacy and security:** more private text masked; upload denial-of-service cases, error logging of values, body and rate limits fixed.
- **Correctness bug present in Phase 1:** a CSV whose data rows end in a delimiter was read with every value shifted one column.
- **Free tier:** one maths thread (idle committed memory 497 → 125 MB on a 12-core Windows machine), workbook limit, memory freed before parsing, clear out-of-memory errors.
- **Maintainability:** planner split into smaller modules, behaviour verified identical. Overall backend code still grew (6,106 → 7,859 lines) because of the new checks.
- **Usability:** keyboard tabs, chat keeps focus, better starter questions and default histograms.

### Behaviour changes to know before merging

- Excel workbooks expanding past **50 MB** are refused (was 150 MB).
- Delimited rows with more values than the header names are refused, naming the row.
- The page waits up to 6 minutes for an upload.
- More questions are declined (or sent to AI planning) instead of being half-answered. A few are now over-cautious: on the development comparison, two AI plans that Phase 1 ran are rejected by the stricter check.

### Checks

- API tests 582 passed; frontend tests 10/10; production build succeeds.
- `scripts/verify_site_data.py`: 749 passed, 1 known failure (notebook CRLF, pre-existing).

### Not verified

- Nothing has run on Render, Vercel or Linux; memory and CPU figures are a Windows job-object simulation (512 MB, 0.1 CPU). At 0.1 CPU the largest accepted workbook took about 5 minutes to upload.
- No screen reader, real mobile device, Safari or Firefox testing.
- The full Groq configuration was not completed on either sealed set.
- A name that is not in the uploaded file, and other free text typed into a question, is still sent to the AI provider as written when AI planning is on.

### Deploy and rollback

Follow "After merging EDAgent Phase 2" in `docs/DEPLOYMENT.md` (smoke checklist and rollback). No new dependencies or required settings. Details: `docs/VALIDATION.md`.
