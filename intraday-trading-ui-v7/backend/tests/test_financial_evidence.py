"""Independent offline reference checks against fixed, explicitly fictional inputs."""
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import json
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import evidence_admission as gate, financial_evidence as fin, offline_research as brief, main

URL = "/api/research-brief"
REQUEST = dict(instrument="RELIANCE-EQ", market="NSE", include_synthetic=True,
               research_objective="Compare three financial years of revenue, profitability, borrowings and cash flow",
               requested_domains=["fundamental_analysis"])


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(brief, "TASK_STORE_PATH", tmp_path / "tasks")
    return TestClient(main.app)


@pytest.fixture
def make(tmp_path):
    source = fin.financial_registry()
    def copy(year=2023, payload=None, entry=None, review=None, new_id=None):
        old = next(x for x in source.entries if x.end.year == year)
        data = json.loads((source.root / old.artifact).read_bytes())
        data["evidence_id"] = new_id or old.evidence_id
        if payload:
            payload(data)
        raw = json.dumps(data).encode()
        file = tmp_path / (data["evidence_id"] + ".json")
        file.write_bytes(raw)
        (tmp_path / old.document).write_bytes((source.root / old.document).read_bytes())
        e = old.model_copy(update={"artifact":file.name, "sha256":gate.digest(raw),
            "evidence_id":data["evidence_id"], **(entry or {})})
        r = source.reviews[old.evidence_id].model_copy(
            update={"registration_hash":gate.registration_hash(e), **(review or {})})
        return e, r
    def adapter(*pairs):
        return fin.FinancialAdmission(tmp_path, tuple(e for e,_ in pairs), {e.evidence_id:r for e,r in pairs})
    return copy, adapter


def change(target, **updates):
    def update(obj):
        next(row for row in obj["observations"] if row["metric"] == target).update(updates)
    return update


def test_manual_structured_import_and_scales(make):
    copy, adapter = make
    pair = copy(payload=change("revenue", reported="100000.00", unit="LAKH"))
    adm = adapter(pair)
    outcome, = fin.import_statements(adm.root, adm.entries, adm.reviews)
    assert outcome.decision.status == "SYNTHETIC_ONLY"
    x = outcome.values[0]
    assert x.reported == "100000.00" and x.value == Decimal(1000) and x.normalized_unit == "INR crore"
    for amount,unit,want in [("12345678","INR","1.2345678"),("3.50","CRORE","3.50"),("(90.20)","LAKH","-0.902")]:
        obs = adapter(copy(payload=change("pat", reported=amount, unit=unit))).evaluate()[0].values[2]
        assert obs.value == Decimal(want) and obs.reported == amount
    eps = outcome.values[-1]
    assert eps.value == Decimal("10") and eps.normalized_unit == "INR/share"


def test_all_calculations_against_hand_worked_answers():
    # Independent answers from signed, fictional statement totals, without using the formula table.
    expected = {
      "revenue_growth": [None,"20","25"], "pat_growth":[None,"50","-10"],
      "pat_margin":["10","12.5","9"], "operating_margin":["16","16.25","15"],
      "borrowings_change":[None,"-50","30"], "cfo_change":[None,"-20","90"],
      "cfi_change":[None,"-40","-100"], "cff_change":[None,"90","-15"],
      "debt_to_equity":["0.625","0.45","0.40"], "free_cash_flow":["80","30","60"]
    }
    years = ("FY 2022–23", "FY 2023–24", "FY 2024–25")
    evidence = fin.financial_registry().evaluate()
    model = fin.analyze(evidence, synthetic=True)
    assert model.periods == years and model.company == "Fictional Demo Group"
    assert len(model.observations) == 39 and len(model.calculations) == 24 and not model.missing
    actual = {(r.metric, r.period):Decimal(r.value) for r in model.calculations}
    assert actual == {(name,years[i]):Decimal(v) for name,values in expected.items()
                      for i,v in enumerate(values) if v is not None}
    assert fin.analyze(evidence, synthetic=False) is None


