import pytest
from pydantic import ValidationError
from app.offline_research import ResearchRequest

def request(objective):
    return ResearchRequest(instrument='RELIANCE-EQ', research_objective=objective, requested_domains=['fundamental_analysis'])

@pytest.mark.parametrize('objective',['    a','  ab  ','  abc  ','  abcd  '])
def test_short_trimmed_objective(objective):
    with pytest.raises(ValidationError):
        request(objective)

def test_valid_trimmed_objective():
    assert request('  abcde  ').research_objective == 'abcde'
