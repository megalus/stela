"""Stela Utils module."""

import os
from ast import literal_eval
from enum import Enum, unique
from importlib import reload
from pathlib import Path
from typing import Any, Dict, Optional

from loguru import logger


@unique
class StelaFileType(Enum):
    """Available formats for configuration files."""

    INI = [".ini"]
    JSON = [".json"]
    YAML = [".yaml", ".yml"]
    TOML = [".toml"]
    ENV = [".env"]


def read_env() -> Any:
    """Reload Stela configuration.

    This helper will import again stela module
    to update settings.

    """
    import stela

    reload(stela)
    return stela.env


def find_file_folder(file_name: str) -> Optional[Path]:
    """Find base folder for named file.

    For pyproject.toml and conf_stela.py files.

    Look for:
        1. Path defined in STELA_BASE_PATH environment variable
        2. Current working directory up to root
        3. Current file directory up to root


    :return: Optional Path
    """

    def look_for_file(current_path: Path) -> Optional[Path]:
        logger.debug(f"Looking for file '{file_name}' in path '{current_path}'")
        if current_path.joinpath(file_name).exists():
            return current_path
        if str(current_path) in ["/", "\\"] or current_path.parent == current_path:
            return None
        return look_for_file(current_path.parent)

    stela_base_path = os.getenv("STELA_BASE_PATH")
    if stela_base_path:
        logger.debug(f"Looking for file '{file_name}' in path '{stela_base_path}'")
        if Path(stela_base_path).joinpath(file_name).exists():
            return Path(stela_base_path)

    found_path = look_for_file(Path().cwd())
    if found_path:
        return found_path

    found_path = look_for_file(Path(__file__))
    return found_path


def merge_dicts(source_dict: Dict[Any, Any], target_dict: Dict[Any, Any]) -> None:
    """Merge source dictionary into target.

    Example:
        # from pyproject.toml

        [environment]
        test = true
        project.foo = "bar"
        project.x = "a"

        [environment.local]
        project.bar = "foo"
        project.x = "b"
        project.db.name = "test"

    Expected data for ENVIRONMENT=local:
        settings.to_dict = {
            "test": True,
            "project": {
                "foo": "bar,
                "project": {
                    "x": "b"
                },
                "bar": "foo",
                "db": {
                    "name": "test"
                },
            }
        }
    :param source_dict: The Source dictionary
    :param target_dict: The Target dictionary, which will me merged
    :current_key: Current Source Dictionary Key
    """

    def _merge_dicts(source, target, current_key):
        if isinstance(source[current_key], dict):
            if not target.get(current_key):
                target[current_key] = {}
            for k in source[current_key]:
                if not target[current_key].get(k):
                    target[current_key][k] = {}
                _merge_dicts(source[current_key], target[current_key], k)
        else:
            target[current_key] = source[current_key]

    for key in source_dict.keys():
        _merge_dicts(source_dict, target_dict, key)


def show_value(value: Any, filter_values: bool) -> str:
    """Shows dictionary value as plain text or filtered.

    For filtered values with less than 3 characters
    *** will be printed. Containers are filtered recursively so nested
    secrets are not exposed in logs.

    """
    if filter_values and isinstance(value, dict):
        items = ", ".join(f"{key!r}: {show_value(item, True)}" for key, item in value.items())
        return "{" + items + "}"
    if filter_values and isinstance(value, (list, tuple, set, frozenset)):
        if isinstance(value, list):
            left, right = "[", "]"
        elif isinstance(value, tuple):
            left, right = "(", ")"
        else:
            left, right = "{", "}"
        return left + ", ".join(show_value(item, True) for item in value) + right
    value = str(value)
    if filter_values:
        if len(value) < 4:
            return "***"
        visible_chars = min(int(len(value) / 3), 3)
        value = f"{value[:visible_chars]}***{value[-visible_chars:]}"
    return value


def get_base_path():
    path = find_file_folder(".stela")
    if not path:
        path = find_file_folder("pyproject.toml")
    if not path:
        path = Path().cwd()
    return path


def get_stela_config():
    """Return Stela Options instance.

    :return StelaOptions:
    """
    from stela.config import StelaOptions

    config = StelaOptions.get_config()
    return config


def read_env_files() -> Dict[str, Any]:
    """Return data parsed from env files.

    :return Dict[str, Any]:
    """
    from stela.main import StelaMain

    config = get_stela_config()
    data = StelaMain(config)
    data.read_env_files()
    return data.settings


def flatten_dict(d, parent_key="", sep="_"):
    """Flatten dict.

    :param d: Dict[Any, Any]
    :param parent_key: str
    :param sep: str
    :returns: Dict[str, Any]
    """
    items = []
    for k, v in d.items():
        new_key = f"{parent_key}{sep}{k}" if parent_key else k
        if isinstance(v, dict):
            items.extend(flatten_dict(v, new_key, sep=sep).items())
        else:
            items.append((new_key.upper(), v))
    return dict(items)


def merge_env(
    target: Dict[str, Any],
    env_data: Optional[Dict[str, Any]] = None,
    separator: str = "_",
) -> Dict[str, Any]:
    """Merge Env Data in target dict.

    Target dict can be a nested dictionary, with lower case keys.

    Example::
        {
          "project": {
             "debug": False
          },
        }

    Env data is always a flatten dict, with upper case keys.

    Example::
        {
          "PROJECT_DEBUG": True,
        }

    We need to flatten target dict merging keys using informed separator.
    After that, we will update target dict using the Env data.

    :param target: Dict[Any, Any]: dict to be merged
    :param env_data: Dict[Str, Any]: dict with env data
    :param separator: str: separator to flatten dict keys
    :returns: Dict[str, Any]
    """
    flat_dict = flatten_dict(target, sep=separator)
    if env_data:
        flat_dict.update(env_data)

    return flat_dict


def evaluate_value(item: str, value: Any) -> Any:
    """Evaluate a string value into the appropriate Python type.

    This function attempts JSON first (to support true/false, null, lists, and dicts),
    then falls back to ast.literal_eval for Python literals, and finally returns the
    original string when parsing is not applicable.

    Args:
        item: The variable name (used only for logging purposes).
        value: The raw value, usually a string coming from dotenv or os.environ.

    Returns:
        The parsed value with the most suitable Python type.
    """
    if isinstance(value, str):
        # Try JSON first to support lowercase booleans and JSON objects/arrays
        try:
            import json
            from json import JSONDecodeError

            current_value = json.loads(value)
            logger.debug(f"Using evaluated (json) value for: {item}. Type is: {type(current_value).__name__}")
            return current_value
        except (JSONDecodeError, ValueError, RecursionError, MemoryError):
            # Not a valid JSON scalar/object/array; try Python literal eval next
            pass
        # Fallback to Python literal evaluation for values like '1', '3.14', '[1, 2]'
        try:
            current_value = literal_eval(value)
            logger.debug(f"Using evaluated (literal) value for: {item}. Type is: {type(current_value).__name__}")
            return current_value
        except (ValueError, SyntaxError, TypeError, RecursionError, MemoryError):
            return value
    return value
