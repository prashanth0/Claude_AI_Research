# V7 prospective-comparison + duplicate-rule audit patch

Same-version V7 maintenance patch. This does not create V8 and does not edit the frozen V3.5 rule.

## Included
- Existing prospective-baseline comparison fast path.
- New read-only endpoint: `GET /api/ai/baselines/duplicate-audit`.
- The endpoint inventories V3.5 and all loaded parallel baselines, canonicalizes rule-spec key order and conjunctive-condition order, and groups exact normalized rule-spec duplicates.
- It returns the canonical ID (prefers V3.5, otherwise stable baseline ID order), duplicate IDs, each rule specification, and limitations.
- It does not delete, rename, rewrite, merge, or change any baseline or evaluation output.

## Why this does not silently delete duplicates
The package supplied for this patch contains backend source and tests, but not the actual JSON files from the Windows `parallel_baselines` registry. Therefore the exact 18 candidate definitions cannot be inspected in this environment. Automatically deleting or merging files without reading their current definitions would risk removing a genuinely distinct hypothesis or changing research history. This endpoint lets the installed backend inspect the live registry in place without changing it.

## Validation
- Python syntax compilation passed.
- Canonical-signature smoke test passed for equivalent rule specs with reordered keys/conditions.
- The regression test in this package uses mocked fixture data; it is not evidence of trading performance.
- Duplicate groups must be reviewed against actual JSON files before any registry cleanup is approved.

## Install
Extract into a separate staging folder first and compare with your existing V7. Do not overwrite the live folder until you have a backup. The included backend/app/main.py is a replacement for the same path in the V7 package. No data, registry, frozen baseline, or research outputs are included in this patch.
