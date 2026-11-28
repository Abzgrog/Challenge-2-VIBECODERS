from __future__ import annotations

import math


def decision(ranking: list[dict], settings: dict) -> tuple[str, list[str]]:
    if not ranking:
        return "provisional", ["no_eligible_candidates"]
    lead = ranking[0]
    reasons = []
    if lead["evidence_score"] < settings.get("minimum_evidence_score", 3):
        reasons.append("weak_evidence")
    if lead["coverage"] < settings.get("minimum_coverage", .7):
        reasons.append("unexplained_observations")
    if any(r["status"] == "unknown" for r in lead["conditions"]):
        reasons.append("required_data_missing")
    if any(test["status"] == "contradicted" and test.get("priority") == "decisive"
           for test in lead.get("hypothesis_tests", [])):
        reasons.append("hypothesis_test_conflict")
    if any(test.get("requires_follow_up") for test in lead.get("hypothesis_tests", [])):
        reasons.append("hypothesis_test_inconclusive")
    if len(ranking) > 1 and lead["score"] - ranking[1]["score"] < settings.get("minimum_margin", 1):
        reasons.append("close_alternatives")
    return ("provisional" if reasons else "supported"), reasons

def format_top(ranking: list[dict], top: int) -> tuple[list[dict], float]:
    if not ranking:
        return [], 0.0
    peak = ranking[0]["score"]
    weights = [math.exp(item["score"] - peak) for item in ranking]
    total = math.fsum(weights)
    result = []
    for item, weight in zip(ranking[:top], weights):
        fields = ("score", "evidence_score", "historical_prior", "coverage")
        result.append({**item, **{field: round(item[field], 3) for field in fields},
                       "rating_share": round(weight / total, 4)})
    return result, round(math.fsum(weights[top:]) / total, 4)