def test_independent_citation_chain_and_document_text():
    engine = fin.financial_registry()
    model = fin.analyze(engine.evaluate(), synthetic=True)
    refs = {o.citation:o for o in model.observations}
    assert len(refs)==39
    for item in refs.values():
        document = (engine.root/item.document).read_bytes()
        assert gate.digest(document) == item.document_sha256
        line = document.decode().splitlines()[item.page + 1]
        assert line.split(" | ") == ["Page "+str(item.page),item.section,item.label,
                                      item.reported,"INR",item.unit,item.definition]
        file, index = item.record.split("#$.observations[")
        data = json.loads((engine.root/file).read_bytes())
        assert data["observations"][int(index[:-1])]["metric"] == item.metric
    pairs = {"revenue_growth":("revenue","revenue"),"pat_growth":("pat","pat"),
        "pat_margin":("pat","revenue"),"operating_margin":("operating_profit","revenue"),
        "debt_to_equity":("borrowings","equity"),"free_cash_flow":("cfo","capex")}
    for calc in model.calculations:
        a,b = (refs[k] for k in calc.citations)
        key = calc.metric.removesuffix("_change")
        assert (a.metric,b.metric) == pairs.get(calc.metric,(key,key))
        assert calc.method and a.period == calc.period
        assert a.date.year-b.date.year == int(calc.metric.endswith(("_growth","_change")))


@pytest.mark.parametrize("field,value", [
    ("currency","USD"),("unit","INR_PER_SHARE"),("unit","MILLION"),("reported",None),
    ("reported","NaN"),("reported","1,00"),("reported",True),("reported",1.2),
    ("page",0),("section"," "),("definition","unreviewed"),("metric","earnings_guess")])
def test_invalid_amount_or_reference(make,field,value):
    copy, adapter = make
    result = adapter(copy(payload=change("revenue",**{field:value}))).evaluate()[0]
    assert result.decision.status == "QUARANTINED" and not result.values


@pytest.mark.parametrize("mutation", [
    {"company":"Wrong issuer"},{"issuer_id":"OTHER"},{"start":"2022-01-01"},{"end":"2023-03-30"},
    {"basis":"STANDALONE"},{"restatement":"RESTATED"},{"synthetic":False},
    {"published":"2023-07-01T10:00:00+05:30"},{"available":"2023-07-11T09:00:00"}])
def test_mismatched_statement_metadata(make,mutation):
    copy,adapter=make
    result=adapter(copy(payload=lambda d:d.update(mutation))).evaluate()[0]
    assert not result.values and result.decision.status=="QUARANTINED"


@pytest.mark.parametrize("mutation", [
    {"verification":"PENDING"},{"company":"Reliance Industries Limited"},{"instrument":"TCS-EQ"},
    {"basis":"STANDALONE"},{"restatement":"RESTATED"},{"restatement":"UNKNOWN"},
    {"start":date(2021,4,1)},{"published":None},{"available":None},
    {"available":datetime.fromisoformat("2023-07-09T09:00:00+05:30")}])
def test_review_cannot_authorize_out_of_scope_series(make,mutation):
    copy,adapter=make
    result=adapter(copy(entry=mutation)).evaluate()[0]
    assert result.decision.status=="QUARANTINED" and not result.values


def test_permission_and_provenance_are_required_before_file_access(make,monkeypatch):
    copy,adapter=make
    e,r=copy()
    monkeypatch.setattr(gate,"local_bytes",lambda *_:pytest.fail("Opened sidecar"))
    monkeypatch.setattr(gate,"document_bytes",lambda *_:pytest.fail("Opened document"))
    for change_set,status in [({"permission":None},"PERMISSION_UNVERIFIED"),
        ({"permission":r.permission.model_copy(update={"decision":"DENIED"})},"PERMISSION_DENIED"),
        ({"permission":r.permission.model_copy(update={"kind":"LICENSED"})},"PERMISSION_DENIED"),
        ({"registration_hash":"0"*64},"PROVENANCE_UNVERIFIED")]:
        item=adapter((e,r.model_copy(update=change_set))).evaluate()[0]
        assert item.decision.status==status and not item.values


