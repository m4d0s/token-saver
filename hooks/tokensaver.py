#!/usr/bin/env python3
"""Запуск TokenSaver без установки: добавляет корень репозитория в sys.path."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tokensaver.cli import main  # noqa: E402

sys.exit(main())
