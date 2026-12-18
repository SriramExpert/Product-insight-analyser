from typing import TypedDict


class ResearchState(TypedDict, total=False):
    run_id: str
    brief: dict
    plan: dict | None
    doc_ids: list[int]
    findings: list[dict]
    verified: list[dict]
    loops: int
    budget: dict
    warnings: list[str]
    report: dict | None
    next_node: str
    halted: bool
    demand_signals: list[dict]
    fixture: bool
