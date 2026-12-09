from jobs.agent import build_agent as build_jobs


def build_agent(source="fixture", *, limit=10, seen_ids=None):
    return build_jobs(source, limit=limit, seen_ids=seen_ids, llm_only=True)


root_agent = build_agent()
