const allowedFeatures = new Set([
  'rvol_20',
  'vwap_distance',
  'vwap_slope',
  'momentum_5m',
  'momentum_15m',
  'volatility_20',
  'return_1m',
]);
const allowedOperators = new Set(['>=', '>', '<=', '<', '==']);

function isObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function isFiniteNumeric(value) {
  if (typeof value === 'number') return Number.isFinite(value);
  return typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value));
}

function isCandidateRuleSpec(ruleSpec) {
  return isObject(ruleSpec)
    && ruleSpec.base_v35 === true
    && Array.isArray(ruleSpec.additional)
    && ruleSpec.additional.every((condition) => (
      isObject(condition)
      && Object.hasOwn(condition, 'feature')
      && typeof condition.feature === 'string'
      && allowedFeatures.has(condition.feature.trim())
      && Object.hasOwn(condition, 'op')
      && typeof condition.op === 'string'
      && allowedOperators.has(condition.op.trim())
      && Object.hasOwn(condition, 'value')
      && isFiniteNumeric(condition.value)
    ));
}

export function hasRenderableStoredRule(baseline) {
  if (!isObject(baseline) || !isObject(baseline.rule_spec)) return false;

  const status = baseline.rule_spec_status;
  const isOfficialV35 = baseline.official_baseline === true
    || baseline.baseline_id === 'V3.5'
    || baseline.experiment_id === 'V3.5';

  if (status === 'MISSING' || status === 'INVALID') return false;
  if (status !== undefined && status !== null && status !== 'VALID') return false;
  if (isOfficialV35) return Object.keys(baseline.rule_spec).length > 0;

  return isCandidateRuleSpec(baseline.rule_spec);
}
