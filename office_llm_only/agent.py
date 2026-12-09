from office.agent import build_agent as build_office


def build_agent():
    return build_office(llm_only=True)


root_agent = build_agent()
