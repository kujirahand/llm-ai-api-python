"""Find the text closest in meaning to a query with embed().

Usage: python examples/embeddings.py PROVIDER:EMBEDDING_MODEL
For example: python examples/embeddings.py openai:text-embedding-3-small
"""

import math

from _common import get_model_spec

from llm_ai_api import llm


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.hypot(*a) * math.hypot(*b))


texts = ["A puppy is playing in the park.", "The stock market fell today.", "How to bake bread"]
query = "a cute dog"

with llm(get_model_spec()) as m:
    query_vector, *vectors = m.embed([query] + texts).embeddings

for score, text in sorted(((cosine(query_vector, v), t) for v, t in zip(vectors, texts)), reverse=True):
    print("%.3f  %s" % (score, text))
