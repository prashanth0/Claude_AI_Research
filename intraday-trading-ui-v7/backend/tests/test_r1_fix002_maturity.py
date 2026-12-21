from datetime import datetime, timedelta
import pytest
from app.validation_contract import eligible_at_prefix, eligible_outcomes_at_prefix
from app.empirical_validation import evaluate_synthetic, fixture_fingerprint
from app.validation_lab import rows, contract


def evaluate(data, cutoff='2030-01-01'):
    return evaluate_synthetic(contract(), data, cutoff=cutoff, evidence_fingerprint=fixture_fingerprint(data))


def test_predictor_only_and_delayed_outcome():
    r = rows(n=1)[0]
    r['outcome_available_at'] = '2020-01-04'
    assert eligible_at_prefix([r], '2020-01-02') == [r]
    assert eligible_outcomes_at_prefix([r], '2020-01-02') == []
    assert eligible_outcomes_at_prefix([r], '2020-01-04') == [r]

@pytest.mark.parametrize('field', ['outcome_end', 'outcome_available_at'])
def test_missing_metadata(field):
    r = rows(n=1)[0]; del r[field]
    with pytest.raises(ValueError, match='metadata'):
        evaluate([r])

@pytest.mark.parametrize('field,value', [('outcome_end','2019-12-31'), ('outcome_available_at','2020-01-01'), ('available_at','2020-01-03')])
def test_invalid_chronology(field,value):
    r = rows(n=1)[0]; r[field] = value
    with pytest.raises(ValueError):
        evaluate([r])


def test_future_outcome_rejected_before_small_sample_return():
    with pytest.raises(ValueError, match='cutoff'):
        evaluate(rows(n=1), '2020-01-01T12:00:00Z')


def test_future_mutation_prefix_invariant():
    data = rows(n=20)
    cutoff = '2020-01-10'
    before = eligible_outcomes_at_prefix(data, cutoff)
    data[-1]['outcome'] = 99999
    assert eligible_outcomes_at_prefix(data, cutoff) == before


def test_timezone_equivalence():
    r = rows(n=1)[0]
    assert eligible_outcomes_at_prefix([r], '2020-01-01T19:00:00-05:00') == [r]

@pytest.mark.parametrize('index,partition', [(10,'training'), (230,'validation')])
def test_partition_delayed_outcome_excluded(index,partition):
    data = rows(); baseline = evaluate(data)
    data[index]['outcome_available_at'] = '2022-01-01'
    result = evaluate(data)
    assert result[partition]['sample_count'] == baseline[partition]['sample_count'] - 1
    if partition == 'validation':
        assert all(index not in w['source_indices'] for w in result['walk_forward'])


def test_duplicate_rejected():
    data = rows(n=20); data.append(dict(data[0]))
    with pytest.raises(ValueError, match='Duplicate'):
        evaluate(data)


def test_predictor_available_inside_outcome_window_rejected():
    r = rows(n=1)[0]
    r['available_at'] = '2020-01-01T01:00:00Z'
    with pytest.raises(ValueError, match='outcome start'):
        evaluate([r])
