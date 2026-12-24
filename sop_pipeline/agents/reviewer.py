from ..models import Review

def review(provider, context):
    return Review.model_validate(provider.decide("review", context, Review))
