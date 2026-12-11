from pathlib import Path

import pytest
from adp_core.settings import (
    BaseServiceSettings,
    all_settings_classes,
    insecure_prod_values,
    missing_from_env_example,
    read_env_file,
    settings_env_names,
)
from pydantic import Field
from pydantic_settings import SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]


class DemoSettings(BaseServiceSettings):
    model_config = SettingsConfigDict(env_prefix="DEMO_")

    max_items: int = Field(3, description="示例字段")


def test_base_fields_read_adp_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV", "test")
    monkeypatch.setenv("ADP_DATABASE_URL", "postgresql+asyncpg://u:p@db:5432/x")
    monkeypatch.setenv("LANGFUSE_ENABLED", "true")
    monkeypatch.setenv("ADP_LLM_ENDPOINTS", '{"chat-main":{"base_url":"http://m/v1","model":"q"}}')
    s = BaseServiceSettings(_env_file=None)
    assert s.env == "test"
    assert s.database_url.endswith("@db:5432/x")
    assert s.langfuse_enabled is True
    assert s.llm_endpoints["chat-main"].model == "q"


def test_subclass_prefix_only_affects_own_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MAX_ITEMS", "9")
    monkeypatch.setenv("ADP_REDIS_URL", "redis://r:6379/1")
    monkeypatch.setenv("DEMO_REDIS_URL", "redis://wrong")
    s = DemoSettings(_env_file=None)
    assert s.max_items == 9
    assert s.redis_url == "redis://r:6379/1"
    names = settings_env_names(DemoSettings)
    assert names["max_items"] == ["DEMO_MAX_ITEMS"]
    assert names["redis_url"] == ["ADP_REDIS_URL"]
    assert names["env"] == ["ENV"]


def test_all_fields_have_description() -> None:
    for cls in (BaseServiceSettings, DemoSettings):
        for name, field in cls.model_fields.items():
            assert field.description, f"{cls.__name__}.{name} 缺少 description"


def test_missing_from_env_example_reports_subclass_field(tmp_path: Path) -> None:
    example = tmp_path / ".env.example"
    example.write_text((REPO_ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    keys = read_env_file(example)
    missing = missing_from_env_example([BaseServiceSettings, DemoSettings], keys)
    assert missing == ["DemoSettings.max_items: DEMO_MAX_ITEMS"]

    example.write_text(example.read_text(encoding="utf-8") + "DEMO_MAX_ITEMS=3  # 注释\n")
    assert missing_from_env_example([DemoSettings], read_env_file(example)) == []


def test_repo_env_example_covers_base_settings() -> None:
    keys = read_env_file(REPO_ROOT / ".env.example")
    assert missing_from_env_example([BaseServiceSettings], keys) == []


def test_all_settings_classes_finds_subclasses() -> None:
    assert DemoSettings in all_settings_classes()


def test_read_env_file_strips_inline_comment(tmp_path: Path) -> None:
    f = tmp_path / ".env"
    f.write_text("ENV=prod                 # dev | test | prod\nEMPTY=\n", encoding="utf-8")
    assert read_env_file(f) == {"ENV": "prod", "EMPTY": ""}


def test_insecure_prod_values() -> None:
    env = {
        "ENV": "prod",
        "ADP_JWT_SECRET": "change-me",
        "ADP_DATABASE_URL": "postgresql+asyncpg://adp:change-me@pg/adp",
        "ADP_S3_ACCESS_KEY": "adp",
    }
    assert insecure_prod_values(env) == ["ADP_DATABASE_URL", "ADP_JWT_SECRET"]
    assert insecure_prod_values({**env, "ENV": "dev"}) == []


def test_env_value_reads_dynamic_name(monkeypatch: pytest.MonkeyPatch) -> None:
    from adp_core.settings import env_value

    monkeypatch.setenv("SOME_DYNAMIC_KEY", "v1")
    assert env_value("SOME_DYNAMIC_KEY") == "v1"
    assert env_value("SURELY_MISSING_KEY_123", "dflt") == "dflt"
