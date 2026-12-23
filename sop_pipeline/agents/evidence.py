from ..models import Query
from ..retrieval import tokens


def choose_query(provider, context):
    proposed = Query.model_validate(provider.decide("evidence", context, Query)).query
    question = context["scenario"]["question"]
    proposed_terms = tokens(proposed)
    if not proposed_terms:
        return question
    prior_queries = context.get("history", [])
    if any(tokens(attempt["query"]) == proposed_terms for attempt in prior_queries):
        if tokens(question) - proposed_terms:
            return f"{proposed} {question}"
    return proposed
