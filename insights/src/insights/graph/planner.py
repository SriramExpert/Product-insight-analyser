from insights.core.models import Plan


def plan_node(state, runtime):
    plan = runtime.llm.generate("plan", {"brief": state["brief"]}, Plan, tier="lite")
    # Region always participates even if the planner omitted it.
    region = runtime.brief.target_region
    plan.search_queries = [
        q if region.lower() in q.lower() else f"{q} {region}" for q in plan.search_queries
    ]
    return {"plan": plan.model_dump(), "next_node": "research"}
