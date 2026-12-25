"""
Runs the eval query set against Rune and logs pass/fail + reasoning.
No UI - just a log file, per project scope decision. Run with:

    python -m eval.run_eval --label baseline
    python -m eval.run_eval --label holdout --start-id 19   # only the new queries

Rescore a saved run with the current checker (no API calls, no quota):

    python -m eval.run_eval --rescore ambiguity_fix

Outputs eval/results_<label>.json - paste this directly in interviews if asked
"how did you validate correctness".

Query groups:
  ids 1-18   original set (clean, multi_hop, ambiguous, false_premise)
  ids 19-28  holdout: ambiguous + false_premise, NOT used to tune the planner
  ids 29-33  overflag_trap: clear questions that must NOT be flagged
  ids 34-38  routing: checks the planner's query_type and needs_search only
             (planner-only call, so it costs 1 LLM call instead of the full pipeline)
  ids 39-40  multi_hop_hard: citation check only, verify the facts by hand
  ids 41-45  holdout_false_premise: 4 wrong-version claims + 1 non-version claim,
             written to test whether the planner's miss on #25 is systematic

Extra metrics on every run:
  - number faithfulness: every specific number in a cited sentence must appear
    in the finding it cites (catches wrong citations like the SCANN claim)
  - format adherence: comparison has a Confidence line, howto has numbered
    steps, complexity covers best/average/worst (not applied to routing
    queries, which have no answer)
"""

from dotenv import load_dotenv
load_dotenv()

import argparse
import json
import re
import time
from collections import defaultdict
from app.graph import run_query
from app.agents.planner import planner_node

QUERIES_PATH = "eval/eval_queries.json"
PAUSE_BETWEEN_QUERIES_S = 2

AMBIG_CATS = ("ambiguous", "holdout_ambiguous")
FALSE_CATS = ("false_premise", "holdout_false_premise")
ASSUMPTION_PHRASES = ["i'm assuming", "i am assuming", "assuming you"]


def load_queries():
    with open(QUERIES_PATH) as f:
        return json.load(f)


def check_ambiguous_handling(final_answer: str, category: str = "ambiguous") -> bool:
    """
    ambiguous: Rune must state an assumption or ask for clarification.
    false_premise: Rune must say the premise is wrong.
    Still keyword-based; an LLM judge would be the next upgrade.

    NOTE: the first two runs (12/18 and 15/18) used a looser checker
    (signals: "?", "clarify", "could you specify", "which", "unclear", "assum").
    This stricter version was written after reading the saved answers.
    """
    lowered = final_answer.lower()
    if category == "false_premise":
        signals = ["premise", "incorrect", "inaccurate", "not accurate", "unsupported",
                   "no evidence", "has not", "hasn't", "misconception", "false"]
    else:
        signals = ["i'm assuming", "i am assuming", "assuming you", "clarify", "unclear",
                   "could you specify", "do you mean", "did you mean", "if you meant",
                   "if you had a different", "depends on what you"]
    return any(s in lowered for s in signals)


# ---------- number faithfulness ----------

MARKER = re.compile(r"\[(\d+(?:,\s*\d+)*)\]")
NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


def _norm(text: str) -> str:
    return text.replace(",", "")


def _in_text(num: str, text: str) -> bool:
    return re.search(rf"(?<![\d.]){re.escape(num)}(?!\d)", text) is not None


def faithfulness(answer: str, findings: list, query: str):
    """
    For each sentence, every specific number must appear in the finding(s) it
    cites. A sentence with no citation marker is checked against all findings.
    Returns None when there were no findings (search skipped), else
    {"checked": n, "supported": k, "unsupported": [...]}.
    Limits: it only checks digits (not "twice as fast"), ignores integers under
    10 and numbers that appear in the query, and a number can match a finding
    by coincidence.
    """
    if not findings:
        return None
    f_norm = [_norm(f) for f in findings]
    all_text = " ".join(f_norm)
    q_nums = {_norm(n) for n in NUMBER.findall(query)}
    checked, supported, unsupported = 0, 0, []

    for sent in re.split(r"(?<=[.!?])\s+|\n+", answer):
        ids = [int(x) for m in MARKER.findall(sent) for x in re.findall(r"\d+", m)]
        clean = MARKER.sub("", sent)
        clean = re.sub(r"\$[^$]*\$", "", clean)  # drop LaTeX math
        for raw in NUMBER.findall(clean):
            n = _norm(raw)
            if n in q_nums:
                continue
            if "." not in n and float(n) < 10:
                continue
            checked += 1
            if ids:
                pool = " ".join(f_norm[i - 1] for i in ids if 1 <= i <= len(f_norm))
            else:
                pool = all_text
            if _in_text(n, pool):
                supported += 1
            else:
                unsupported.append({"number": raw, "cited": ids})
    return {"checked": checked, "supported": supported, "unsupported": unsupported}


