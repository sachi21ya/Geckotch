"""A differing value as a line of D's report and of the MCP answer (ADR-0162 addendum 3).

Items the judge aligned and found added or removed (core/observe/align.py) are one sentence:
where they are, how many, the first ones; any other value is ``key: before → after``.
"""

from __future__ import annotations

import json

from core.i18n import Msg, t
from core.observe.align import block_of
from core.tape.entry import cut_value

ITEMS_SHOWN = 3  # items named in a sentence; the rest are counted
ITEM_CHARS = 40
_NAMES = ("key", "name", "id", "label")  # the field an item is named by, when it has one


def _item(item: object) -> str:
    if isinstance(item, dict) and item:
        named = {str(k).strip().lower(): v for k, v in item.items()}
        pick = next((named[n] for n in _NAMES if n in named), None)
        item = pick if pick is not None else item
    text = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
    return cut_value(text, ITEM_CHARS)


def _items(value: str | None) -> str:
    try:
        items = json.loads(value or "")
    except ValueError:
        return cut_value(value or "", ITEM_CHARS)
    if not isinstance(items, list):
        return _item(items)
    named = [_item(i) for i in items[:ITEMS_SHOWN]]
    if len(items) > ITEMS_SHOWN:
        named.append(t(Msg.DIFF_BLOCK_MORE, count=len(items) - ITEMS_SHOWN))
    return ", ".join(named)


def block_sentence(key: str, before: str | None, after: str | None) -> str | None:
    """The sentence for items added or removed; None for any other value."""
    block = block_of(key)
    if block is None:
        return None
    if block.added:
        if before != "null" or after is None:
            return None
        if block.at is None:
            return t(Msg.DIFF_BLOCK_ADDED_HEAD, list=block.list, count=block.items,
                     items=_items(after))  # fmt: skip
        return t(Msg.DIFF_BLOCK_ADDED, at=block.at, count=block.items, items=_items(after))
    if after is not None:
        return None
    return t(Msg.DIFF_BLOCK_REMOVED, at=block.at, count=block.items, items=_items(before))


def value_line(
    key: str, before: str | None, after: str | None, tag: str = "", *, ticks: bool
) -> str:
    """A report's line (``ticks``: the key in backticks) or the MCP answer's line, without its
    leading "- ". A sentence for added or removed items has no tag: it says what happened."""
    said = block_sentence(key, before, after)
    if said is not None:
        return said
    if ticks:
        return t(Msg.REPORT_LABELLED, label=f"`{key}`", text=f"{before} → {after}{tag}")
    return f"{key}: {before} → {after}{tag}"
