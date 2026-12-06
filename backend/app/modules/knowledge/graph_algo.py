"""Deterministic graph algorithms over the prerequisite DAG.

Deliberately dependency-free (stdlib only) and side-effect free.

Complexity: all functions are O(V + E) in time and O(V + E) in space.
"""

from __future__ import annotations

from typing import Any, Hashable, Mapping, Sequence

__all__ = [
    "CycleDetected",
    "dependency_depth",
    "detect_cycles",
    "learning_path",
    "topological_sort",
]

Edge = tuple[Hashable, Hashable]

class CycleDetected(Exception):
    """Raised when the prerequisite graph contains at least one cycle.

    Attributes:
        cycles: One entry per offending cycle, each a list of node ids in the
            order the cycle was traversed. A self-loop appears as ``[node]``.
    """

    def __init__(self, cycles: list[list[Hashable]]) -> None:
        self.cycles = cycles
        super().__init__(
            f"prerequisite graph has {len(cycles)} cycle(s): "
            + "; ".join(" -> ".join(str(n) for n in c) for c in cycles[:5])
        )


def _normalize(
    node_ids: Sequence[Hashable],
    edges: Sequence[Edge],
) -> tuple[list[Hashable], dict[Hashable, list[Hashable]], dict[Hashable, int]]:
    """Return ``(ordered_nodes, prereqs_of, input_index)``.

    * Nodes only referenced by ``edges`` are added automatically, so a partial
      ``node_ids`` never silently drops constraints.
    * Duplicate nodes are collapsed keeping the first occurrence; that first
      position is the ultimate tie-break.
    * Self-loops are preserved: they are a real cycle and must be reported.
    """

    index: dict[Hashable, int] = {}
    ordered: list[Hashable] = []

    def _add(node: Hashable) -> None:
        if node not in index:
            index[node] = len(ordered)
            ordered.append(node)

    for node in node_ids:
        _add(node)
    prereqs_of: dict[Hashable, list[Hashable]] = {node: [] for node in ordered}
    for prerequisite, dependent in edges:
        _add(prerequisite)
        _add(dependent)
        prereqs_of.setdefault(prerequisite, [])
        bucket = prereqs_of.setdefault(dependent, [])
        if prerequisite not in bucket:
            bucket.append(prerequisite)
    return ordered, prereqs_of, index


def _sort_key(
    node: Hashable,
    index: dict[Hashable, int],
    tie_break: Mapping[Hashable, Any] | None,
) -> tuple[int, Any, int]:
    """Sort key: explicit tie-break values first, then value, then input order."""

    if tie_break is not None and node in tie_break:
        return (0, tie_break[node], index[node])
    return (1, 0, index[node])