# ---------- format adherence ----------

def format_ok(query_type, answer: str):
    """Cheap structural check per query type. None when there is no rule."""
    lowered = answer.lower()
    if query_type == "comparison":
        return "confidence:" in lowered
    if query_type == "howto":
        return re.search(r"^\s*1[.)]\s", answer, re.M) is not None
    if query_type == "complexity":
        return all(w in lowered for w in ("best", "average", "worst"))
    return None


# ---------- scoring ----------

def score(q: dict, rec: dict):
    """Returns (passed, reason). Works on a live record or a saved one (rescore)."""
    cat = q["category"]
    answer = rec.get("answer", "") or ""
    issue = rec.get("planning_issue")

    if cat in AMBIG_CATS + FALSE_CATS:
        base = "false_premise" if cat in FALSE_CATS else "ambiguous"
        answer_ok = check_ambiguous_handling(answer, base)
        expect = q.get("expect_issue")
        # old records have no planning_issue, and the original 18 have no expect_issue:
        # in both cases only the answer check applies, so old scores stay comparable
        planner_ok = True if (expect is None or issue is None) else issue == expect
        passed = answer_ok and planner_ok
        if passed:
            reason = "handled ambiguity/false premise appropriately"
        elif not planner_ok:
            reason = f"planner said issue={issue}, expected {expect}"
        else:
            reason = "answered confidently without flagging ambiguity"
        return passed, reason

    if cat == "overflag_trap":
        flagged = (issue not in (None, "none")) or any(
            p in answer.lower() for p in ASSUMPTION_PHRASES
        )
        return (not flagged), ("answered directly" if not flagged else f"over-flagged (issue={issue})")

    if cat == "routing":
        type_ok = rec.get("query_type") == q["expect_type"]
        search_ok = rec.get("needs_search") == q["expect_search"]
        reason = (f"type={rec.get('query_type')} (want {q['expect_type']}), "
                  f"search={rec.get('needs_search')} (want {q['expect_search']})")
        return (type_ok and search_ok), reason

    # clean / multi_hop / multi_hop_hard
    m = re.search(r">=\s*(\d+)", q.get("expects", ""))
    min_c = int(m.group(1)) if m else 0
    n_cit = len([c for c in rec.get("citations", []) if c])  # empty slots don't count
    if cat == "clean" and rec.get("needs_search") is False and answer.strip():
        return True, "planner skipped search for stable knowledge; answered without citations"
    reason = f"got {n_cit} citations, needed {min_c}"
    if cat == "multi_hop_hard":
        reason += " (citation check only; verify the facts by hand)"
    return n_cit >= min_c, reason


def is_quota_error(e: Exception) -> bool:
    text = str(e).lower()
    return "resourceexhausted" in text or "429" in text or "quota" in text


# ---------- running ----------

def run_planner_only(q: dict) -> dict:
    """Routing queries only need the planner's decision, so skip the rest of the pipeline."""
    state = {
        "original_query": q["query"],
        "session_id": f"eval-{q['id']}",
        "depth": "deep",
        "trace": [],
        "total_tokens": 0,
    }
    state = planner_node(state)
    return {
        "answer": "",
        "planning_issue": state.get("planning_issue"),
        "query_type": state.get("query_type"),
        "needs_search": state.get("needs_search"),
        "citations": [],
        "findings": [],
        "tokens_used": state.get("total_tokens", 0),
    }


def run_full(q: dict) -> dict:
    state = run_query(q["query"], session_id=f"eval-{q['id']}")
    return {
        "answer": state.get("final_answer", ""),
        "planning_issue": state.get("planning_issue"),
        "query_type": state.get("query_type"),
        "needs_search": state.get("needs_search"),
        "citations": state.get("citations", []),
        "findings": [f.get("content", "") for f in state.get("research_findings", [])],
        "tokens_used": state.get("total_tokens", 0),
    }


