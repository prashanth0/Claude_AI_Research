import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { BaselineDetailBinding } from '../src/app/baseline-detail-binding.mjs';
import { hasRenderableStoredRule } from '../src/app/baseline-rule-display.mjs';
import { FreezePreviewBinding } from '../src/app/freeze-preview-binding.mjs';

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

function preview(binding, candidate, deferredResponse) {
  const token = binding.begin(candidate);
  return deferredResponse.promise.then((report) => binding.accept(token, candidate, report));
}

const eligible = { decision: 'UNIQUE_RULE_ELIGIBLE' };
const duplicate = { decision: 'DUPLICATE_REJECTED' };
const incomplete = { decision: 'COMPARISON_INCOMPLETE' };

test('baseline details show an unavailable-rule message unless the stored rule is valid', () => {
  const template = readFileSync(new URL('../src/app/app.component.html', import.meta.url), 'utf8');
  assert.equal(
    (template.match(/hasRenderableStoredRule\(selectedBaseline\.baseline\);else unavailable(?:Modal)?ExactRule/g) || []).length,
    2
  );
  assert.equal(
    (template.match(/Exact rule unavailable: stored rule specification is missing or invalid/g) || []).length,
    2
  );
});

test('actual missing-rule response renders unavailable while valid explicit rules remain renderable', () => {
  const missingRuleResponse = {
    baseline: {
      baseline_id: 'CB-20261008_102738-FDCA1',
      name: 'V3.5 + Volatility Regime',
    },
  };
  const boundedVwapResponse = {
    baseline: {
      baseline_id: 'CB-20261008_125833-C4DA0',
      name: 'V3.5 + bounded VWAP distance',
      rule_spec: {
        base_v35: true,
        additional: [{ feature: 'vwap_distance', op: '>=', value: 0 }],
      },
    },
  };

  assert.equal(hasRenderableStoredRule(missingRuleResponse.baseline), false);
  assert.equal(hasRenderableStoredRule(boundedVwapResponse.baseline), true);
  assert.equal(hasRenderableStoredRule({
    baseline_id: 'CB-INVALID',
    rule_spec: {
      base_v35: true,
      additional: [{ feature: 'volatility_20', op: '>=', value: 'unknown' }],
    },
  }), false);
  assert.equal(hasRenderableStoredRule({
    baseline_id: 'CB-EMPTY',
    rule_spec: {},
  }), false);
  for (const invalidValue of [null, true, [], ['0'], {}]) {
    assert.equal(hasRenderableStoredRule({
      baseline_id: 'CB-INVALID-VALUE',
      rule_spec: {
        base_v35: true,
        additional: [{ feature: 'volatility_20', op: '>=', value: invalidValue }],
      },
    }), false);
  }
  assert.equal(hasRenderableStoredRule({
    ...boundedVwapResponse.baseline,
    rule_spec_status: 'INVALID',
  }), false);
  assert.equal(hasRenderableStoredRule({
    baseline_id: 'V3.5',
    rule_spec: {
      time_window: { start: '12:00', end: '15:00' },
      stock_return_1m: { min: 0.0 },
      market_strong: { method: 'universe_mean_1m_return', min: 0.0 },
      breadth_positive: { method: 'universe_positive_fraction', min: 0.5 },
    },
  }), true);
});

