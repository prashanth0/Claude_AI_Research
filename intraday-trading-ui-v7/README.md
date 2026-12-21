# Intraday Trading Lab UI V7 — Frozen-Baseline-Aware AI Research

This is a V7 update; it does not create a V8.

## AI Research behavior
- V3.5 remains immutable.
- All frozen candidate baselines are loaded before candidate generation.
- The research engine reads each frozen baseline's exact factor/rule construction.
- Frozen combinations are excluded from new research suggestions.
- Previously proposed candidate combinations are also excluded so repeated research runs do not recycle the same ideas.
- Candidate identity is based on a canonical executable `rule_spec`, not the candidate title alone.
- Reordering factors does not create a false duplicate.
- Newly generated candidates include `factors` and `canonical_signature` for lineage/auditability.
- Freezing a candidate stores its parent baseline, factors, executable rule and canonical signature.
- The final backend filter is applied after both AI generation and deterministic fallback, so the exclusion rule cannot be bypassed by provider fallback.
- The AI Research UI only displays candidates returned by that new-combination filter.
- Baseline registration repeats rule-identity validation at the JSON persistence boundary. A filesystem lock serializes threads/processes, and a same-directory atomic write prevents partial baseline files.
- Duplicate identity ignores object-key order, finite numeric threshold formatting, and ordering of validated conjunctive conditions; explicit conditions are preserved, and thresholds, operators, features, windows, universes, filters, and evaluation settings remain significant.
- Candidate rules reject `!=` because the evaluator does not implement that operator; non-finite or overflowing thresholds are rejected during validation.
- An equivalent registered rule returns HTTP 409 with the existing baseline ID, path, and normalized identity. Matching names or hypotheses alone do not block registration.
- The `POST /api/parallel/freeze/preview` endpoint reports the candidate's canonical rule, human-readable components, matching baseline IDs, uncomparable registry records, and a `DUPLICATE_REJECTED`, `UNIQUE_RULE_ELIGIBLE`, or `COMPARISON_INCOMPLETE` decision before registration. The freeze path repeats the same comparison under the persistence lock; uncomparable historical records prevent a uniqueness claim.
- `GET /api/ai/baselines/duplicate-audit` is read-only. It reports deterministic canonical references, normalized duplicates, uncertain V3.5 relationships, and records that lack comparable rule specifications; it does not clean up existing records.

## Validation
- Backend duplicate prevention and related API tests pass in isolated temporary registries.
- The canonical exclusion logic was smoke-tested with V3.5 plus a frozen RVOL candidate; the RVOL combination was excluded and other new combinations remained.
- Angular production build was not run because `frontend/node_modules` is not present in this build environment. Use the existing V7 `scripts\\start_ui.bat` workflow on the Windows machine.


## V7 Unified Intraday + Delivery/Swing

Delivery/Swing uses the real recovery lab at `C:\Users\HP USER\Desktop\ai-investment-lab-recovery` and the Python environment `C:\Users\HP USER\ai-investment-lab\.venv\Scripts\python.exe`.

Daily Delivery/Swing button runs, in order:
1. `v136_market_data_incremental\run_v136.py`
2. `v136_market_data_incremental\validate_v136.py`
3. `v135_prospective_tracker\run_v135.py`
4. `v135_prospective_tracker\validate_v135.py`

The UI reads V1.35/V1.36 output files directly. Validation failure triggers up to three conservative retry/repair attempts. Research rules and validation criteria are never changed automatically.

API diagnostics: `GET /api/system/diagnostics` and `GET /api/delivery/health`.