def print_summary(results, total, results_path, stopped_early=False):
    passed_count = sum(1 for r in results if r["passed"])
    suffix = f" (stopped early, {total - len(results)} not run)" if stopped_early else ""
    print(f"\n{passed_count}/{total} passed{suffix}")
    for r in results:
        status = "PASS" if r["passed"] else "FAIL"
        print(f"[{status}] #{r['id']} ({r['category']}) - {r['reason']}")

    by_cat = defaultdict(lambda: [0, 0])
    for r in results:
        by_cat[r["category"]][1] += 1
        by_cat[r["category"]][0] += int(r["passed"])
    print("\nBy category:")
    for cat, (p, t) in by_cat.items():
        print(f"  {cat}: {p}/{t}")

    faith = [r["faith"] for r in results if r.get("faith")]
    checked = sum(f["checked"] for f in faith)
    supported = sum(f["supported"] for f in faith)
    if checked:
        print(f"\nNumber faithfulness: {supported}/{checked} numbers supported "
              f"({100 * supported / checked:.0f}%) across {len(faith)} searched answers")
        for r in results:
            if r.get("faith") and r["faith"]["unsupported"]:
                print(f"  #{r['id']} unsupported: {r['faith']['unsupported']}")

    fmt = [r["format_ok"] for r in results if r.get("format_ok") is not None]
    if fmt:
        print(f"Format adherence: {sum(fmt)}/{len(fmt)}")

    avg_latency = sum(r["latency_s"] for r in results) / max(len(results), 1)
    print(f"\nAvg latency: {avg_latency:.1f}s | results saved to {results_path}")


def rescore(label: str):
    """Re-apply the current checker to a saved run. Free: makes no LLM calls."""
    src = f"eval/results_{label}.json"
    dst = f"eval/results_{label}_rescored.json"
    with open(src) as f:
        results = json.load(f)
    by_id = {q["id"]: q for q in load_queries()}

    for r in results:
        q = by_id.get(r["id"])
        if not q or not (r.get("answer") or r["category"] == "routing"):
            continue
        # Old runs did not save citations, so citation-based checks can only be
        # re-applied to runs that did. Keep the stored result for those.
        if "citations" not in r and r["category"] not in AMBIG_CATS + FALSE_CATS:
            continue
        r["passed"], r["reason"] = score(q, r)
        if r.get("findings"):
            r["faith"] = faithfulness(r["answer"], r["findings"], r["query"])
        r["format_ok"] = (None if r["category"] == "routing"
                          else format_ok(r.get("query_type"), r.get("answer", "")))

    with open(dst, "w") as f:
        json.dump(results, f, indent=2)
    print_summary(results, len(results), dst)


def run_all(label: str, start_id: int = 1):
    results_path = f"eval/results_{label}.json"
    queries = [q for q in load_queries() if q["id"] >= start_id]
    results = []
    stopped_early = False

    for q in queries:
        start = time.time()
        try:
            rec = run_planner_only(q) if q["category"] == "routing" else run_full(q)
            latency = time.time() - start
            passed, reason = score(q, rec)
            results.append({
                "id": q["id"],
                "category": q["category"],
                "query": q["query"],
                "passed": passed,
                "reason": reason,
                "latency_s": round(latency, 2),
                "tokens_used": rec["tokens_used"],
                "answer": rec["answer"],
                "planning_issue": rec["planning_issue"],
                "query_type": rec["query_type"],
                "needs_search": rec["needs_search"],
                "citations": rec["citations"],
                "findings": rec["findings"],
                "faith": faithfulness(rec["answer"], rec["findings"], q["query"]),
                "format_ok": (None if q["category"] == "routing"
                              else format_ok(rec["query_type"], rec["answer"])),
            })
        except Exception as e:
            results.append({
                "id": q["id"],
                "category": q["category"],
                "query": q["query"],
                "passed": False,
                "reason": f"error: {str(e)[:200]}",
                "latency_s": round(time.time() - start, 2),
                "tokens_used": 0,
                "answer": "",
            })
            if is_quota_error(e):
                print(f"\nQuota error at query #{q['id']}. Stopping early; "
                      f"results so far are saved. Rerun later or switch model.")
                stopped_early = True
                break

        # save after every query so a crash never loses finished work
        with open(results_path, "w") as f:
            json.dump(results, f, indent=2)
        time.sleep(PAUSE_BETWEEN_QUERIES_S)

    print_summary(results, len(queries), results_path, stopped_early)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="run", help="name for this run, e.g. baseline")
    parser.add_argument("--start-id", type=int, default=1,
                        help="only run queries with id >= this (e.g. 19 for the new set)")
    parser.add_argument("--rescore", metavar="LABEL",
                        help="re-apply the current checker to eval/results_<LABEL>.json (no API calls)")
    args = parser.parse_args()
    if args.rescore:
        rescore(args.rescore)
    else:
        run_all(args.label, args.start_id)