test('switching baseline details ignores earlier responses and closing invalidates pending detail', async () => {
  const component = readFileSync(new URL('../src/app/app.component.ts', import.meta.url), 'utf8');
  assert.match(component, /const request=this\.baselineDetailBinding\.begin\(\)/);
  assert.match(component, /if\(!this\.baselineDetailBinding\.isCurrent\(request\)\)return;this\.selectedBaseline=x/);
  assert.match(component, /closeBaselineModal\(\)\{this\.baselineDetailBinding\.invalidate\(\)/);

  const binding = new BaselineDetailBinding();
  const volatilityResponse = deferred();
  const vwapResponse = deferred();
  let selectedBaseline = null;
  const loadDetail = (baselineId, response) => {
    const request = binding.begin();
    return response.promise.then((detail) => {
      if (binding.isCurrent(request)) selectedBaseline = detail;
    });
  };
  const volatilityRequest = loadDetail('CB-VOLATILITY', volatilityResponse);
  const vwapRequest = loadDetail('CB-VWAP', vwapResponse);

  vwapResponse.resolve({ baseline: { baseline_id: 'CB-VWAP' } });
  await vwapRequest;
  volatilityResponse.resolve({ baseline: { baseline_id: 'CB-VOLATILITY' } });
  await volatilityRequest;

  assert.equal(selectedBaseline.baseline.baseline_id, 'CB-VWAP');
  binding.invalidate();
  const pendingResponse = deferred();
  const pendingRequest = loadDetail('CB-PENDING', pendingResponse);
  binding.invalidate();
  pendingResponse.resolve({ baseline: { baseline_id: 'CB-PENDING' } });
  await pendingRequest;
  assert.equal(selectedBaseline.baseline.baseline_id, 'CB-VWAP');
});

test('latest preview wins when two requests resolve in reverse order', async () => {
  const binding = new FreezePreviewBinding();
  const firstCandidate = { candidate_id: 'A', rule_spec: { x: 1 } };
  const secondCandidate = { candidate_id: 'B', rule_spec: { x: 2 } };
  const first = deferred();
  const second = deferred();
  const firstResult = preview(binding, firstCandidate, first);
  const secondResult = preview(binding, secondCandidate, second);

  second.resolve(eligible);
  assert.equal(await secondResult, true);
  first.resolve(duplicate);
  assert.equal(await firstResult, false);
  assert.deepEqual(binding.reportFor(secondCandidate), eligible);
  assert.equal(binding.reportFor(firstCandidate), null);
  assert.equal(binding.canConfirm(secondCandidate, true, false), true);
});

test('switching candidates invalidates a pending preview', async () => {
  const binding = new FreezePreviewBinding();
  const firstCandidate = { candidate_id: 'A', rule_spec: { x: 1 } };
  const secondCandidate = { candidate_id: 'B', rule_spec: { x: 2 } };
  const pending = deferred();
  const firstResult = preview(binding, firstCandidate, pending);

  binding.invalidate();
  assert.equal(binding.pendingFor(secondCandidate), false);
  pending.resolve(eligible);
  assert.equal(await firstResult, false);
  assert.equal(binding.canConfirm(secondCandidate, true, false), false);
});

test('closing and reopening the same candidate rejects the earlier response', async () => {
  const binding = new FreezePreviewBinding();
  const candidate = { candidate_id: 'A', rule_spec: { x: 1 } };
  const oldResponse = deferred();
  const oldResult = preview(binding, candidate, oldResponse);

  binding.invalidate();
  const newResponse = deferred();
  const newResult = preview(binding, candidate, newResponse);
  oldResponse.resolve(duplicate);
  assert.equal(await oldResult, false);
  newResponse.resolve(eligible);
  assert.equal(await newResult, true);
  assert.deepEqual(binding.reportFor(candidate), eligible);
});

test('stale or mismatched preview evidence cannot authorize confirmation', () => {
  const binding = new FreezePreviewBinding();
  const candidate = { candidate_id: 'A', rule_spec: { x: 1 } };
  const token = binding.begin(candidate);
  assert.equal(binding.accept(token, candidate, eligible), true);
  assert.equal(binding.canConfirm(candidate, true, false), true);
  assert.equal(binding.canConfirm(candidate, false, false), false);
  assert.equal(binding.canConfirm(candidate, true, true), false);

  const changedCandidate = { candidate_id: 'A', rule_spec: { x: 2 } };
  assert.equal(binding.reportFor(changedCandidate), null);
  assert.equal(binding.canConfirm(changedCandidate, true, false), false);
  binding.invalidate();
  assert.equal(binding.canConfirm(candidate, true, false), false);
});

test('duplicate and incomplete reports remain visible but cannot confirm', () => {
  for (const report of [duplicate, incomplete]) {
    const binding = new FreezePreviewBinding();
    const candidate = { candidate_id: report.decision, rule_spec: { x: 1 } };
    const token = binding.begin(candidate);
    assert.equal(binding.accept(token, candidate, report), true);
    assert.deepEqual(binding.reportFor(candidate), report);
    assert.equal(binding.canConfirm(candidate, true, false), false);
  }
});
