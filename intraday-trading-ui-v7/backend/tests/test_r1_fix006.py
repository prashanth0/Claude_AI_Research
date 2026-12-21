from datetime import timedelta
from app import evidence_admission as a
from test_evidence_admission import factory


def test_duplicate_never_opens(factory, monkeypatch):
    make, engine = factory
    pair = make()
    calls = []
    original = a.local_bytes
    def read(*args):
        calls.append(args)
        return original(*args)
    monkeypatch.setattr(a, 'local_bytes', read)
    outcomes = engine(pair, pair).evaluate()
    assert not calls
    assert all(x.decision.quality == 'DUPLICATE' and not x.values for x in outcomes)


def test_acquisition_before_availability(factory):
    make, engine = factory
    e, r = make()
    pair = make(changes={'acquired': e.published})
    result = engine(pair).evaluate()[0]
    assert result.decision.status == 'QUARANTINED' and not result.values


def test_review_before_acquisition(factory):
    make, engine = factory
    e, r = make()
    result = engine((e, r.model_copy(update={'reviewed_on': e.acquired.date()-timedelta(days=1)}))).evaluate()[0]
    assert result.decision.status == 'PROVENANCE_UNVERIFIED' and not result.values
