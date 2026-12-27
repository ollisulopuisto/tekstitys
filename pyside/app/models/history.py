"""Uncapped, branch-preserving project history for one application session."""

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Node:
    value: dict[str, Any]
    parent: int | None = None
    children: list[int] = field(default_factory=list)
    preferred: int | None = None


class History:
    def __init__(self, value: dict[str, Any]):
        self.nodes = [Node(deepcopy(value))]
        self.current = 0

    @staticmethod
    def _kept(value: dict[str, Any], before: dict[str, Any]) -> dict[str, Any]:
        """A copy of `value` that shares with `before` each caption that is the
        same in both, wherever it is now. A step then takes the memory of what it
        changed, not of the whole project. Nodes are never changed in place."""
        same: dict[Any, list] = {}
        for segment in before.get("segments", ()):
            same.setdefault(segment.get("text"), []).append(segment)
        kept = {k: deepcopy(v) for k, v in value.items() if k != "segments"}
        if "segments" in value:
            kept["segments"] = [
                next((s for s in same.get(new.get("text"), ()) if s == new), None)
                or deepcopy(new)
                for new in value["segments"]
            ]
        return kept

    def record(self, value: dict[str, Any]) -> None:
        if value == self.nodes[self.current].value:
            return
        parent = self.current
        self.current = len(self.nodes)
        self.nodes.append(Node(self._kept(value, self.nodes[parent].value), parent))
        self.nodes[parent].children.append(self.current)
        self.nodes[parent].preferred = self.current

    def settle(self, value: dict[str, Any]) -> None:
        """Make `value` the present step: the app has found out more about what was
        opened, and the person has done nothing that could be undone."""
        node = self.nodes[self.current]
        if not node.children:
            node.value = self._kept(value, node.value)

    def select(self, index: int) -> dict[str, Any]:
        if not 0 <= index < len(self.nodes):
            raise ValueError("unknown history node")
        child = index
        parent = self.nodes[child].parent
        while parent is not None:
            self.nodes[parent].preferred = child
            child, parent = parent, self.nodes[parent].parent
        self.current = index
        return deepcopy(self.nodes[index].value)

    def undo(self) -> dict[str, Any] | None:
        parent = self.nodes[self.current].parent
        return self.select(parent) if parent is not None else None

    def redo(self) -> dict[str, Any] | None:
        child = self.nodes[self.current].preferred
        return self.select(child) if child is not None else None

    def tips(self) -> list[int]:
        return [i for i, node in enumerate(self.nodes) if not node.children]
