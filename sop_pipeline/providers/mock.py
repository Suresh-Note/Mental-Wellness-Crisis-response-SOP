class MockProvider:
    """Make repeatable decisions using the fixture for the active section."""

    def __init__(self, fixtures):
        self.fixtures = fixtures

    def decide(self, role, context, schema):
        section = context["section"]
        fixture = self.fixtures.get(section)
        if fixture is None:
            raise ValueError(f"No mock decisions configured for section {section!r}")
        if role == "evidence":
            queries = fixture["queries"]
            return {"query": queries[min(len(context["history"]), len(queries) - 1)]}

        matches = {passage["id"] for passage in context["matches"]}
        citation = fixture["citation"]
        if role == "draft":
            candidate = citation if citation in matches else fixture.get("related_citation")
            return {"citation": candidate if candidate in matches else None}

        supported = context["citation"] == citation and citation in matches
        reason = fixture["supported_reason"] if supported else fixture["rejected_reason"]
        return {"supported": supported, "reason": reason}