def _strongly_connected(
    nodes: Sequence[Hashable],
    successors: dict[Hashable, list[Hashable]],
) -> list[list[Hashable]]:
    """Tarjan SCC, iterative so a deep graph cannot blow the Python stack."""

    counter = 0
    index_of: dict[Hashable, int] = {}
    low_of: dict[Hashable, int] = {}
    on_stack: set[Hashable] = set()
    stack: list[Hashable] = []
    result: list[list[Hashable]] = []

    for root in nodes:
        if root in index_of:
            continue
        work: list[tuple[Hashable, int]] = [(root, 0)]
        while work:
            node, position = work[-1]
            if position == 0:
                index_of[node] = counter
                low_of[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            recursed = False
            children = successors.get(node, ())
            for offset in range(position, len(children)):
                child = children[offset]
                if child not in index_of:
                    work[-1] = (node, offset + 1)
                    work.append((child, 0))
                    recursed = True
                    break
                if child in on_stack:
                    low_of[node] = min(low_of[node], index_of[child])
            if recursed:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low_of[parent] = min(low_of[parent], low_of[node])
            if low_of[node] == index_of[node]:
                component: list[Hashable] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                component.reverse()
                if len(component) > 1:
                    result.append(component)
    return result


def detect_cycles(
    node_ids: Sequence[Hashable],
    edges: Sequence[Edge],
) -> list[list[Hashable]]:
    """Return every cycle in the graph as a list of node sequences.

    A cycle is any strongly connected component with more than one node, plus
    every self-loop. An empty list means the graph is a DAG and teachable.

    Complexity: O(V + E) time and space (Tarjan, iterative).
    """

    nodes, _, index = _normalize(node_ids, edges)
    successors: dict[Hashable, list[Hashable]] = {node: [] for node in nodes}
    for prerequisite, dependent in edges:
        successors[prerequisite].append(dependent)
    cycles = _strongly_connected(nodes, successors)
    for prerequisite, dependent in edges:
        if prerequisite == dependent:
            cycles.append([prerequisite])
    cycles.sort(key=lambda cycle: min(index[node] for node in cycle))
    return cycles


def topological_sort(
    node_ids: Sequence[Hashable],
    edges: Sequence[Edge],
    *,
    tie_break: Mapping[Hashable, Any] | None = None,
) -> list[Hashable]:
    """Order nodes so every prerequisite comes before its dependents.

    Uses Kahn's algorithm. Nodes whose prerequisites are all satisfied become
    ready together; among those, ``tie_break`` values ascending win, then the
    caller's input order. The result is a pure function of the arguments: the
    same graph always yields the same teaching order.

    Args:
        node_ids: Nodes to order. Nodes only referenced by ``edges`` are added
            automatically; duplicates keep their first position.
        edges: ``(prerequisite, dependent)`` pairs.
        tie_break: Optional sort weight per node (for example a textbook
            chapter number or :func:`dependency_depth`). Lower wins.

    Returns:
        Every node exactly once, prerequisites first.

    Raises:
        CycleDetected: The graph is not a DAG.

    Complexity: O(V + E) time with O(V + E) extra space.
    """

    nodes, prereqs_of, index = _normalize(node_ids, edges)
    remaining = {node: len(prereqs_of[node]) for node in nodes}
    dependents: dict[Hashable, list[Hashable]] = {node: [] for node in nodes}
    for dependent, prereqs in prereqs_of.items():
        for prerequisite in prereqs:
            dependents[prerequisite].append(dependent)

    ready = [node for node in nodes if remaining[node] == 0]
    ready.sort(key=lambda node: _sort_key(node, index, tie_break))
    ordered: list[Hashable] = []
    while ready:
        node = ready.pop(0)
        ordered.append(node)
        unlocked: list[Hashable] = []
        for dependent in dependents[node]:
            remaining[dependent] -= 1
            if remaining[dependent] == 0:
                unlocked.append(dependent)
        if unlocked:
            ready.extend(unlocked)
            ready.sort(key=lambda item: _sort_key(item, index, tie_break))

    if len(ordered) != len(nodes):
        raise CycleDetected(detect_cycles(nodes, edges))
    return ordered


def dependency_depth(
    node_ids: Sequence[Hashable],
    edges: Sequence[Edge],
) -> dict[Hashable, int]:
    """Return how deep each node sits in the prerequisite chain.

    A node with no prerequisites has depth 0; otherwise its depth is
    ``max(depth of its prerequisites) + 1``. Useful as a ``tie_break`` so that
    foundations are taught before advanced material.

    Raises:
        CycleDetected: The graph is not a DAG.

    Complexity: O(V + E) time and O(V) space.
    """

    nodes, prereqs_of, _ = _normalize(node_ids, edges)
    order = topological_sort(nodes, edges)
    depth: dict[Hashable, int] = {}
    for node in order:
        prereqs = prereqs_of[node]
        depth[node] = 0 if not prereqs else max(depth[i] for i in prereqs) + 1
    return depth


def learning_path(
    target_ids: Sequence[Hashable],
    node_ids: Sequence[Hashable],
    edges: Sequence[Edge],
    *,
    tie_break: Mapping[Hashable, Any] | None = None,
) -> list[Hashable]:
    """Return the from-scratch study sequence that reaches ``target_ids``.

    The result is the transitive prerequisite closure of the targets (targets
    included, unrelated nodes excluded) in topological order, so every entry
    only depends on entries before it. This is the "start from zero on any
    topic" primitive: give it the goal concept and it returns what to learn
    first.

    Args:
        target_ids: The goal nodes. Unknown ids are ignored rather than
            invented, so a stale target cannot fabricate a curriculum.
        node_ids: The full candidate node set.
        edges: ``(prerequisite, dependent)`` pairs.
        tie_break: Optional ordering weight, see :func:`topological_sort`.

    Returns:
        Prerequisites-first list of node ids. Empty when no target is known.

    Raises:
        CycleDetected: The reachable sub-graph contains a cycle.

    Complexity: O(V + E).
    """

    nodes, prereqs_of, _ = _normalize(node_ids, edges)
    known = set(nodes)
    targets = [node for node in dict.fromkeys(target_ids) if node in known]
    if not targets:
        return []

    wanted: set[Hashable] = set()
    stack = list(targets)
    while stack:
        node = stack.pop()
        if node in wanted:
            continue
        wanted.add(node)
        stack.extend(prereqs_of.get(node, ()))

    sub_edges = [
        (prerequisite, dependent)
        for dependent in wanted
        for prerequisite in prereqs_of.get(dependent, ())
    ]
    return topological_sort(
        sorted(wanted, key=repr), sub_edges, tie_break=tie_break
    )
