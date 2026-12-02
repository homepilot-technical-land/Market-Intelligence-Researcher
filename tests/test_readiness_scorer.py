import pytest
from src.intelligence.readiness_scorer import PlatformReadinessScorer

def test_platform_readiness_scorer_evaluation():
    report = PlatformReadinessScorer.evaluate()

    assert "composite_score" in report
    assert "grade" in report
    assert "dimensions" in report
    assert "cto_domain_status" in report

    # Verify score is in premier readiness band (>= 95.0)
    score = report["composite_score"]
    assert score >= 95.0, f"Expected readiness score >= 95.0, got {score}"
    assert report["grade"] == "A+"

    # Verify dimensions
    dims = report["dimensions"]
    assert dims["catalog_coverage"]["score"] == 100.0  # 31/31 councils
    assert dims["ingestion_resilience"]["score"] >= 95.0
    assert dims["knowledge_integrity"]["score"] >= 95.0
    assert dims["test_stability"]["score"] == 100.0
    assert dims["security_governance"]["score"] >= 95.0

    # Verify CTO domain status
    cto_status = report["cto_domain_status"]
    assert cto_status["autonomous_application_ready"] is True
    assert cto_status["production_infrastructure_parked"] is True
    assert cto_status["potential_score_with_cto_production"] >= 95.0
