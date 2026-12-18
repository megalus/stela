import importlib
import os
import re
from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from stela.config import StelaOptions
from stela.exceptions import StelaEnvironmentNotFoundError
from stela.parsers.dotenv import read_dotenv
from stela.utils import show_value

_INTERNAL_ENV_KEYS_VAR = "_ORIGINAL_ENVIRON_KEYS"
_INJECTED_ENV_KEYS: dict[str, str] = {}
_FINAL_LOADER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+$")


def _get_forbidden_keys() -> set[str]:
    """Return environment keys that must never be overwritten by settings.

    System environment variables always take precedence over dotenv files.
    Keys injected by Stela on a previous load are tracked with their values,
    so a later dotenv layer can still override them while external changes
    to ``os.environ`` remain protected.
    """
    forbidden = {_INTERNAL_ENV_KEYS_VAR}
    original_keys = os.environ.get(_INTERNAL_ENV_KEYS_VAR, "")
    if original_keys:
        forbidden.update(key for key in original_keys.split(",") if key)
    for key, value in os.environ.items():
        if key == _INTERNAL_ENV_KEYS_VAR:
            continue
        if _INJECTED_ENV_KEYS.get(key) != value:
            forbidden.add(key)
    return forbidden


def _write_env_settings(settings: dict[str, Any]) -> None:
    """Write loaded settings to ``os.environ`` without overwriting system values."""
    forbidden_keys = _get_forbidden_keys()
    for key, value in settings.items():
        if value is None:
            continue
        key = str(key)
        if key == _INTERNAL_ENV_KEYS_VAR or key in forbidden_keys:
            continue
        str_value = value if isinstance(value, str) else str(value)
        os.environ[key] = str_value
        _INJECTED_ENV_KEYS[key] = str_value


@dataclass
class StelaMain:
    options: StelaOptions
    settings: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Save original environment keys.

        This is needed to avoid overwriting true system environment variables
        but to override values that were previously created by dotenv files (like .env)
        when reading the same variable again, in new dotenv files
        (like .env.local or .env.production).
        """
        original_keys = os.environ.get("_ORIGINAL_ENVIRON_KEYS", "")
        if not original_keys:
            os.environ["_ORIGINAL_ENVIRON_KEYS"] = ",".join(sorted(os.environ.keys()))

    def log_current_data(self, origin: str) -> None:
        def log_dict(dict_key: str, dict_value: any, parents: list):
            if isinstance(dict_value, dict):
                for k, v in dict_value.items():
                    if dict_key not in parents:
                        parents.append(dict_key)
                    log_dict(k, v, parents)
            else:
                parents_key = parents + [dict_key] if dict_key not in parents else parents
                logger.debug(
                    f"[{origin}] {'.'.join(parents_key)} = {show_value(dict_value, self.options.log_filtered_value)}"
                )

        for key, value in self.settings.items():
            log_dict(key, value, [])

    @property
    def environment(self) -> str:
        """Return Current Environment."""
        if not self.options.current_environment:
            raise StelaEnvironmentNotFoundError("Environment not found.")
        return self.options.current_environment

    def get_project_settings(self) -> None:
        env_data = self.read_env_files()

        loader_path = self.options.final_loader
        if not isinstance(loader_path, str) or not _FINAL_LOADER_PATTERN.fullmatch(loader_path):
            raise ValueError(f"Invalid final_loader path: {loader_path!r}")
        module_path = ".".join(loader_path.split(".")[:-1])
        loader_fn = loader_path.split(".")[-1]
        # The final_loader option is an intentional extension point validated above.
        module = importlib.import_module(module_path)  # nosemgrep
        self.settings = getattr(module, loader_fn)(options=self.options, env_data=env_data)
        self.settings.pop(_INTERNAL_ENV_KEYS_VAR, None)
        _write_env_settings(self.settings)
        if self.options.show_logs:
            logger.debug(
                f"Settings after running loader: "
                f"{[f'{k}={show_value(v, self.options.log_filtered_value)}' for k, v in self.settings.items()]}"
            )

    def read_env_files(self) -> dict[str, Any]:
        settings = {}
        current_environment = self.options.current_environment
        dotenv_files = [
            self.options.env_file,
            f"{self.options.env_file}.local",
        ]
        if current_environment:
            dotenv_files += [
                f"{self.options.env_file}.{current_environment.lower()}",
                f"{self.options.env_file}.{current_environment.lower()}.local",
            ]
        if self.options.show_logs:
            logger.debug(f"Looking for dotenv files: {dotenv_files}")
        for file in dotenv_files:
            env_settings = read_dotenv(
                stela_base_path=self.options.base_path,
                config_file_path=self.options.config_file_path,
                env_file=file,
                encoding=self.options.dotenv_encoding,
                verbose=self.options.warn_if_env_is_missing,
                show_logs=self.options.show_logs,
                filter_logs=self.options.log_filtered_value,
            )
            settings |= env_settings
        settings.pop(_INTERNAL_ENV_KEYS_VAR, None)
        _write_env_settings(settings)
        if self.options.show_logs:
            logger.debug(
                f"Settings after load all dotenv files: "
                f"{[f'{k}={show_value(v, self.options.log_filtered_value)}' for k, v in settings.items()]}"
            )
        return settings


def default_loader(options: StelaOptions, env_data: dict[str, Any]) -> dict[str, Any]:
    """Stela Default Loader.

    :param options: Stela Options
    :param env_data: Dict with environment data
    :return: Dict
    """
    from loguru import logger

    logger.info(f"Using Stela Default Loader. Current environment is: {options.current_environment}")
    return env_data
