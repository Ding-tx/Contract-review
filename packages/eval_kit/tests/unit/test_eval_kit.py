import json
from pathlib import Path
from typing import Any

import pytest
from adp_eval_kit import CaseResult, mrr_at_k, percentile, recall_at_k
from adp_eval_kit.cli import main
from adp_eval_kit.registry import clear_registry

PROJECT_MODULE = """
import asyncio
from adp_eval_kit import Metric, Subset, accuracy, p95_seconds, register

STATE = {"in_flight": 0, "max_in_flight": 0, "calls": 0}

async def classify(case):
    STATE["calls"] += 1
    STATE["in_flight"] += 1
    STATE["max_in_flight"] = max(STATE["max_in_flight"], STATE["in_flight"])
    await asyncio.sleep(0.01)
    STATE["in_flight"] -= 1
    if case.get("boom"):
        raise RuntimeError("模型挂了")
    return {"correct": case["pred"] == case["contract_type"]}

def dropped(case):
    return {"dropped": case["dropped"]}

dropped_ratio = Metric(
    "dropped_ratio",
    lambda rs: {"dropped_ratio": sum(r.output.get("dropped", 0) for r in rs) / len(rs)},
    higher_is_better=False,
)

register(project="demo", subsets=[
    Subset(name="classify", dataset="data/classify.jsonl", target=classify,
           metrics=[accuracy(), p95_seconds()], group_by=["tags"]),
    Subset(name="citation", dataset="data/citation.jsonl", target=dropped,
           metrics=[dropped_ratio]),
])
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    clear_registry()
    mod_name = f"demo_evals_{tmp_path.name.replace('-', '_')}"
    (tmp_path / f"{mod_name}.py").write_text(PROJECT_MODULE, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "registry.yaml").write_text(f"demo: {mod_name}\n", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    rows = [
        {
            "case_id": "a",
            "contract_type": "purchase",
            "pred": "purchase",
            "tags": ["purchase", "docx"],
        },
        {"case_id": "b", "contract_type": "nda", "pred": "nda", "tags": ["nda", "docx"]},
        {"case_id": "c", "contract_type": "lease", "pred": "purchase", "tags": ["lease", "pdf"]},
        {"case_id": "d", "contract_type": "nda", "pred": "nda", "tags": ["nda", "pdf"]},
    ]
    (data / "classify.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n\n", encoding="utf-8"
    )
    (data / "citation.jsonl").write_text('{"dropped": 0}\n{"dropped": 1}\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _baseline(path: Path, data: dict[str, float]) -> Path:
    f = path / "baseline.json"
    f.write_text(json.dumps(data), encoding="utf-8")
    return f


def _run(project: Path, *extra: str, baseline: dict[str, float]) -> int:
    return main(
        [
            "run",
            "--project",
            "demo",
            "--registry",
            "registry.yaml",
            "--baseline",
            str(_baseline(project, baseline)),
            "--out",
            "out",
            *extra,
        ]
    )


def _report(project: Path) -> dict[str, Any]:
    (json_file,) = sorted((project / "out").glob("*.json"))
    data: dict[str, Any] = json.loads(json_file.read_text(encoding="utf-8"))
    return data


def test_pass_writes_json_and_md_with_groups(project: Path) -> None:
    rc = _run(project, "--subset", "classify", baseline={"classify.accuracy": 0.75})
    assert rc == 0
    data = _report(project)
    assert data["passed"] is True
    sub = data["subsets"][0]
    assert sub["metrics"]["classify.accuracy"] == 0.75
    assert sub["groups"]["tags=pdf"]["classify.accuracy.pdf"] == 0.5
    assert sub["groups"]["tags=nda"]["classify.accuracy.nda"] == 1.0
    md = next((project / "out").glob("*.md")).read_text(encoding="utf-8")
    assert "✅ 达到 baseline" in md
    assert "分组 tags=pdf" in md


def test_below_baseline_exit_1_and_group_threshold(project: Path) -> None:
    rc = _run(
        project,
        "--subset",
        "classify",
        baseline={"classify.accuracy": 0.7, "classify.accuracy.pdf": 0.9},
    )
    assert rc == 1
    checks = {c["key"]: c["status"] for c in _report(project)["baseline"]}
    assert checks == {"classify.accuracy": "pass", "classify.accuracy.pdf": "fail"}


def test_upper_bound_keys(project: Path) -> None:
    rc = _run(
        project,
        "--subset",
        "citation",
        baseline={"citation.dropped_ratio_max": 0.6, "classify.accuracy": 0.99},
    )
    assert rc == 0
    checks = {c["key"]: (c["status"], c["direction"]) for c in _report(project)["baseline"]}
    assert checks["citation.dropped_ratio_max"] == ("pass", "<=")
    assert checks["classify.accuracy"][0] == "skipped"  # 本次未运行该子集

    rc = _run(project, "--subset", "citation", baseline={"citation.dropped_ratio_max": 0.4})
    assert rc == 1


def test_lower_is_better_metric_without_max_suffix(project: Path) -> None:
    rc = _run(project, "--subset", "classify", baseline={"classify.p95_seconds": 0.0001})
    assert rc == 1
    (check,) = _report(project)["baseline"]
    assert check["direction"] == "<="


def test_missing_metric_is_failure(project: Path) -> None:
    rc = _run(project, "--subset", "classify", baseline={"classify.recall": 0.5})
    assert rc == 1
    assert _report(project)["baseline"][0]["status"] == "missing"


def test_limit_and_concurrency(project: Path) -> None:
    import importlib

    rc = _run(project, "--subset", "classify", "--limit", "2", "--concurrency", "1", baseline={})
    assert rc == 0
    state = importlib.import_module(
        (project / "registry.yaml").read_text().split(": ")[1].strip()
    ).STATE
    assert state["calls"] == 2
    assert state["max_in_flight"] == 1
    assert _report(project)["subsets"][0]["cases"] == 2


def test_case_errors_are_reported_not_fatal(project: Path) -> None:
    f = project / "data" / "classify.jsonl"
    f.write_text(f.read_text() + '{"case_id": "e", "boom": true, "tags": ["docx"]}\n')
    rc = _run(project, "--subset", "classify", baseline={"classify.accuracy": 0.5})
    assert rc == 0
    sub = _report(project)["subsets"][0]
    assert sub["errors"] == [{"case_id": "e", "error": "RuntimeError: 模型挂了"}]
    assert sub["metrics"]["classify.accuracy"] == 0.6


def test_config_errors_exit_2(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(project, "--subset", "nope", baseline={}) == 2
    assert "未注册的子集" in capsys.readouterr().err
    assert main(["run", "--project", "ghost", "--registry", "registry.yaml"]) == 2
    (project / "data" / "citation.jsonl").write_text("not json\n")
    assert _run(project, "--subset", "citation", baseline={}) == 2
    assert "citation.jsonl:1" in capsys.readouterr().err


def test_retrieval_metrics_and_percentile() -> None:
    results = [
        CaseResult("q1", {"expected": ["x"]}, {"ranked": ["a", "x", "b"]}),
        CaseResult("q2", {"expected": ["y", "z"]}, {"ranked": ["y", "c"]}),
        CaseResult("q3", {"expected": ["w"]}, error="boom"),
    ]
    assert recall_at_k(1)(results) == {"recall@1": pytest.approx((0 + 0.5 + 0) / 3)}
    assert recall_at_k(5)(results) == {"recall@5": pytest.approx((1 + 0.5 + 0) / 3)}
    assert mrr_at_k(10)(results) == {"mrr@10": pytest.approx((0.5 + 1 + 0) / 3)}
    assert percentile([5, 1, 3, 2, 4], 95) == 5
    assert percentile([], 95) == 0.0