def test_time_cutoffs_exclude_publication_availability_and_receipt(make):
    copy,adapter=make
    engine=adapter(copy())
    for t,allowed in [("2023-07-09T12:00:00Z",False),("2023-07-10T18:00:00Z",False),
                      ("2023-07-11T04:29:59Z",False),("2023-07-11T04:30:00Z",True)]:
        item=engine.evaluate(datetime.fromisoformat(t))[0]
        assert bool(item.values)==allowed
    with pytest.raises(ValueError):
        engine.evaluate(datetime(2025,1,1))


def test_missing_period_no_bridging_and_partial_disclosure(make):
    copy,adapter=make
    def remove(obj):
        obj["observations"]=[r for r in obj["observations"] if r["metric"] not in {"equity","capex","pat"}]
    items=adapter(copy(payload=remove),copy(2025)).evaluate()
    result=fin.analyze(items,synthetic=True)
    assert all(not r.metric.endswith(("_growth","_change")) for r in result.calculations)
    assert {r.metric for r in result.calculations if r.period=="FY 2022–23"}=={"operating_margin"}
    assert any("2023–24" in s and "all observations" in s for s in result.missing)


def test_zero_and_negative_bases_and_losses(make):
    copy,adapter=make
    def mutate(data):
        for field,v in [("equity","0"),("pat","-10"),("revenue","0"),("cfo","-70")]:
            change(field,reported=v)(data)
    rows=adapter(copy(payload=mutate),copy(2024)).evaluate()
    report=fin.analyze(rows,synthetic=True)
    assert not any(c.metric.endswith("_growth") for c in report.calculations)
    assert [(c.metric,c.value) for c in report.calculations if c.period=="FY 2022–23"]==[("free_cash_flow","-190.0000")]
    assert sum("denominator" in m for m in report.missing)==5
    loss=adapter(copy(),copy(2024,payload=change("pat",reported="-20"))).evaluate()
    results=fin.analyze(loss,synthetic=True).calculations
    assert next(c for c in results if c.metric=="pat_growth").value=="-120.0000"
    assert next(c for c in results if c.metric=="pat_margin" and c.period=="FY 2023–24").value=="-1.6667"


def test_conflicts_and_repeated_metrics_block_whole_documents(make):
    copy,adapter=make
    a=copy()
    b=copy(new_id="DUP",payload=change("pat",reported="104"))
    outcomes=adapter(a,b).evaluate()
    assert all(r.decision.status=="CONFLICTING" and not r.values for r in outcomes)
    assert fin.analyze(outcomes,synthetic=True) is None
    duplicate=copy(payload=lambda d:d["observations"].append(d["observations"][0]))
    assert adapter(duplicate).evaluate()[0].decision.quality=="DUPLICATE"


@pytest.mark.parametrize("side",["artifact","document"])
def test_replacement_invalidates_task(client,make,monkeypatch,side):
    copy,adapter=make
    pair=copy()
    reg=adapter(pair)
    monkeypatch.setattr(fin,"financial_registry",lambda:reg)
    initial=client.post(URL,json=REQUEST).json()
    assert len(initial["brief"]["synthetic_financials"]["observations"])==13
    path=reg.root/getattr(pair[0],side)
    replacement=path.with_suffix(".changed")
    replacement.write_text("replacement",encoding="utf8")
    replacement.replace(path)
    assert client.get(URL+"/tasks/"+initial["task_id"]).status_code==409
    changed=client.post(URL,json=REQUEST).json()
    assert changed["brief"]["synthetic_financials"] is None
    assert changed["brief"]["admission_decisions"][0]["status"]=="INTEGRITY_FAILED"


