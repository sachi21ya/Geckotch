"""Unity tests that enter Play (ADR-0162): one that enters and never leaves leaves the tests
after it running in Play, so it is ignored before anything runs (NUnit's Ignore)."""

from __future__ import annotations

import re

IGNORED = '[NUnit.Framework.Ignore("Geckotch: enters Play and does not leave it")]'
_TEST = re.compile(r"^([ \t]*)\[(?:UnityTest|Test)\b", re.MULTILINE)
_NAME = re.compile(r"\b(?:public|internal|private|protected)\b[^(;{]*?\b(\w+)\s*\(")


def set_aside_unleft_play(text: str) -> tuple[str, list[str]]:
    """``text`` with each test that has ``EnterPlayMode`` and no ``ExitPlayMode`` ignored, and
    those tests' names. A test runs from its ``[Test]``/``[UnityTest]`` to the next one."""
    starts = list(_TEST.finditer(text))
    out, names, last = [], [], 0
    for i, start in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        body = text[start.start() : end]
        above = text[: start.start()].rstrip().rsplit("\n", 1)[-1].strip()
        if "EnterPlayMode" in body and "ExitPlayMode" not in body and above != IGNORED:
            found = _NAME.search(body)
            names.append(found.group(1) if found else "?")
            out.append(text[last : start.start()] + f"{start.group(1)}{IGNORED}\n")
            last = start.start()
    out.append(text[last:])
    return "".join(out), names
