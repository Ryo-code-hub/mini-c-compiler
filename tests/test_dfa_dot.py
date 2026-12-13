"""DFA 数据结构兼容与 DOT 生成的单元测试（成员 D）。"""

from __future__ import annotations

import json

import pytest

from src.visualizer import Dfa, dfa_to_dot, load_dfa_bundle, normalize_dfa


def test_normalize_simple_states_and_transition_list() -> None:
    dfa = normalize_dfa(
        {
            "states": [0, 1, 2],
            "start": 0,
            "accept": [2],
            "transitions": [
                {"from": 0, "to": 1, "on": "a"},
                {"from": 1, "to": 2, "on": "b"},
            ],
        }
    )
    assert dfa.states == ["0", "1", "2"]
    assert dfa.start == "0"
    assert dfa.accepts == {"2"}
    assert dfa.edges == [("0", "1", ["a"]), ("1", "2", ["b"])]


def test_normalize_nested_transition_dict_merges_edges() -> None:
    dfa = normalize_dfa(
        {
            "states": ["A", "B"],
            "start_state": "A",
            "accept_states": ["B"],
            "transitions": {"A": {"a": "B", "b": "B"}},
        }
    )
    assert dfa.start == "A"
    assert dfa.accepts == {"B"}
    assert dfa.edges == [("A", "B", ["a", "b"])]


def test_normalize_state_dicts_with_members() -> None:
    dfa = normalize_dfa(
        {
            "states": {
                "s0": {"accept": False},
                "s1": {"accept": True, "members": ["s1", "s3"]},
            },
            "start": "s0",
            "transitions": {"s0": {"0": "s1"}},
        }
    )
    assert dfa.accepts == {"s1"}
    assert dfa.members["s1"] == ["s1", "s3"]


def test_normalize_unwraps_dfa_envelope() -> None:
    dfa = normalize_dfa(
        {
            "dfa": {
                "states": ["x", "y"],
                "start": "x",
                "accept": ["y"],
                "transitions": {"x": {"1": "y"}},
            }
        }
    )
    assert dfa.states == ["x", "y"]
    assert dfa.edges == [("x", "y", ["1"])]


def test_normalize_does_not_lose_states_only_in_transitions() -> None:
    dfa = normalize_dfa({"transitions": {"q0": {"a": "q1"}}})
    assert "q0" in dfa.states and "q1" in dfa.states
    assert dfa.start == "q0"  # 未给初态时缺省取第一个状态


def test_dfa_to_dot_marks_start_and_accept_states() -> None:
    dfa = Dfa(
        states=["s0", "s1"],
        start="s0",
        accepts={"s1"},
        edges=[("s0", "s1", ["a"])],
    )
    dot = dfa_to_dot(dfa, "词法 DFA")
    assert "__start [shape=point" in dot
    assert '__start -> "s0"' in dot
    assert 'shape=doublecircle' in dot
    assert '"s0" -> "s1" [label="a"]' in dot
    assert "rankdir=LR" in dot
    assert 'label="词法 DFA"' in dot


def test_dfa_to_dot_highlight_and_members() -> None:
    dfa = Dfa(
        states=["m0"],
        start="m0",
        accepts={"m0"},
        members={"m0": ["d1", "d2"]},
    )
    dot = dfa_to_dot(dfa, highlight={"m0"}, show_members=True)
    assert "#FFE08A" in dot
    assert "d1,d2" in dot

    without_members = dfa_to_dot(dfa, show_members=False)
    assert "d1,d2" not in without_members


def test_dfa_to_dot_escapes_state_names() -> None:
    dfa = Dfa(states=['q"0'], start='q"0', accepts=set(), edges=[])
    dot = dfa_to_dot(dfa)
    assert 'q\\"0' in dot


def test_load_bundle_reads_before_and_after(tmp_path) -> None:
    payload = {
        "dfa": {
            "states": ["A", "B"],
            "start": "A",
            "accept": ["B"],
            "transitions": {"A": {"a": "B"}},
        },
        "min_dfa": {
            "states": ["M0"],
            "start": "M0",
            "accept": ["M0"],
            "transitions": {"M0": {"a": "M0"}},
            "minimized": True,
        },
    }
    path = tmp_path / "dfa.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    bundle = load_dfa_bundle(path)
    assert bundle.before is not None and bundle.before.states == ["A", "B"]
    assert bundle.after is not None and bundle.after.states == ["M0"]
    assert not bundle.is_empty()


def test_load_bundle_single_minimized_dataset(tmp_path) -> None:
    payload = {
        "states": ["x"],
        "start": "x",
        "accept": ["x"],
        "minimized": True,
    }
    path = tmp_path / "dfa.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    bundle = load_dfa_bundle(path)
    assert bundle.before is None
    assert bundle.after is not None


def test_load_bundle_rejects_non_object(tmp_path) -> None:
    path = tmp_path / "dfa.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(TypeError):
        load_dfa_bundle(path)


def test_load_bundle_missing_file(tmp_path) -> None:
    with pytest.raises(FileNotFoundError):
        load_dfa_bundle(tmp_path / "nope.json")
