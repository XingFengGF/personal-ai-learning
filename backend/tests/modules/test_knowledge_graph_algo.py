"""Unit tests for the deterministic prerequisite-graph algorithms."""

from __future__ import annotations

import pytest

from app.modules.knowledge.graph_algo import (
    CycleDetected,
    dependency_depth,
    detect_cycles,
    learning_path,
    topological_sort,
)

A, B, C, D, E = "A", "B", "C", "D", "E"


def test_linear_chain_orders_prerequisites_first() -> None:
    order = topological_sort([C, B, A], [(A, B), (B, C)])
    assert order == [A, B, C]


def test_diamond_orders_all_prerequisites_before_dependent() -> None:
    edges = [(A, B), (A, C), (B, D), (C, D)]
    order = topological_sort([A, B, C, D], edges)
    assert order.index(A) < order.index(B)
    assert order.index(A) < order.index(C)
    assert order.index(B) < order.index(D)
    assert order.index(C) < order.index(D)
    assert sorted(order) == [A, B, C, D]


def test_same_input_yields_identical_order() -> None:
    edges = [(A, B), (A, C), (B, D), (C, D), (D, E)]
    first = topological_sort([E, D, C, B, A], edges)
    for _ in range(5):
        assert topological_sort([E, D, C, B, A], edges) == first


def test_tie_break_orders_same_layer() -> None:
    edges = [(A, B), (A, C)]
    order = topological_sort([A, B, C], edges, tie_break={B: 2, C: 1})
    assert order == [A, C, B]


def test_self_loop_is_a_cycle() -> None:
    with pytest.raises(CycleDetected) as excinfo:
        topological_sort([A], [(A, A)])
    assert [A] in excinfo.value.cycles


def test_two_node_cycle_is_detected() -> None:
    assert detect_cycles([A, B], [(A, B), (B, A)])
    with pytest.raises(CycleDetected):
        topological_sort([A, B], [(A, B), (B, A)])


def test_three_node_cycle_is_detected() -> None:
    edges = [(A, B), (B, C), (C, A)]
    cycles = detect_cycles([A, B, C], edges)
    assert len(cycles) == 1
    assert set(cycles[0]) == {A, B, C}


def test_dag_has_no_cycles() -> None:
    assert detect_cycles([A, B, C], [(A, B), (B, C)]) == []


def test_dependency_depth_chain() -> None:
    depth = dependency_depth([A, B, C], [(A, B), (B, C)])
    assert depth == {A: 0, B: 1, C: 2}


def test_dependency_depth_diamond() -> None:
    depth = dependency_depth([A, B, C, D], [(A, B), (A, C), (B, D), (C, D)])
    assert depth == {A: 0, B: 1, C: 1, D: 2}


def test_dependency_depth_isolated_node() -> None:
    assert dependency_depth([A], []) == {A: 0}


def test_dependency_depth_rejects_cycle() -> None:
    with pytest.raises(CycleDetected):
        dependency_depth([A, B], [(A, B), (B, A)])


def test_learning_path_includes_target_and_prerequisites_only() -> None:
    edges = [(A, B), (B, C), (A, D)]
    path = learning_path([C], [A, B, C, D], edges)
    assert D not in path
    assert path == [A, B, C]


def test_learning_path_target_without_prerequisites() -> None:
    assert learning_path([A], [A, B], [(A, B)]) == [A]


def test_learning_path_unknown_target_returns_empty() -> None:
    assert learning_path(["missing"], [A, B], [(A, B)]) == []


def test_learning_path_puts_prerequisites_before_target() -> None:
    edges = [(A, B), (B, C), (C, D)]
    path = learning_path([D], [A, B, C, D], edges)
    assert path.index(A) < path.index(B) < path.index(C) < path.index(D)


def test_empty_graph_does_not_crash() -> None:
    assert topological_sort([], []) == []
    assert detect_cycles([], []) == []
    assert dependency_depth([], []) == {}


def test_nodes_only_in_edges_are_included() -> None:
    order = topological_sort([B], [(A, B)])
    assert order == [A, B]
