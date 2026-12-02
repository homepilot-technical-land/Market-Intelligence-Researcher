import pytest
from src.security.ssrf_protector import SSRFProtector
from src.security.pii_scrubber import PIIScrubber
from src.security.provenance import ProvenanceEngine
from src.intelligence.abstention_gate import AbstentionGate
from src.storage.atlas_optimizer import AtlasM0Optimizer, InProcessReadCache

def test_ssrf_protector_blocks_loopback_and_metadata():
    # Direct loopback hosts
    is_safe, msg = SSRFProtector.is_safe_url("http://127.0.0.1:8080/admin")
    assert not is_safe
    assert "Disallowed" in msg or "blocked" in msg.lower() or "private" in msg.lower()

    is_safe, msg = SSRFProtector.is_safe_url("http://localhost:3000")
    assert not is_safe

    # AWS & Cloud Metadata endpoint
    is_safe, msg = SSRFProtector.is_safe_url("http://169.254.169.254/latest/meta-data/")
    assert not is_safe

    # Non-HTTP schemes
    is_safe, msg = SSRFProtector.is_safe_url("file:///etc/passwd")
    assert not is_safe

def test_pii_scrubber_redacts_irish_identifiers():
    text = (
        "Customer PPSN is 1234567WA. Bank IBAN is IE29AIBK93115212345678. "
        "Contact email is buyer@example.ie and mobile is +353 87 123 4567."
    )
    sanitized, redaction_count = PIIScrubber.scrub_text(text)
    assert redaction_count >= 4
    assert "1234567WA" not in sanitized
    assert "IE29AIBK93115212345678" not in sanitized
    assert "buyer@example.ie" not in sanitized
    assert "[REDACTED_PPSN]" in sanitized
    assert "[REDACTED_IBAN]" in sanitized
    assert "[REDACTED_EMAIL]" in sanitized

def test_provenance_engine_hmac_and_merkle():
    # 1. HMAC signing & verification
    claim_dict = {
        "claim_id": "clm_htb_max_30k",
        "predicate": "has_maximum_relief_eur",
        "value": 30000,
        "source_url": "https://www.revenue.ie/htb",
        "effective_date": "2023-01-01T00:00:00Z"
    }
    sig = ProvenanceEngine.sign_claim(
        claim_id=claim_dict["claim_id"],
        predicate=claim_dict["predicate"],
        value=claim_dict["value"],
        source_url=claim_dict["source_url"],
        effective_date=claim_dict["effective_date"]
    )
    assert len(sig) == 64  # SHA-256 hex string

    is_valid = ProvenanceEngine.verify_claim_signature(claim_dict, sig)
    assert is_valid is True

    # Tampered claim must fail
    tampered_dict = dict(claim_dict)
    tampered_dict["value"] = 50000
    assert ProvenanceEngine.verify_claim_signature(tampered_dict, sig) is False

    # 2. Merkle Root computation
    hashes = [
        "a" * 64,
        "b" * 64,
        "c" * 64,
        "d" * 64
    ]
    merkle_root = ProvenanceEngine.compute_merkle_root(hashes)
    assert len(merkle_root) == 64
    assert merkle_root == ProvenanceEngine.compute_merkle_root(hashes)  # Deterministic

def test_abstention_gate_enforces_bounds():
    # Valid LTI multiple
    is_valid, _ = AbstentionGate.evaluate_claim("lti_ratio", 4.0, confidence=0.95)
    assert is_valid is True

    # Absurd/hallucinated LTI multiple
    is_valid, msg = AbstentionGate.evaluate_claim("lti_ratio", 12.5, confidence=0.95)
    assert is_valid is False
    assert "Abstained" in msg

    # Confidence below threshold
    is_valid, msg = AbstentionGate.evaluate_claim("lti_ratio", 4.0, confidence=0.75)
    assert is_valid is False
    assert "Confidence" in msg

    # Valid grant ceiling
    is_valid, _ = AbstentionGate.evaluate_claim("grant_vacant_refurbishment", 50000, confidence=0.90)
    assert is_valid is True

    # Out-of-bounds grant ceiling
    is_valid, msg = AbstentionGate.evaluate_claim("grant_vacant_refurbishment", 150000, confidence=0.90)
    assert is_valid is False
    assert "violates statutory bounds" in msg

def test_atlas_m0_storage_optimizer_and_cache():
    # 1. Small text remains uncompressed
    small_text = "Standard council update summary."
    res = AtlasM0Optimizer.prepare_content_for_storage(small_text)
    assert res["is_compressed"] is False
    assert res["content"] == small_text

    # 2. Large text (>10KB) is compressed
    large_text = "Irish housing statutory circular guidelines with legal text. " * 500
    assert len(large_text.encode("utf-8")) > 10 * 1024
    res_large = AtlasM0Optimizer.prepare_content_for_storage(large_text)
    assert res_large["is_compressed"] is True
    assert res_large["stored_bytes"] < res_large["original_bytes"]

    # Decompress back perfectly
    restored = AtlasM0Optimizer.restore_content_from_storage(res_large)
    assert restored == large_text

    # 3. Index specifications
    indexes = AtlasM0Optimizer.get_recommended_indexes()
    assert "synapse_queue" in indexes
    assert "atomic_claims" in indexes

    # 4. In-process Read Cache
    cache = InProcessReadCache(default_ttl_seconds=60)
    cache.set("meath_dossier", {"max_price": 385000})
    cached_val = cache.get("meath_dossier")
    assert cached_val == {"max_price": 385000}
    assert cache.get("nonexistent") is None
