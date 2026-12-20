"""What a game keeps between Unity runs outside its project (ADR-0161 addendum 21): its
persistent data (``Application.persistentDataPath``: ``%USERPROFILE%/AppData/LocalLow/<company>/
<product>`` on Windows) and its PlayerPrefs (the Editor's under
``HKCU/Software/Unity/UnityEditor/<company>/<product>``). Both are named by the project's company
and product, so every run of every version, and the person's own Editor, shared them.

A run's project copy is given a company of Geckotch's own (``RUN_COMPANY``) before its first
compile, and each test run starts with that company's data and PlayerPrefs for the product
cleared: no run sees what an earlier one, or the person, left, and the person's own data is
never touched. A project without ProjectSettings.asset, or without the two names in it, is left
as it is, and nothing is cleared.
"""

from __future__ import annotations

import contextlib
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

RUN_COMPANY = "GeckotchRuns"
SETTINGS = Path("ProjectSettings") / "ProjectSettings.asset"
_COMPANY = re.compile(r"^(\s*companyName:[ \t]*)(.*)$", re.MULTILINE)
_PRODUCT = re.compile(r"^\s*productName:[ \t]*(.*?)\s*$", re.MULTILINE)
PREFS_KEY = r"Software\Unity\UnityEditor"


def own_company(game: Path) -> str | None:
    """The project's product name, its company made ``RUN_COMPANY`` (written only when it is
    not already); None when the settings do not name both."""
    settings = game / SETTINGS
    try:
        text = settings.read_text(encoding="utf-8")
    except OSError:
        return None
    company, product = _COMPANY.search(text), _PRODUCT.search(text)
    if company is None or product is None or not product.group(1):
        return None
    if company.group(2).strip() != RUN_COMPANY:
        settings.write_text(_COMPANY.sub(rf"\g<1>{RUN_COMPANY}", text, count=1),
                            encoding="utf-8", newline="")  # fmt: skip
    return product.group(1)


def clear_store(game: Path, home: Path, clear_prefs: Callable[[str, str], None]) -> None:
    """Before a test run: the run company's persistent data and PlayerPrefs for the product
    cleared (``home``: LocalLow)."""
    product = own_company(game)
    if product is None:
        return
    shutil.rmtree(home / RUN_COMPANY / product, ignore_errors=True)
    clear_prefs(RUN_COMPANY, product)


def editor_prefs_cleared(company: str, product: str) -> None:
    """The Editor's PlayerPrefs of ``company``/``product`` deleted (Windows' registry; nothing
    elsewhere, nor when there are none)."""
    if sys.platform != "win32":
        return
    import winreg

    with contextlib.suppress(OSError):  # none yet, or keys under it (PlayerPrefs has values)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{PREFS_KEY}\{company}\{product}")


def locallow() -> Path:
    return Path.home() / "AppData" / "LocalLow"
