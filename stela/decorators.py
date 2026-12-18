"""Stela Decorators."""

from functools import wraps


def stela_enable_logs(f):
    from loguru import logger

    from stela import env

    @wraps(f)
    def wrapper(*args, **kwargs):
        logger.enable("stela")
        try:
            return f(*args, **kwargs)
        finally:
            logger.disable("stela")
            if env._stela_options.show_logs:
                logger.enable("stela")

    return wrapper


def stela_disable_logs(f):
    from loguru import logger

    from stela import env

    @wraps(f)
    def wrapper(*args, **kwargs):
        logger.disable("stela")
        try:
            return f(*args, **kwargs)
        finally:
            if env._stela_options.show_logs:
                logger.enable("stela")

    return wrapper
