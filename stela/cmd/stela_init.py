"""Stela Initialization.

What we need here?

First of all, check if project already uses stela.

# Existing project (only)
1. Check if it needs to convert old keys.
2. If needed, convert old keys and create .env files.
3. Check if .gitignore exists. If not, create it. On this file, add the stela ignored files.

# New project
1. Check if .gitignore exists. If not, create it. On this file, add the stela ignored files.
2. Ask for stela env name, default is STELA_ENV.
3. Ask for default environment, default is development.

"""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import click
import tomlkit

from stela.config import StelaOptions

STELA_INI_FILE = ".stela"

PYPROJECT_TOML = "pyproject.toml"


def _validate_env_file_name(name: str) -> str:
    """Validate that an env file name is a safe single file name."""
    if not isinstance(name, str) or not name or name in {".", ".."}:
        raise ValueError(f"Invalid env file name: {name!r}")
    if any(char in name for char in ("/", "\\", "\x00", "\n", "\r")):
        raise ValueError(f"Invalid env file name: {name!r}")
    if Path(name).name != name:
        raise ValueError(f"Invalid env file name: {name!r}")
    return name


def _validate_environment_name(name: str) -> str:
    """Validate that an environment name cannot escape the project path."""
    if not isinstance(name, str) or not name or name in {".", ".."}:
        raise ValueError(f"Invalid environment name: {name!r}")
    if any(char in name for char in ("/", "\\", "\x00", "\n", "\r")):
        raise ValueError(f"Invalid environment name: {name!r}")
    return name


def _validate_environment_variable_name(name: str) -> str:
    """Validate that a Stela environment variable name is a valid identifier."""
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"Invalid environment variable name: {name!r}")
    return name


def _resolve_project_path(base: Path, relative_path: str) -> Path:
    """Resolve a path and ensure it stays inside the project directory."""
    if not isinstance(relative_path, str) or any(char in relative_path for char in ("\x00", "\n", "\r")):
        raise ValueError(f"Invalid relative path: {relative_path!r}")
    if Path(relative_path).is_absolute():
        raise ValueError(f"Path must be relative to the project directory: {relative_path!r}")
    base_resolved = base.resolve()
    resolved = (base_resolved / (relative_path or ".")).resolve()
    if resolved != base_resolved and base_resolved not in resolved.parents:
        raise ValueError(f"Path escapes the project directory: {relative_path!r}")
    return resolved


