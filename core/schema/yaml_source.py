"""Turn YAML text into plain data and remember where every value came from (ADR-0007).

Only plain YAML 1.2 data is accepted: mappings with string keys, sequences and the
standard scalars. Anchors, aliases, tags and multiple documents are rejected so that a
definition means exactly what a QA engineer reads in it.
"""

from __future__ import annotations

from dataclasses import dataclass

from ruamel.yaml import YAML
from ruamel.yaml.error import MarkedYAMLError, StreamMark, YAMLError
from ruamel.yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from core.i18n import Msg, t
from core.schema.issues import (
    ROOT_POSITION,
    DefinitionError,
    DefinitionIssue,
    Location,
    Position,
    issue_at,
)

type YamlValue = dict[str, YamlValue] | list[YamlValue] | str | int | float | bool | None
type YamlMapping = dict[str, YamlValue]

_CORE_TAG = "tag:yaml.org,2002:"
_MAP = _CORE_TAG + "map"
_SEQ = _CORE_TAG + "seq"
_STR = _CORE_TAG + "str"
_TIMESTAMP = _CORE_TAG + "timestamp"  # kept as text; the consumer decides how to parse it
_CONSTRUCTED = frozenset(_CORE_TAG + name for name in ("int", "float", "bool", "null"))


@dataclass(frozen=True)
class YamlDocument:
    """Parsed data plus the source position of every value and mapping key."""

    data: YamlValue
    positions: dict[Location, Position]
    key_positions: dict[Location, Position]

    def position_of(self, location: Location, *, prefer_key: bool = False) -> Position:
        """Return the closest known position for ``location``, walking up towards the root."""
        if prefer_key and location in self.key_positions:
            return self.key_positions[location]
        for end in range(len(location), 0, -1):
            known = self.positions.get(location[:end])
            if known is not None:
                return known
        return ROOT_POSITION


def parse_yaml(text: str, source: str) -> YamlDocument:
    """Parse one YAML document. Raises DefinitionError listing every problem found."""
    yaml = YAML(typ="safe", pure=True)
    try:
        roots = [root for root in yaml.compose_all(text) if root is not None]
    except MarkedYAMLError as error:
        mark = error.problem_mark or error.context_mark
        position = _position(mark) if mark is not None else ROOT_POSITION
        detail = error.problem or str(error)
        raise _single(source, position, t(Msg.YAML_SYNTAX, detail=detail)) from None
    except YAMLError as error:
        raise _single(source, ROOT_POSITION, t(Msg.YAML_SYNTAX, detail=str(error))) from None
    if not roots:
        raise _single(source, ROOT_POSITION, t(Msg.YAML_EMPTY))
    if len(roots) > 1:
        raise _single(source, _position(roots[1].start_mark), t(Msg.YAML_MULTIPLE_DOCUMENTS))

    converter = _Converter(yaml, source)
    data = converter.convert(roots[0], ())
    if converter.issues:
        raise DefinitionError(converter.issues)
    return YamlDocument(data, converter.positions, converter.key_positions)


def position_in(text: str, source: str, location: Location) -> Position:
    """The position of ``location`` in an already valid document, for cross-file issues."""
    return parse_yaml(text, source).position_of(location, prefer_key=True)


def _position(mark: StreamMark) -> Position:
    return Position(mark.line + 1, mark.column + 1)


def _single(source: str, position: Position, message: str) -> DefinitionError:
    return DefinitionError([issue_at(source, position, (), message)])


def _display_tag(tag: str) -> str:
    return "!!" + tag.removeprefix(_CORE_TAG) if tag.startswith(_CORE_TAG) else tag


class _Converter:
    def __init__(self, yaml: YAML, source: str) -> None:
        self._yaml = yaml
        self._source = source
        self._visited: set[int] = set()
        self.issues: list[DefinitionIssue] = []
        self.positions: dict[Location, Position] = {}
        self.key_positions: dict[Location, Position] = {}

    def convert(self, node: Node, location: Location) -> YamlValue:
        if id(node) in self._visited:
            return None  # an alias of a node already seen; its anchor is reported
        self._visited.add(id(node))
        if node.anchor:
            self._report(_position(node.start_mark), location, t(Msg.YAML_ANCHOR))
        if isinstance(node, MappingNode) and node.tag == _MAP:
            return self._mapping(node, location)
        if isinstance(node, SequenceNode) and node.tag == _SEQ:
            return self._sequence(node, location)
        if isinstance(node, ScalarNode) and node.tag in _CONSTRUCTED | {_STR, _TIMESTAMP}:
            return self._scalar(node)
        message = t(Msg.YAML_TAG, tag=_display_tag(str(node.tag)))
        self._report(_position(node.start_mark), location, message)
        return None

    def _mapping(self, node: MappingNode, location: Location) -> YamlMapping:
        result: YamlMapping = {}
        first_lines: dict[str, int] = {}
        for key_node, value_node in node.value:
            key_position = _position(key_node.start_mark)
            if not (isinstance(key_node, ScalarNode) and key_node.tag == _STR):
                self._report(key_position, location, t(Msg.YAML_KEY_NOT_STRING))
                continue
            key = str(key_node.value)
            child = (*location, key)
            if key in first_lines:
                message = t(Msg.YAML_DUPLICATE_KEY, key=key, first_line=first_lines[key])
                self._report(key_position, child, message)
                continue
            first_lines[key] = key_position.line
            self.key_positions[child] = key_position
            # Point at scalar values themselves, and at the key of nested blocks.
            is_scalar = isinstance(value_node, ScalarNode)
            self.positions[child] = _position(value_node.start_mark) if is_scalar else key_position
            result[key] = self.convert(value_node, child)
        return result

    def _sequence(self, node: SequenceNode, location: Location) -> list[YamlValue]:
        items: list[YamlValue] = []
        for index, item in enumerate(node.value):
            child = (*location, index)
            self.positions[child] = _position(item.start_mark)
            items.append(self.convert(item, child))
        return items

    def _scalar(self, node: ScalarNode) -> YamlValue:
        if node.tag in (_STR, _TIMESTAMP):
            return str(node.value)
        value = self._yaml.constructor.construct_object(node, deep=True)
        if value is None or isinstance(value, bool | int | float):
            return value
        raise TypeError(f"unexpected {type(value).__name__} for tag {node.tag}")

    def _report(self, position: Position, location: Location, message: str) -> None:
        self.issues.append(issue_at(self._source, position, location, message))
