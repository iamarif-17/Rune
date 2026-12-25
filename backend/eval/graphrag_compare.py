"""Compare flat FAISS retrieval (what Rune does now) with a small graph-expanded
retriever on a toy labelled corpus of fictional facts.

    python -m eval.graphrag_compare            # MiniLM, as in Rune
    python -m eval.graphrag_compare --tfidf    # offline smoke test

Entities are capitalised phrases, which is enough for this toy corpus. For real
findings, replace entities() with LLM extraction.
"""
import argparse
import re

import faiss
import numpy as np

DOCS = [
    "Nimbus Labs was founded by Tara Venn.",
    "Tara Venn previously worked at Orchid Systems.",
    "Orchid Systems is headquartered in Pune.",
    "Nimbus Labs builds a product called Skylark.",
    "Skylark runs on the Cobalt database.",
    "Cobalt is maintained by the Ferrous Foundation.",
    "The Ferrous Foundation is chaired by Ivo Maren.",
    "Quartz Robotics acquired Bluefin Analytics.",
    "Bluefin Analytics created the Heron model.",
    "Heron is used by Marigold Health.",
    "Marigold Health is based in Kochi.",
    "Quartz Robotics is led by Dana Okoro.",
    "Lumen Foods sells packaged snacks in Delhi.",
    "Vertex Transit operates buses in Jaipur.",
]

# (question, indices of every document needed to answer it)
QUESTIONS = [
    ("Where did the founder of Nimbus Labs work before?", {0, 1}),
    ("In which city is the former employer of Tara Venn?", {1, 2}),
    ("Which database does the product of Nimbus Labs run on?", {3, 4}),
    ("Who maintains the database that Skylark runs on?", {4, 5}),
    ("Who chairs the group that maintains Cobalt?", {5, 6}),
    ("Who uses the model made by the company Quartz Robotics acquired?", {7, 8, 9}),
    ("In which city is the organisation that uses Heron?", {9, 10}),
    ("Who leads the company that acquired Bluefin Analytics?", {7, 11}),
    ("What does Lumen Foods sell?", {12}),
    ("Where does Vertex Transit operate?", {13}),
]

STOP = {"The", "Who", "Where", "What", "Which", "In"}


def entities(text):
    found = re.findall(r"(?:[A-Z][a-z]+)(?: [A-Z][a-z]+)*", text)
    cleaned = (" ".join(w for w in f.split() if w not in STOP) for f in found)
    return {c for c in cleaned if c}


def embed(texts, queries, tfidf):
    if tfidf:
        from sklearn.feature_extraction.text import TfidfVectorizer
        v = TfidfVectorizer().fit(texts)
        a, b = v.transform(texts).toarray(), v.transform(queries).toarray()
    else:
        from sentence_transformers import SentenceTransformer
        m = SentenceTransformer("all-MiniLM-L6-v2")
        a, b = m.encode(texts), m.encode(queries)
    return a.astype("float32"), b.astype("float32")


def vector_rank(doc_vecs, q_vec):
    index = faiss.IndexFlatL2(doc_vecs.shape[1])
    index.add(doc_vecs)
    return list(index.search(q_vec[None], len(doc_vecs))[1][0])


def graph_rank(ranked, question, doc_ents, k):
    """Start from entities in the question, then follow shared entities."""
    chosen, frontier = [], entities(question)
    if not frontier:
        frontier = doc_ents[ranked[0]]
    while len(chosen) < k:
        linked = [i for i in ranked if i not in chosen and doc_ents[i] & frontier]
        if not linked:
            break
        chosen.append(linked[0])
        frontier |= doc_ents[linked[0]]
    return (chosen + [i for i in ranked if i not in chosen])[:k]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tfidf", action="store_true")
    p.add_argument("-k", type=int, default=3)
    args = p.parse_args()

    doc_vecs, q_vecs = embed(DOCS, [q for q, _ in QUESTIONS], args.tfidf)
    doc_ents = [entities(d) for d in DOCS]
    totals = {"flat": [0.0, 0], "graph": [0.0, 0]}

    for (question, gold), q_vec in zip(QUESTIONS, q_vecs):
        ranked = vector_rank(doc_vecs, q_vec)
        results = {"flat": ranked[:args.k],
                   "graph": graph_rank(ranked, question, doc_ents, args.k)}
        for name, got in results.items():
            hit = len(gold & set(got))
            totals[name][0] += hit / len(gold)
            totals[name][1] += hit == len(gold)

    n = len(QUESTIONS)
    for name, (recall, full) in totals.items():
        print(f"{name:5}  recall@{args.k}: {recall / n:.2f}   all evidence found: {full}/{n}")


if __name__ == "__main__":
    main()