def test_api_isolation_and_synthetic_citations(client):
    for patch in [{"include_synthetic":False},{"instrument":"ITC-EQ"},
                  {"requested_domains":["technical_analysis"]},{"as_of":"2023-06-01T00:00:00Z"}]:
        task=client.post(URL,json=REQUEST|patch).json()
        assert not task["research_findings"] and not task["brief"]["synthetic_financials"]
    r=client.post(URL,json=REQUEST)
    assert r.status_code==200
    task=r.json()
    report=task["brief"]["synthetic_financials"]
    assert not task["brief"]["financials"] and not task["research_findings"]
    assert report["classification"]=="SYNTHETIC_ONLY" and len(report["observations"])==39
    assert report["company"]=="Fictional Demo Group" and not task["brief"]["observed_facts"]
    assert client.get(URL+"/tasks/"+task["task_id"]).json()==task
    assert client.post(URL,json=REQUEST|{"document":"other.pdf"}).status_code==422
    ready=client.get(URL+"/readiness?include_financial=true").json()
    assert not ready["domains"] and len(ready["sources"])==553
    assert all(r["status"]=="SYNTHETIC_ONLY" for r in ready["sources"][-3:])


def test_dated_brief_no_later_figures(client):
    task=client.post(URL,json=REQUEST|{"as_of":"2024-07-11T04:30:00Z"}).json()
    report=task["brief"]["synthetic_financials"]
    assert len(report["observations"])==26 and len(report["calculations"])==14
    assert all("2025" not in row["citation"] for row in report["observations"])
    assert any("2024–25" in gap for gap in report["missing"])



def test_known_revision_blocks_original_without_lookahead(make):
    copy,adapter=make
    original=copy()
    revision=copy(new_id="RESTATED",entry={"restatement":"RESTATED",
        "published":datetime.fromisoformat("2024-08-01T00:00:00Z"),
        "available":datetime.fromisoformat("2024-08-02T00:00:00Z"),
        "acquired":datetime.fromisoformat("2024-08-03T00:00:00Z")},
        payload=lambda obj:obj.update(restatement="RESTATED",published="2024-08-01T00:00:00Z",
                                     available="2024-08-02T00:00:00Z"))
    engine=adapter(original,revision)
    earlier=engine.evaluate(datetime.fromisoformat("2024-07-31T00:00:00Z"))
    assert len(earlier[0].values)==13 and not earlier[1].values
    later=engine.evaluate(datetime.fromisoformat("2024-08-04T00:00:00Z"))
    assert later[0].decision.quality=="REVISION_UNRESOLVED"
    assert all(not o.values for o in later)


def test_inconsistent_capex_and_eps_and_units(make):
    copy,adapter=make
    for mutate in (change("capex",reported="15"),change("basic_eps",unit="CRORE"),
                   change("operating_profit",definition="ebitda")):
        candidate=adapter(copy(payload=mutate)).evaluate()[0]
        assert candidate.decision.status=="QUARANTINED" and not candidate.values


def test_no_unreviewed_document_access(make,monkeypatch):
    copy,adapter=make
    pair=copy(entry={"document":"../escape.pdf"})
    assert adapter(pair).evaluate()[0].decision.status=="INTEGRITY_FAILED"
    e,r=copy()
    forged=e.model_copy(update={"document_sha256":"e"*64})
    monkeypatch.setattr(gate,"document_bytes",lambda *_:pytest.fail("Opened modified registration"))
    assert adapter((forged,r)).evaluate()[0].decision.status=="PROVENANCE_UNVERIFIED"


def test_earlier_brief_still_revalidates_without_new_fixture_content(client):
    payload=brief.ResearchRequest(**REQUEST)
    response=brief.create_research_task(payload)
    old=brief.build_research_brief(payload,legacy_v2=True)
    assert old.synthetic_financials is None and old.admission_version=="0.2"
    stored=response.model_dump(mode="json")
    stored.update(brief=old.model_dump(mode="json"),data_provenance=[r.model_dump(mode="json")
                  for r in old.evidence_inventory],research_findings=[])
    for key in ["financials","synthetic_financials"]:
        stored["brief"].pop(key)
    (brief.TASK_STORE_PATH/(response.task_id+".json")).write_text(json.dumps(stored),encoding="utf8")
    assert client.get(URL+"/tasks/"+response.task_id).status_code==200
