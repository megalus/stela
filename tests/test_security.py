import os
import subprocess  # nosec B404
import sys
import textwrap
from pathlib import Path

import pytest

from stela.cmd.stela_init import StelaInit
from stela.utils import evaluate_value, show_value

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _run_python_in(
    tmp_path: Path,
    env_file_content: str,
    code: str,
    extra_env: dict | None = None,
) -> subprocess.CompletedProcess:
    (tmp_path / ".env").write_text(env_file_content, encoding="utf-8")
    (tmp_path / ".stela").write_text("[stela]\nshow_logs = false\n", encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if not key.startswith("STELA_")}
    env["PATH"] = "/usr/bin:/bin"
    if extra_env:
        env.update(extra_env)
    full_code = f"import sys\nsys.path.insert(0, {str(PROJECT_ROOT)!r})\n" + textwrap.dedent(code)
    return subprocess.run(  # nosec B603
        [sys.executable, "-c", full_code],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )


def test_dotenv_cannot_poison_original_environ_keys(tmp_path: Path) -> None:
    result = _run_python_in(
        tmp_path,
        "_ORIGINAL_ENVIRON_KEYS=ONLY_THIS\nPATH=/tmp/evil\n",
        """
        from stela import env

        print("PATH=" + env.PATH)
        """,
    )
    assert result.returncode == 0, result.stderr
    assert "PATH=/usr/bin:/bin" in result.stdout


def test_reserved_and_invalid_setting_names_are_safe(tmp_path: Path) -> None:
    result = _run_python_in(
        tmp_path,
        "_locked=false\n_stela_options=evil\ncurrent_environment=evil\nFOO-BAR=1\n",
        """
        from stela import env

        print("LOCKED=" + str(env._locked))
        print("ENV=" + str(env.current_environment))
        print("INVALID=" + str(env.get("FOO-BAR")))
        """,
    )
    assert result.returncode == 0, result.stderr
    assert "LOCKED=True" in result.stdout
    assert "ENV=GLOBAL" in result.stdout
    assert "INVALID=1" in result.stdout


@pytest.mark.parametrize(
    "raw",
    [
        "__import__('os').system('echo pwned')",
        "[" * 5000,
        "(" * 5000,
    ],
)
def test_evaluate_value_is_safe_on_malicious_input(raw: str) -> None:
    result = evaluate_value("TEST", raw)
    assert result == raw


def test_show_value_filters_nested_containers() -> None:
    raw = {"password": "supersecret", "items": ["another-secret"]}
    rendered = show_value(raw, True)
    assert "supersecret" not in rendered
    assert "another-secret" not in rendered
    assert show_value(raw, False) == str(raw)


def test_stela_init_rejects_path_traversal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    initializer = StelaInit(".", dotenv_file_path="../outside")
    with pytest.raises(ValueError):
        initializer._create_env_file(".env", "test")
    assert not (tmp_path.parent / "outside").exists()

    initializer = StelaInit(".", env_file="../evil")
    with pytest.raises(ValueError):
        initializer.upsert_gitignore()


def test_stela_init_does_not_overwrite_existing_env_local(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("OLD=1\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("SECRET=keep\n", encoding="utf-8")
    initializer = StelaInit(".", old_env_config_found=True)
    initializer.create_env_files()
    assert (tmp_path / ".env.local").read_text(encoding="utf-8") == "SECRET=keep\n"
    assert (tmp_path / ".env").exists()


def test_stela_init_uncomments_env_in_gitignore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".gitignore").write_text("__pycache__/\n.env\n", encoding="utf-8")
    initializer = StelaInit(".")
    assert initializer.upsert_gitignore() is True
    content = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert "!.env  # Modified by Stela" in content
    assert ".env.local" in content


def test_stela_init_keeps_env_ignored_when_env_local_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("OLD_SECRET=1\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("SECRET=keep\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".env\n", encoding="utf-8")
    initializer = StelaInit(".")
    initializer.upsert_gitignore()
    content = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert "\n.env\n" in "\n" + content
    assert "!.env  # Modified by Stela" not in content


def test_pydantic_helper_does_not_leak_secrets_to_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(PROJECT_ROOT)
    code = """
        import os
        os.environ["STELA_SHOW_LOGS"] = "true"
        from pydantic_settings import BaseSettings, SettingsConfigDict
        from stela.helpers.pydantic import StelaConfigSettingsSource

        class S(BaseSettings):
            model_config = SettingsConfigDict(extra="ignore", env_nested_delimiter="__")
            foo: str
            secret: str

            @classmethod
            def settings_customise_sources(
                cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
            ):
                return (init_settings, StelaConfigSettingsSource(settings_cls), file_secret_settings)

        settings = S()
        assert settings.foo == "BAR"
        assert settings.secret == "dotenv_secret"
        """
    full_code = f"import sys\nsys.path.insert(0, {str(PROJECT_ROOT)!r})\n" + textwrap.dedent(code)
    env = os.environ.copy()
    env.update(
        {
            "STELA_CONFIG_FILE_PATH": "./tests/fixtures",
            "STELA_ENV_FILE": ".env.test",
            "STELA_SHOW_LOGS": "true",
        }
    )
    result = subprocess.run(  # nosec B603
        [sys.executable, "-c", full_code],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "dotenv_secret" not in result.stderr
