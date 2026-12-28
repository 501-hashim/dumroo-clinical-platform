"""Small retrieval classifier trained on synthetic question stems only."""
from functools import lru_cache

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.neighbors import KNeighborsClassifier

EXAMPLES = {
    "count": (
        "how many", "count", "total", "number of", "total number of", "count of",
        "what is the number of", "show me the total number of", "give me the number of",
        "tell me how many", "what is the total number of", "what is the count of",
        "give me a count of", "show me how many", "find the number of", "tell me the number of",
    ),
    "percentage": (
        "what percentage of", "what percent of", "what proportion of", "what share of",
        "percentage of", "percent of", "what fraction of", "give me the percentage of",
        "show me the proportion of", "calculate the percentage of", "what is the percentage of",
    ),
    "unsupported": (
        "predict how many", "what will happen to", "who are the", "how should i treat",
        "list all", "show details of", "what about", "which", "why do", "where are",
    ),
}


@lru_cache(maxsize=1)
def model():
    phrases = [phrase for examples in EXAMPLES.values() for phrase in examples]
    labels = [label for label, examples in EXAMPLES.items() for _ in examples]
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), token_pattern=r"(?u)\b\w+\b")
    vectors = vectorizer.fit_transform(phrases)
    classifier = KNeighborsClassifier(n_neighbors=1, metric="cosine").fit(vectors, labels)
    return vectorizer, classifier


def classify_prefix(prefix):
    if not prefix:
        return "count"
    vectorizer, classifier = model()
    if any(token not in vectorizer.vocabulary_ for token in prefix.split()):
        return "unsupported"
    features = vectorizer.transform([prefix])
    distance = classifier.kneighbors(features)[0][0, 0]
    if distance > 0.25:
        return "unsupported"
    intent = classifier.predict(features)[0]
    # A count and a percentage have different disclosure rules. Require agreement.
    ratio = bool(set(prefix.split()) & {"percentage", "percent", "proportion", "share", "fraction"})
    if (intent == "percentage") != ratio:
        return "unsupported"
    return str(intent)