@dataclass
class StelaInit:
    root_dir: str
    old_env_config_found: bool = False
    env_file: str = StelaOptions.env_file
    default_environment: Optional[str] = None
    dotenv_file_path: str = StelaOptions.config_file_path

    def upsert_gitignore(self) -> bool:
        env_file = _validate_env_file_name(self.env_file)
        gitignore_path = _resolve_project_path(Path.cwd(), ".gitignore")
        file_exists = os.path.exists(".gitignore")
        if file_exists:
            with open(gitignore_path, "r", encoding="utf-8") as f:
                old_content = f.read()
        else:
            old_content = ""
            self.old_env_config_found = True
        new_lines = []
        found_env_entry = False
        # Keep .env ignored if it cannot be safely moved to .env.local, since it may contain secrets.
        can_unignore_env = not (os.path.exists(".env") and os.path.lexists(".env.local"))
        for line in old_content.splitlines(keepends=True):
            if line.strip() == ".env":
                found_env_entry = True
                if can_unignore_env:
                    new_lines.append(line.replace(".env", "!.env  # Modified by Stela", 1))
                else:
                    new_lines.append(line)
            else:
                new_lines.append(line)
        if found_env_entry:
            self.old_env_config_found = True
        new_content = "".join(new_lines)
        if "*.stela.back" not in new_content:
            new_content += "\n# Stela\n"
            new_content += "*.stela.back\n"
        if new_content and not new_content.endswith(("\n", "\r")):
            new_content += "\n"
        if f"{env_file}.local" not in new_content:
            new_content += f"{env_file}.local\n"
        if f"{env_file}.*.local" not in new_content:
            new_content += f"{env_file}.*.local\n"
        changed = new_content != old_content
        if changed:
            click.secho("Updating .gitignore file.", fg="green")
            with open(gitignore_path, "w", encoding="utf-8") as f:
                f.write(new_content)
        return changed

    def add_stela_config(self, use_default):
        from stela.parsers.reader import StelaFileReader

        reader = StelaFileReader()
        stela_config = {}
        pyproject_doc = None
        pyproject_content = None
        project_path = Path.cwd()
        stela_ini_path = _resolve_project_path(project_path, STELA_INI_FILE)
        pyproject_path = _resolve_project_path(project_path, PYPROJECT_TOML)
        if os.path.exists(STELA_INI_FILE):
            stela_config = reader.load_ini(stela_ini_path)
        if not stela_config and os.path.exists(PYPROJECT_TOML):
            with open(pyproject_path, "r", encoding="utf-8") as f:
                pyproject_content = f.read()
            pyproject_doc = tomlkit.parse(pyproject_content)
            toml_settings = reader.load_toml(pyproject_path)
            stela_config = toml_settings.get("tool", {}).get("stela", {})

        if use_default:
            new_stela_config = {
                "environment_variable_name": StelaOptions.environment_variable_name,
                "evaluate_data": StelaOptions.evaluate_data,
                "show_logs": StelaOptions.show_logs,
                "env_file": StelaOptions.env_file,
                "config_file_path": StelaOptions.config_file_path,
            }
        else:
            new_stela_config = {
                "environment_variable_name": _validate_environment_variable_name(
                    click.prompt(
                        "Stela environment variable name",
                        default=stela_config.get(
                            "environment_variable_name",
                            StelaOptions.environment_variable_name,
                        ),
                    )
                ),
            }
            use_default_env = click.confirm("Use default environment?", default=False)
            if use_default_env:
                self.default_environment = _validate_environment_name(
                    click.prompt(
                        "Default environment",
                        default=stela_config.get("default_environment", "development"),
                    )
                )
                new_stela_config["default_environment"] = self.default_environment
            new_stela_config["evaluate_data"] = click.confirm(
                "Evaluate data from env files?",
                default=stela_config.get("evaluate_data", StelaOptions.evaluate_data),
            )
            new_stela_config["show_logs"] = click.confirm(
                "Show logs?",
                default=stela_config.get("show_logs", StelaOptions.show_logs),
            )
            if new_stela_config["show_logs"]:
                new_stela_config["log_filtered_value"] = click.confirm(
                    "Show filtered values in logs?",
                    default=stela_config.get("log_filtered_value", StelaOptions.log_filtered_value),
                )
            self.env_file = _validate_env_file_name(
                click.prompt(
                    "Default env file",
                    default=stela_config.get("env_file", StelaOptions.env_file),
                )
            )
            new_stela_config["env_file"] = self.env_file
            self.dotenv_file_path = click.prompt(
                "Default relative path for dotenv files?",
                default=stela_config.get("config_file_path", StelaOptions.config_file_path),
            )
            _resolve_project_path(Path.cwd(), self.dotenv_file_path)
            new_stela_config["config_file_path"] = self.dotenv_file_path

        if not use_default:
            use_toml = (
                click.confirm("Save stela config in pyproject.toml file?", default=True) if pyproject_content else False
            )
        else:
            use_toml = False

        if use_toml:
            if pyproject_doc is not None:
                pyproject_doc.setdefault("tool", {})["stela"] = new_stela_config
                with open(pyproject_path, "w", encoding="utf-8") as f:
                    f.write(tomlkit.dumps(pyproject_doc))
                    click.secho(f"Updating {PYPROJECT_TOML} file with stela configuration", dim=True)
            if os.path.exists(STELA_INI_FILE):
                os.remove(stela_ini_path)
                click.secho(f"Removing file {STELA_INI_FILE}", dim=True)
        else:
            with open(stela_ini_path, "w", encoding="utf-8") as f:
                f.write("[stela]\n")
                for k, v in new_stela_config.items():
                    f.write(f"{k} = {v}\n")
                click.secho(f"Updating {STELA_INI_FILE} file with stela configuration", dim=True)
            if pyproject_content and "[tool.stela]" in pyproject_content and pyproject_doc is not None:
                del pyproject_doc["tool"]["stela"]
                with open(pyproject_path, "w", encoding="utf-8") as f:
                    f.write(tomlkit.dumps(pyproject_doc))
                click.secho(
                    f"Removing stela configuration from  {PYPROJECT_TOML} file",
                    dim=True,
                )

    def run(self, use_default):
        if use_default:
            click.secho("Using default stela config options.", fg="green")
        self.add_stela_config(use_default)
        self.upsert_gitignore()
        self.create_env_files()
        click.secho("Stela successfully initialized.", fg="green", bold=True)

    def _create_env_file(self, filename, comment):
        filename = _validate_env_file_name(filename)
        base_path = Path.cwd().resolve()
        path = _resolve_project_path(base_path, self.dotenv_file_path)
        file_path = _resolve_project_path(path, filename)
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
        file_exists = file_path.exists()
        if not file_exists:
            path_resolved = os.path.relpath(file_path, base_path)
            click.secho(f"Creating {path_resolved}", dim=True)
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(f"# {comment}\n")

    def create_env_files(self):
        file_exists = os.path.exists(".env")
        if file_exists:
            if self.old_env_config_found:
                if os.path.lexists(".env.local"):
                    click.secho(
                        "Found old .env file, but .env.local already exists. Skipping rename to avoid overwriting it.",
                        fg="yellow",
                    )
                else:
                    click.secho("Found old .env file. Renaming to .env.local", fg="yellow")
                    os.rename(".env", ".env.local")
        else:
            self._create_env_file(
                self.env_file,
                "Add here your settings and fake secrets. You can commit this file.\n\n#MY_SECRET=fake_value",
            )
            self._create_env_file(
                f"{self.env_file}.local",
                "Add here your local settings and/or real secrets. DO NOT commit this file.\n\n#MY_SECRET=real_value",
            )
            if self.default_environment:
                self._create_env_file(
                    f"{self.env_file}.{self.default_environment}",
                    f"Add here your settings for the default environment. "
                    f"You can commit this file.\n\n#MY_{self.default_environment.upper()}_SECRET=fake_value",
                )
                self._create_env_file(
                    f"{self.env_file}.{self.default_environment}.local",
                    f"Add here your local settings for the default environment. "
                    f"DO NOT commit this file.\n\n#MY_{self.default_environment.upper()}_SECRET=real_value",
                )
