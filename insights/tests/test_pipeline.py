import json

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from insights.api.main import create_app
from insights.cli import app
from insights.core.settings import ROOT
from insights.graph.build import execute, repository
from insights.graph.verification_node import deterministic


def test_golden_run_quality_gates(settings, brief):
    report = execute(settings, brief, fixture=True)
    repo = repository(settings, fixture=True)
    run_id = report["run_id"]
    assert {f["kind"] for f in report["findings"]} == {
        "trend",
        "competitor",
        "pain_point",
        "opportunity",
    }
    appendix = {e["id"]: e for e in report["evidence"]}
    for finding in report["findings"]:
        assert finding["verified"] and finding["confidence_label"] in {"High", "Medium", "Low"}
        assert finding["evidence_ids"] and all(i in appendix for i in finding["evidence_ids"])
        for i in finding["evidence_ids"]:
            item = appendix[i]
            assert item["quote"] in repo.chunk(run_id, item["chunk_id"]).text
        if finding["kind"] == "opportunity":
            assert len({appendix[i]["domain"] for i in finding["evidence_ids"]}) >= 2
    assert all(item["evidence_ids"] for item in report["executive_summary"])
    assert report["cost"]["cost_usd"] <= brief.budget.max_usd
    assert any("trends unavailable" in w for w in report["warnings"])
    assert len(repo.documents(run_id)) == 5
    assert len(repo.call_log(run_id)) == 7
    directory = settings.reports_dir / run_id
    assert json.loads((directory / "report.json").read_text()) == report
    markdown = (directory / "report.md").read_text(encoding="utf-8")
    for heading in [
        "Executive summary",
        "Emerging trends",
        "Competitor landscape",
        "Customer pain points",
        "Market / demand signals",
        "Opportunity areas",
        "Regulatory / market considerations",
        "Evidence appendix",
        "Method, limitations, and run cost",
    ]:
        assert heading in markdown
    assert repo.run(run_id)["status"] == "completed"
    assert execute(settings, fixture=True, run_id=run_id) == report


def test_invalid_and_cross_run_citations_dropped(settings, brief):
    report = execute(settings, brief, fixture=True)
    repo = repository(settings, True)
    other_run = repo.new_run(brief)
    item = report["evidence"][0]
    draft = {
        "key": "bad",
        "kind": "trend",
        "title": "Invented",
        "summary": "Unfounded claim 99999",
        "citations": [{"chunk_id": item["chunk_id"], "quote": item["quote"]}],
    }
    assert deterministic([draft], repo, report["run_id"]) == []
    draft["summary"] = "A claim"
    assert deterministic([draft], repo, other_run) == []


def test_empty_run_loops_only_once(settings, brief):
    settings.min_document_chars = 100000
    report = execute(settings, brief, fixture=True)
    repo = repository(settings, True)
    row = repo.run(report["run_id"])
    assert row["state"]["loops"] == 1 and row["status"] == "partial"
    assert report["findings"] == []


def test_resume_after_failure(settings, brief, monkeypatch):
    from insights.llm.fake import FakeGemini

    original = FakeGemini.generate

    def fail_analysis(self, purpose, *args, **kwargs):
        if purpose == "analysis":
            raise RuntimeError("simulated crash")
        return original(self, purpose, *args, **kwargs)

    repo = repository(settings, True)
    run_id = repo.new_run(brief)
    monkeypatch.setattr(FakeGemini, "generate", fail_analysis)
    with pytest.raises(RuntimeError):
        execute(settings, fixture=True, run_id=run_id)
    assert repo.run(run_id)["status"] == "failed"
    monkeypatch.setattr(FakeGemini, "generate", original)
    report = execute(settings, fixture=True, run_id=run_id)
    assert len(report["findings"]) == 4
    assert len([c for c in repo.call_log(run_id) if c["purpose"] == "plan"]) == 1


def test_api(settings, brief):
    client = TestClient(create_app(settings, fixture=True))
    assert client.get("/health").status_code == 200
    response = client.post("/runs", json=brief.model_dump())
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert client.get(f"/runs/{run_id}").json()["status"] == "completed"
    assert client.get(f"/runs/{run_id}/report").json()["findings"]
    assert (
        client.get(f"/runs/{run_id}/report?format=md")
        .headers["content-type"]
        .startswith("text/plain")
    )
    assert client.get("/runs/not-a-uuid").status_code == 422
    assert client.get("/runs/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.post("/runs", json={"product": "?"}).status_code == 422


def test_cli_dry_run():
    result = CliRunner().invoke(
        app,
        ["run", "--brief", str(ROOT / "config/briefs/dental_ai_receptionist_us.yaml"), "--dry-run"],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["network_calls"] == 0


def test_cli_report_and_cost_options(settings, brief, monkeypatch):
    monkeypatch.setattr("insights.cli.get_settings", lambda: settings)
    report = execute(settings, brief, fixture=True)
    runner = CliRunner()
    result = runner.invoke(
        app, ["report", "--run-id", report["run_id"], "--format", "json", "--fixture"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["run_id"] == report["run_id"]
    result = runner.invoke(app, ["cost", "--run-id", report["run_id"], "--fixture"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["total"]["cost_usd"] == 0
