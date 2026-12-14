"""Find UI nodes by UI path or by text (B3, ADR-0003)."""

from __future__ import annotations

from core.conditions import normalize_text
from core.model import UiNode
from core.schema import UiPath, UiPathSegment


def match_ui_path(root: UiNode, path: UiPath) -> list[UiNode]:
    """Return the visible nodes that ``path`` names.

    The first segment may match a node anywhere in the tree; each following segment
    must match a direct child of the previous one. Only the last node must be visible.
    """
    first, rest = path.segments[0], path.segments[1:]
    found: dict[str, UiNode] = {}
    for start in root.walk():
        if not _segment_matches(start, first):
            continue
        current = [start]
        for segment in rest:
            current = [
                child
                for node in current
                for child in node.children
                if _segment_matches(child, segment)
            ]
        for node in current:
            if node.visible:
                found.setdefault(node.node_id, node)
    return list(found.values())


def match_text(root: UiNode, text: str) -> list[UiNode]:
    """Return the visible nodes whose own text equals ``text`` after NFKC normalization."""
    wanted = normalize_text(text)
    return [
        node
        for node in root.walk()
        if node.visible and node.text is not None and normalize_text(node.text) == wanted
    ]


def chain_to(root: UiNode, node_id: str) -> list[UiNode] | None:
    """Return the nodes from ``root`` down to the node with ``node_id``, or None."""
    if root.node_id == node_id:
        return [root]
    for child in root.children:
        chain = chain_to(child, node_id)
        if chain is not None:
            return [root, *chain]
    return None


def ui_path_of(root: UiNode, node_id: str) -> str | None:
    """A UI path naming the node, for repair suggestions (spec 5.2).

    It lists the names below the root and adds the node's own attributes as filters.
    """
    chain = chain_to(root, node_id)
    if chain is None or len(chain) < 2:
        return None
    names = [node.name for node in chain[1:]]
    attributes = chain[-1].attributes
    filters = "".join(
        f"[{key}={value}]"
        for key, value in sorted(attributes.items())
        if "]" not in value and "[" not in value
    )
    return "/".join(names) + filters


def outermost_name(root: UiNode, hit_path: tuple[str, ...]) -> str | None:
    """The name of the top-level element in a hit-test path: usually the popup itself."""
    for node_id in hit_path:
        if node_id == root.node_id:
            continue
        node = next((child for child in root.children if child.node_id == node_id), None)
        return node.name if node is not None else None
    return None


def _segment_matches(node: UiNode, segment: UiPathSegment) -> bool:
    if node.name != segment.name:
        return False
    return all(node.attributes.get(key) == value for key, value in segment.attributes)
