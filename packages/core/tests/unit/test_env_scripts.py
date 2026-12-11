import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]


def _run(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "ENV"}
    return subprocess.run(  # noqa: S603
        [sys.executable, str(REPO_ROOT / "scripts" / script), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_check_env_rejects_placeholder_in_prod(tmp_path: Path) -> None:
    f = tmp_path / ".env"
    f.write_text("ENV=prod\nADP_JWT_SECRET=change-me\nADP_S3_BUCKET=adp\n", encoding="utf-8")
    r = _run("check_env.py", "--env-file", str(f))
    assert r.returncode == 1
    assert "ADP_JWT_SECRET" in r.stdout
    assert "ADP_S3_BUCKET" not in r.stdout


def test_check_env_allows_placeholder_in_dev(tmp_path: Path) -> None:
    f = tmp_path / ".env"
    f.write_text("ENV=dev\nADP_JWT_SECRET=change-me\n", encoding="utf-8")
    assert _run("check_env.py", "--env-file", str(f)).returncode == 0


def test_check_env_passes_prod_without_placeholder(tmp_path: Path) -> None:
    f = tmp_path / ".env"
    f.write_text("ENV=prod\nADP_JWT_SECRET=s3cr3t-value\n", encoding="utf-8")
    assert _run("check_env.py", "--env-file", str(f)).returncode == 0


def test_check_env_example_detects_missing(tmp_path: Path) -> None:
    f = tmp_path / ".env.example"
    f.write_text("ENV=dev\n", encoding="utf-8")
    r = _run("check_env_example.py", "--example", str(f))
    assert r.returncode == 1
    assert "ADP_DATABASE_URL" in r.stdout


def test_check_env_example_passes_on_repo_file() -> None:
    r = _run("check_env_example.py")
    assert r.returncode == 0, r.stdout
