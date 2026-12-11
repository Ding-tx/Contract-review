from pathlib import Path

import pytest
from adp_llm import PromptNotFoundError, PromptRegistry
from jinja2 import UndefinedError


@pytest.fixture
def pkg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    root = tmp_path / "demo_prompts_pkg"
    (root / "prompts").mkdir(parents=True)
    (root / "__init__.py").write_text("")
    (root / "prompts" / "classify.v1.jinja2").write_text(
        "{# owner: legal-ai · 变更说明：初版 #}\n合同标题：{{ title }}\n", encoding="utf-8"
    )
    (root / "prompts" / "classify.v2.jinja2").write_text("V2 {{ title }}", encoding="utf-8")
    (root / "prompts" / "classify.v10.jinja2").write_text("V10", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    return "demo_prompts_pkg"


def test_render_by_package_and_version(pkg: str) -> None:
    reg = PromptRegistry(pkg)
    assert reg.render("classify", version="v1", title="采购合同") == "合同标题：采购合同\n"
    assert reg.render("classify", version="v2", title="x") == "V2 x"
    assert reg.versions("classify") == ["v1", "v2", "v10"]


def test_missing_variable_and_template(pkg: str) -> None:
    reg = PromptRegistry(pkg)
    with pytest.raises(UndefinedError):
        reg.render("classify", version="v1")
    with pytest.raises(PromptNotFoundError):
        reg.render("classify", version="v3", title="x")
    with pytest.raises(ValueError, match="版本号"):
        reg.render("classify", version="latest")


def test_directory_mode(tmp_path: Path) -> None:
    (tmp_path / "a.v1.jinja2").write_text("hi {{ n }}")
    assert PromptRegistry(directory=tmp_path).render("a", n=1) == "hi 1"
    with pytest.raises(ValueError):
        PromptRegistry()
