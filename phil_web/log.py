# SPDX-License-Identifier: MIT
# Phil Web - the browser edition of Phil
# Copyright (c) 2026 David Aluu
# Licensed under the MIT License. See the LICENSE file in the project root.

import logging
from logging.handlers import RotatingFileHandler
from rich.logging import RichHandler


class SecretFilter(logging.Filter):
    def __init__(self, secrets: list[str] | None = None) -> None:
        super().__init__()
        supplied_secrets = secrets or []
        self.api_key = supplied_secrets[0] if supplied_secrets else ""
        self.secrets = [item for item in supplied_secrets[1:] if len(item) >= 8]

    def add_secret(self, secret: str) -> None:
        if secret and len(secret) >= 8 and secret not in self.secrets:
            self.secrets.append(secret)

    def filter(self, record: logging.LogRecord) -> bool:
        message = str(record.getMessage())
        for secret in ([self.api_key] if self.api_key else []) + self.secrets:
            message = message.replace(secret, "***")
        record.msg = message
        record.args = ()
        return True


def setup_logging(level: str = "INFO", log_file: str = "", api_key: str = "") -> logging.Logger:
    logger = logging.getLogger("phil_web")
    logger.setLevel(getattr(logging, level, logging.INFO))
    logger.propagate = False
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()

    secret_filter = SecretFilter([api_key] if api_key else [])
    terminal = RichHandler(show_path=False, show_level=True, show_time=True,
                           markup=False, rich_tracebacks=True)
    terminal.setFormatter(logging.Formatter("%(message)s", datefmt="%H:%M:%S"))
    terminal.addFilter(secret_filter)
    logger.addHandler(terminal)

    if log_file:
        try:
            file_handler = RotatingFileHandler(log_file, maxBytes=1024 * 1024,
                                               backupCount=3, encoding="utf-8")
            file_handler.setFormatter(logging.Formatter(
                "%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S"
            ))
            file_handler.addFilter(secret_filter)
            logger.addHandler(file_handler)
        except OSError as exc:
            logger.warning("Could not open log file %s: %s", log_file, exc)
    return logger
