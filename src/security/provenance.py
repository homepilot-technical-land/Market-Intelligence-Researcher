import os
import hmac
import hashlib
from typing import List, Dict, Any, Optional

DEFAULT_SECRET_KEY = os.getenv("PROVENANCE_HMAC_KEY", "homepilot_sovereign_provenance_secret_2026")

class ProvenanceEngine:
    """Provides cryptographic provenance and tamper-evident Merkle roots for all
    atomic claims and county statutory matrices, ensuring mathematical auditability.
    """

    @classmethod
    def sign_claim(
        cls,
        claim_id: str,
        predicate: str,
        value: Any,
        source_url: str,
        effective_date: Optional[str] = "",
        secret_key: Optional[str] = None
    ) -> str:
        """Computes HMAC-SHA256 signature over a canonical claim payload."""
        key = (secret_key or DEFAULT_SECRET_KEY).encode("utf-8")
        canonical_str = f"{claim_id}|{predicate}|{str(value)}|{source_url}|{effective_date or ''}"
        return hmac.new(key, canonical_str.encode("utf-8"), hashlib.sha256).hexdigest()

    @classmethod
    def verify_claim_signature(
        cls,
        claim: Dict[str, Any],
        signature: str,
        secret_key: Optional[str] = None
    ) -> bool:
        """Verifies if an atomic claim's signature matches its canonical content."""
        expected = cls.sign_claim(
            claim_id=claim.get("claim_id", ""),
            predicate=claim.get("predicate", ""),
            value=claim.get("value", ""),
            source_url=claim.get("source_url", ""),
            effective_date=claim.get("effective_date", ""),
            secret_key=secret_key
        )
        return hmac.compare_digest(expected, signature)

    @classmethod
    def compute_merkle_root(cls, leaf_hashes: List[str]) -> str:
        """Constructs a binary Merkle tree from a list of SHA-256 leaf hashes,
        returning the 32-byte hexadecimal Merkle Root.
        """
        if not leaf_hashes:
            return hashlib.sha256(b"empty_tree").hexdigest()

        current_level = [h for h in leaf_hashes]

        while len(current_level) > 1:
            next_level = []
            for i in range(0, len(current_level), 2):
                left = current_level[i]
                # If odd number of elements, duplicate the last element
                right = current_level[i + 1] if i + 1 < len(current_level) else left
                combined = (left + right).encode("utf-8")
                parent_hash = hashlib.sha256(combined).hexdigest()
                next_level.append(parent_hash)
            current_level = next_level

        return current_level[0]
