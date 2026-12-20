"""Lists compared item by item after aligning them (Unity's D, ADR-0162 addendum 2).

A list a test observes is printed one item per key (``ids[3]``, ``ids[3].x``). When the change
adds or removes items in the middle, every later index points at another item, and each shows as
a difference though only its place moved. Here the items of the before-runs and of the after run
are aligned (difflib's matching of the longest common runs): items that only moved are no
difference; a run of items added or removed is one difference, named by where it is; an item put
in another's place is compared field by field, as before. Only a list that items were only added
to, or only removed from, is aligned; any other is compared as before: a series of repeated values
matches in another way in each run, and runs that show other differences are not found.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from difflib import SequenceMatcher
from typing import NamedTuple

# An item's index: in brackets (``ids[3].x``) or a number standing alone (``row 3 kind``). Not a
# repeat's number (``name#2``), not part of a word or of a decimal.
_ITEM = re.compile(
    r"^(?P<list>.*?\[)(?P<index>\d+)(?P<rest>\].*)$"
    r"|^(?P<wlist>.*?(?<![\w.#]))(?P<windex>\d+)(?P<wrest>(?![\w.]).*)$"
)


def item_of(key: str) -> tuple[str, int, str] | None:
    """(list, index, the rest of the key) for a key of a list's item; None for any other. The key
    is ``list + str(index) + rest``."""
    found = _ITEM.match(key)
    if found is None:
        return None
    if found["list"] is not None:
        return found["list"], int(found["index"]), found["rest"]
    return found["wlist"], int(found["windex"]), found["wrest"]


def _block(name: str, what: str) -> str:
    """The key of items added or removed: ``ids[+5 after 2]``, ``row +5 after 2``."""
    return f"{name}{what}]" if name.endswith("[") else f"{name}{what}"


def _items(values: Mapping[str, str], name: str) -> dict[int, dict[str, str]]:
    items: dict[int, dict[str, str]] = {}
    for key, value in values.items():
        found = item_of(key)
        if found is not None and found[0] == name:
            items.setdefault(found[1], {})[found[2]] = value
    return items


def _shown(item: Mapping[str, str], fields: Sequence[str]) -> object:
    """An item as one JSON value: its value, or its parts by the rest of their keys. Only the
    ``fields`` the base kept are shown (a field that wavered is not one: ADR-0162)."""

    def loaded(text: str) -> object:
        try:
            return json.loads(text)
        except ValueError:
            return text

    kept = {rest: value for rest, value in item.items() if not fields or rest in fields}
    if len(kept) == 1 and set(kept) <= {"", "]"}:  # the item is one value
        return loaded(next(iter(kept.values())))
    return {rest: loaded(value) for rest, value in sorted(kept.items())}


def align(
    differences: Sequence[tuple[str, str, str | None]],
    base: Mapping[str, str],
    branch: Mapping[str, str],
) -> list[tuple[str, str, str | None]]:
    """``differences`` as (key, base, branch), with each list that had items added or removed
    compared after its items are aligned. ``base``: the values compared; ``branch``: the run's."""
    names = sorted({found[0] for key, _b, _r in differences if (found := item_of(key))})
    out = list(differences)
    for name in names:
        before, after = _items(base, name), _items(branch, name)
        b_index, a_index = sorted(before), sorted(after)
        fields = sorted({rest for item in before.values() for rest in item})

        def sig(item: Mapping[str, str]) -> tuple[tuple[str, str | None], ...]:
            return tuple((rest, item.get(rest)) for rest in fields)  # noqa: B023

        codes = SequenceMatcher(
            None, [sig(before[i]) for i in b_index], [sig(after[j]) for j in a_index],
            autojunk=False,
        ).get_opcodes()  # fmt: skip
        added = sum(max(0, (j2 - j1) - (i2 - i1)) for _t, i1, i2, j1, j2 in codes)
        removed = sum(max(0, (i2 - i1) - (j2 - j1)) for _t, i1, i2, j1, j2 in codes)
        if not added and not removed:
            continue  # nothing added or removed: compared as before
        if added and removed:
            # Items both added and removed: a series of repeated values (a value per frame)
            # matches in another way each run; it is compared as before (ADR-0162 addendum 2).
            continue
        out = [d for d in out if (item_of(d[0]) or ("",))[0] != name]
        for tag, i1, i2, j1, j2 in codes:
            pairs = min(i2 - i1, j2 - j1) if tag == "replace" else 0
            for k in range(pairs):
                b, a = before[b_index[i1 + k]], after[a_index[j1 + k]]
                out += [(f"{name}{a_index[j1 + k]}{rest}", value, a.get(rest))
                        for rest, value in sorted(b.items()) if a.get(rest) != value]  # fmt: skip
            if tag in ("delete", "replace") and i2 - i1 > pairs:
                gone = [_shown(before[i], fields) for i in b_index[i1 + pairs : i2]]
                key = _block(name, f"-{len(gone)} at {b_index[i1 + pairs]}")
                out.append((key, json.dumps(gone, ensure_ascii=False), None))
            if tag in ("insert", "replace") and j2 - j1 > pairs:
                new = [_shown(after[j], fields) for j in a_index[j1 + pairs : j2]]
                place = f"after {b_index[i1 + pairs - 1]}" if i1 + pairs > 0 else "before 0"
                out.append((_block(name, f"+{len(new)} {place}"), "null",
                            json.dumps(new, ensure_ascii=False)))  # fmt: skip
    return sorted(out)


_BLOCK = re.compile(
    r"^(?P<list>.*?)(?P<sign>[+-])(?P<count>\d+) (?P<how>after|at|before) (?P<index>\d+)"
    r"(?P<close>\]?)$"
)


class Block(NamedTuple):
    """Items the alignment found added or removed, read back from their key."""

    added: bool
    items: int  # how many
    list: str  # the list's name: ``ids``, ``row``
    at: str | None  # the item they come after (added) or start at (removed); None: the head


def block_of(key: str) -> Block | None:
    """The added or removed items a key of ``align`` names; None for any other key."""
    found = _BLOCK.match(key)
    if found is None or (found["close"] == "]") != found["list"].endswith("["):
        return None
    added, how = found["sign"] == "+", found["how"]
    if (added and how == "at") or (not added and how != "at"):
        return None
    at = None if how == "before" else f"{found['list']}{found['index']}{found['close']}"
    return Block(added, int(found["count"]), found["list"].rstrip("[ "), at)
