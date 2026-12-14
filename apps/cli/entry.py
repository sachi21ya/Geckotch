"""The ``nightplay`` command: the language first, then the commands (rc16).

The commands' help is read as their module is imported, so the language a run speaks
(apps/language.py) is chosen before apps.cli.main is imported."""

from __future__ import annotations

import os


def main() -> None:
    from apps.language import use_language

    use_language(os.environ)
    from apps.cli.main import main as run

    run()


if __name__ == "__main__":
    main()
