"""Controlled agent workflow.

Uses LangGraph's StateGraph when it can be imported; otherwise runs the identical node list
sequentially. Nodes are plain functions over a shared state dict and only call approved tools
(connectors, deterministic models, optional LLM narrative) - no free-form agent loops.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, TypedDict

log = logging.getLogger("graph")


class AnalysisState(TypedDict, total=False):
    query: str
    user_id: str
    options: dict
    overrides: dict
    identity: Any
    ds: dict
    commentary: Any
    diag: dict
    forecast: dict
    valuation: dict
    multiples: dict
    sentiment: dict
    business_quality: dict
    management_quality: dict
    risk: dict
    lenses: dict
    factor_scores: dict
    committee: dict
    trace: list


def run(nodes: list[tuple[str, Callable[[dict], dict]]], state: dict) -> tuple[dict, str]:
    try:
        from langgraph.graph import END, START, StateGraph

        sg = StateGraph(AnalysisState)
        for name, fn in nodes:
            sg.add_node(name, fn)
        sg.add_edge(START, nodes[0][0])
        for (a, _), (b, _) in zip(nodes, nodes[1:]):
            sg.add_edge(a, b)
        sg.add_edge(nodes[-1][0], END)
        app = sg.compile()
        return dict(app.invoke(state)), "langgraph"
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001 - surface node errors as-is
        if exc.__class__.__module__.startswith("langgraph"):
            log.warning("LangGraph failed (%s); using sequential runner", exc)
        else:
            raise
    for name, fn in nodes:
        state.update(fn(state) or {})
    return state, "sequential"
