from complaints.agent import build_agent as build_complaints


def build_agent():
    return build_complaints(llm_only=True)


root_agent = build_agent()
