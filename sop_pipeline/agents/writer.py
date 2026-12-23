from ..models import Draft

def draft(provider, context):
    decision = Draft.model_validate(provider.decide("draft", context, Draft))
    selected = next((passage for passage in context["matches"] if passage["id"] == decision.citation), None)
    return {
        "citation": decision.citation,
        "procedure": selected["procedure"] if selected else None,
        "claim": selected["excerpt"] if selected else None,
    }
