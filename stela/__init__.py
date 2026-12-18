"""Import Stela Data.

If you need to reload data inside you application,
use the stela_reload function.

"""

import keyword
import os
from typing import Any, List

from loguru import logger

from stela.config import StelaOptions
from stela.exceptions import StelaValueError
from stela.helpers.stub import create_stela_stub
from stela.main import StelaMain
from stela.utils import evaluate_value, show_value

__version__ = "10.0.0"

_RESERVED_ATTRS = frozenset(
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


def _is_valid_attribute_name(name: object, nested: bool = False) -> bool:
    """Return whether a setting name can be safely exposed as an attribute."""
    key = str(name)
    if not key.isidentifier() or keyword.iskeyword(key) or key.startswith("__"):
        return False
    return nested or key not in _RESERVED_ATTRS


def _get_stela() -> Any:
    stela_config = StelaOptions.get_config()

    stela_data = StelaMain(options=stela_config)
    stela_data.get_project_settings()

    # Enable or disable logs based on configuration
    # after the data is loaded
    if stela_config.show_logs:
        logger.enable("stela")
    else:
        logger.info("Disabling Stela logs.")
        logger.disable("stela")

    setting_slots: List[str] = []
    for key in stela_data.settings:
        key_name = str(key)
        if _is_valid_attribute_name(key_name) and key_name not in setting_slots:
            setting_slots.append(key_name)

    class Stela:
        __slots__ = ["_locked"] + setting_slots
        _stela_options: StelaOptions = stela_config
        _stela_data: StelaMain = stela_data

        def _get_attributes(self, current_obj: object, data_dict: dict, nested: bool = False):
            for attr, value in data_dict.items():
                attr_name = str(attr)
                if not _is_valid_attribute_name(attr_name, nested=nested):
                    logger.warning(f"Skipping unsafe or reserved setting name: {attr_name!r}")
                    continue
                if isinstance(value, dict):
                    nested_slots: List[str] = []
                    for nested_key in value:
                        nested_name = str(nested_key)
                        if _is_valid_attribute_name(nested_name, nested=True) and nested_name not in nested_slots:
                            nested_slots.append(nested_name)

                    class StelaNestedObj:
                        __slots__ = nested_slots

                    nested_obj = StelaNestedObj()
                    self._get_attributes(current_obj=nested_obj, data_dict=value, nested=True)
                    setattr(current_obj, attr_name, nested_obj)
                else:
                    current_value = evaluate_value(attr_name, value) if stela_config.evaluate_data else value
                    setattr(current_obj, attr_name, current_value)

        @property
        def current_environment(self):
            return self._stela_options.current_environment or self._stela_options.no_env_name

        @property
        def default_environment(self):
            return self._stela_options.default_environment or self._stela_options.no_env_name

        def __init__(self, *args, **kwargs):
            self._locked = False
            super().__init__(*args, **kwargs)

            self._get_attributes(current_obj=self, data_dict=stela_data.settings)

        def lock(self):
            self._locked = True

        def __getattribute__(self, item):
            # return from os.environ if exists and does not shadow the Stela API
            if item not in _RESERVED_ATTRS and not item.startswith("__") and item in os.environ:
                value = os.environ[item]
                logger.debug(f"Using environment value: {item}={show_value(value, stela_config.log_filtered_value)}")
                return evaluate_value(item, value) if stela_config.evaluate_data else value
            try:
                value = super().__getattribute__(item)
                if not item.startswith("_"):
                    logger.debug(f"Using stela value: {item}={show_value(value, stela_config.log_filtered_value)}")
                return value
            except AttributeError as exc:
                if stela_config.raise_on_missing_variable:
                    raise StelaValueError(f"Stela did not found value for {item}.") from exc
                logger.warning(f"Stela did not found value for {item}. Returning None.")
                return None

        def __setattr__(self, key, value):
            if key in self.__slots__ and hasattr(self, key):
                if key != "_locked" and self._locked:
                    raise StelaValueError(f"Attribute {key} is ready-only.")
            super().__setattr__(key, value)

        def get(self, var_name: str, raise_on_missing: bool = True):
            if raise_on_missing:
                try:
                    return getattr(self, var_name)
                except AttributeError as exc:
                    raise StelaValueError(f"Stela did not found value for {var_name}.") from exc
            return getattr(self, var_name, None)

        def get_or_default(self, var_name: str, default: Any):
            return getattr(self, var_name, default)

        def list(self) -> List[str]:
            return [k for k in self._stela_data.settings.keys()]

    create_stela_stub(stela_data.settings, stela_config.evaluate_data)

    stela = Stela()
    stela.lock()
    return stela


env = _get_stela()
