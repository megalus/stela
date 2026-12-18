import keyword
import os
from pathlib import Path

from loguru import logger

from stela.utils import evaluate_value

_RESERVED_STUB_ATTRS = frozenset(
    {
        "_locked",
        "_stela_options",
        "_stela_data",
        "current_environment",
        "default_environment",
        "get",
        "get_or_default",
        "list",
        "lock",
    }
)

STUB_TEMPLATE = """from typing import Any
from .config import StelaOptions
from .main import StelaMain

class Stela:
    _stela_options: StelaOptions
    _stela_data: StelaMain

    current_environment: str
    default_environment: str
    def get(self, var_name: str, raise_on_missing: bool = True) -> Any: ...
    def get_or_default(self, var_name: str, default: Any) -> Any: ...
    def list(self) -> list[str]: ...

    # Dynamic attributes
    {all_envs}


env: Stela

"""

STUB_MODULE = "__init__.pyi"


def _is_valid_stub_attribute(key: object) -> bool:
    """Return whether a setting name can be safely written to the type stub."""
    name = str(key)
    return (
        name.isidentifier()
        and not keyword.iskeyword(name)
        and not name.startswith("__")
        and name not in _RESERVED_STUB_ATTRS
    )


def create_stela_stub(settings, evaluate_data: bool) -> tuple[bool, str]:
    try:
        import stela

        # Get os.environ only for the keys that are in fact environment keys
        filtered_environ = {
            k: v for k, v in os.environ.items() if not k.startswith("_") and k.isupper() and _is_valid_stub_attribute(k)
        }

        all_env_info = {k: v for k, v in {**filtered_environ, **settings}.items() if _is_valid_stub_attribute(k)}

        all_properties = []
        for k, v in sorted(all_env_info.items()):
            eval_value = evaluate_value(k, v) if evaluate_data else v
            all_properties.append(f"{k}: {type(eval_value).__name__}")

        content = STUB_TEMPLATE.format(all_envs="\n    ".join(all_properties))
        stela_dir = os.path.dirname(os.path.abspath(stela.__file__))
        file_path = Path.cwd().joinpath(stela_dir, STUB_MODULE)
        if file_path.is_symlink():
            message = f"Refusing to update Stela Stub through symlink at: {file_path}"
            logger.warning(message)
            return False, message
        old_content = ""
        if file_path.exists():
            with open(file_path, "r", encoding="utf-8") as f:
                old_content = f.read()
        if old_content != content:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(content)
                message = f"Updated Stela Stub at: {file_path}"
            logger.success(message)
        else:
            message = f"Stela Stub is up to date at: {file_path}"
            logger.debug(message)
        return True, message
    except Exception as exc:
        message = f"Error while attempt to upsert Stela Stub: {exc}"
        logger.warning(message)
        return False, message
