"""Claim-Level Evidence & Contradiction Detection Engine for HomePilot.

Implements Deliverable 4 of HomePilot Research Intelligence Architecture v2.
Extracts atomic claims with bi-temporal validity, resolves source authority hierarchies,
and automatically identifies cross-source contradictions and corroborations.
"""

import re
import uuid
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

from src.models.claim import AtomicClaim, SourceTier, VerificationStatus
from src.models.temporal import BiTemporalRecord, LifecycleStatus, ValidTime, TransactionTime
from src.models.knowledge_graph import CanonicalEntity
from src.storage.repository import IntelligenceRepository
from src.security.provenance import ProvenanceEngine
from src.security.pii_scrubber import PIIScrubber
from src.intelligence.abstention_gate import AbstentionGate
from src.connectors.ireland_authorities import is_local_authority_url, ALL_IRISH_COUNTY_NAMES

logger = logging.getLogger(__name__)


class ClaimEvidenceEngine:
    """Extracts, verifies, and resolves contradictions across atomic empirical claims."""

    # Default canonical seed entities for the Irish housing domain
    CANONICAL_SEEDS: List[CanonicalEntity] = [
        CanonicalEntity(
            canonical_id="ent_scheme_htb",
            name="Help to Buy Incentive",
            entity_type="statutory_scheme",
            jurisdiction="IE",
            aliases=["Help to Buy", "HTB", "Section 477B", "HTB Scheme"],
            definition="Irish statutory tax refund incentive for first-time buyers of new homes."
        ),
        CanonicalEntity(
            canonical_id="ent_scheme_fhs",
            name="First Home Scheme",
            entity_type="statutory_scheme",
            jurisdiction="IE",
            aliases=["First Home Scheme", "FHS", "Shared Equity Scheme", "FHS Equity"],
            definition="Affordable housing shared equity scheme funded jointly by the State and retail banks."
        ),
        CanonicalEntity(
            canonical_id="ent_cbi_lti_4x",
            name="Central Bank 4.0x Loan-to-Income Rule",
            entity_type="macroprudential_rule",
            jurisdiction="IE",
            aliases=["Central Bank 4x", "4.0x LTI", "FTB LTI Limit", "Macroprudential Lending Limit"],
            definition="Central Bank of Ireland regulation capping mortgage borrowing at 4.0x gross income for FTBs."
        ),
        CanonicalEntity(
            canonical_id="ent_scheme_laaps",
            name="Local Authority Affordable Purchase Scheme",
            entity_type="statutory_scheme",
            jurisdiction="IE",
            aliases=["LAAPS", "Affordable Purchase Scheme", "Council Affordable Homes"],
            definition="Scheme where local authorities make newly built homes available at reduced purchase prices."
        ),
        CanonicalEntity(
            canonical_id="ent_grant_croi_conaithe",
            name="Croí Cónaithe Vacant Property Refurbishment Grant",
            entity_type="statutory_scheme",
            jurisdiction="IE",
            aliases=["Croí Cónaithe", "Vacant Property Grant", "Derelict Home Grant"],
            definition="Grant of up to €50,000 (or €70,000 for derelict) to refurbish vacant/derelict homes."
        )
    ]

    def __init__(
        self,
        repository: Optional[IntelligenceRepository] = None,
        mesh_director: Optional[Any] = None
    ):
        self.repo = repository or IntelligenceRepository()
        self.mesh_director = mesh_director
        self._ensure_canonical_entities()

    def _ensure_canonical_entities(self) -> None:
        """Bootstraps default canonical entities into repository if absent."""
        for seed in self.CANONICAL_SEEDS:
            existing = self.repo.get_canonical_entity(seed.canonical_id)
            if not existing:
                self.repo.save_canonical_entity(seed)

    def determine_source_tier(self, url: str) -> SourceTier:
        """Maps URL domain to its corresponding authority tier across all 31 Local Authorities & national statutory portals."""
        low_url = url.lower()
        if is_local_authority_url(url) or any(d in low_url for d in [
            "gov.ie", "revenue.ie", "centralbank.ie", "irishstatutebook.ie",
            "housing.gov.ie", "pleanala.ie", "courts.ie", "oireachtas.ie", "cso.ie",
            "firsthomescheme.ie", "localauthorityhomeloan.ie", "citizensinformation.ie", "ccpc.ie", "lda.ie", "rtb.ie"
        ]):
            return SourceTier.TIER_1_STATUTORY

        if any(d in low_url for d in [
            "aib.ie", "bankofireland.com", "ptsb.ie", "permanenttsb.ie", "avantmoney.ie",
            "ebs.ie", "havenmortgages.ie", "icsmortgages.ie", "financeireland.ie",
            "bpfi.ie", "creditunion.ie", "cuda.ie", "metamo.ie"
        ]):
            return SourceTier.TIER_2_FINANCIAL

        if any(d in low_url for d in [
            "irishtimes.com", "independent.ie", "rte.ie", "thejournal.ie",
            "daft.ie", "myhome.ie", "proper.ie", "eireestate.ie", "bonkers.ie"
        ]):
            return SourceTier.TIER_3_INDUSTRY_MEDIA

        return SourceTier.TIER_4_COMMUNITY

    def extract_claims_from_text(
        self,
        text: str,
        source_url: str,
        county_context: Optional[str] = None
    ) -> List[AtomicClaim]:
        """Deterministic, rule-based extraction of atomic claims from markdown/text.
        
        Extracts:
        - Help to Buy max relief and property ceiling (€30,000 and €500,000)
        - First Home Scheme regional price caps
        - Central Bank LTI multiples and deposit requirements
        - Retail mortgage rates and Croí Cónaithe grant ceilings
        """
        claims: List[AtomicClaim] = []
        source_tier = self.determine_source_tier(source_url)
        now = datetime.now(timezone.utc)

        # 1. Help to Buy Max Relief Check (dynamically extracts €35,000, €30,000, or future statutory caps)
        if "help to buy" in text.lower() or "htb" in text.lower():
            htb_relief_matches = re.findall(
                r'(?:maximum(?:\s+payment\s+is)?|up to|max(?:\s+relief)?)[^\n€]{0,60}?(?:€|EUR)\s*(\d{2})[,.]?000',
                text,
                re.IGNORECASE
            )
            if htb_relief_matches:
                extracted_max_htb = max(int(m) * 1000 for m in htb_relief_matches)
                claims.append(AtomicClaim(
                    claim_id=f"clm_htb_max_relief_{uuid.uuid4().hex[:6]}",
                    canonical_entity_id="ent_scheme_htb",
                    predicate="has_maximum_relief_eur",
                    value=extracted_max_htb,
                    qualifiers={"scheme": "HTB", "benefit_type": "tax_refund"},
                    temporal_validity=BiTemporalRecord(
                        valid_time=ValidTime(effective_date=datetime(2026, 10, 7, tzinfo=timezone.utc) if extracted_max_htb >= 35000 else datetime(2023, 1, 1, tzinfo=timezone.utc)),
                        lifecycle_status=LifecycleStatus.ACTIVE
                    ),
                    source_url=source_url,
                    source_tier=source_tier,
                    provenance_chain={"excerpt": f"Maximum relief of up to €{extracted_max_htb:,} under Help to Buy"},
                    confidence_score=95.0 if source_tier == SourceTier.TIER_1_STATUTORY else 85.0
                ))

            if re.search(r'(?:purchase price|property cap|ceiling)[^\n]*?(?:€|EUR)\s*500[,.]?000', text, re.IGNORECASE):
                claims.append(AtomicClaim(
                    claim_id=f"clm_htb_property_cap_{uuid.uuid4().hex[:6]}",
                    canonical_entity_id="ent_scheme_htb",
                    predicate="has_maximum_purchase_price_eur",
                    value=500000,
                    qualifiers={"scheme": "HTB", "condition": "new_build_only"},
                    temporal_validity=BiTemporalRecord(
                        valid_time=ValidTime(effective_date=datetime(2023, 1, 1, tzinfo=timezone.utc)),
                        lifecycle_status=LifecycleStatus.ACTIVE
                    ),
                    source_url=source_url,
                    source_tier=source_tier,
                    provenance_chain={"excerpt": "Property purchase price cap of €500,000 for Help to Buy"},
                    confidence_score=95.0 if source_tier == SourceTier.TIER_1_STATUTORY else 85.0
                ))

        # 2. First Home Scheme Regional Price Caps Check (All 26 Counties & 31 Local Authorities)
        if re.search(r'(?:first home scheme|\bfhs\b)', text, re.IGNORECASE):
            counties_pattern = "|".join(re.escape(c) for c in sorted(ALL_IRISH_COUNTY_NAMES, key=len, reverse=True))
            fhs_cap_matches = re.findall(
                rf'\b({counties_pattern})\b[^\n€]{{0,80}}?(?:€|EUR)\s*(\d{{3}})[,.]?000',
                text,
                re.IGNORECASE
            )
            for county, cap_str in fhs_cap_matches:
                county_clean = county.title()
                cap_val = int(cap_str) * 1000
                claims.append(AtomicClaim(
                    claim_id=f"clm_fhs_cap_{county_clean.lower().replace(' ', '_')}_{uuid.uuid4().hex[:6]}",
                    canonical_entity_id="ent_scheme_fhs",
                    predicate="has_regional_price_cap_eur",
                    value=cap_val,
                    qualifiers={"county": county_clean, "property_type": "house"},
                    temporal_validity=BiTemporalRecord(
                        valid_time=ValidTime(effective_date=datetime(2023, 7, 1, tzinfo=timezone.utc)),
                        lifecycle_status=LifecycleStatus.ACTIVE
                    ),
                    source_url=source_url,
                    source_tier=source_tier,
                    provenance_chain={"excerpt": f"First Home Scheme price cap for {county_clean} set at €{cap_val:,}"},
                    confidence_score=95.0 if source_tier == SourceTier.TIER_1_STATUTORY else 80.0
                ))

        # 3. Central Bank Macroprudential Rule Check
        if re.search(r'4(?:\.0)?(?:x|\s*times)\s*(?:gross\s*)?income', text, re.IGNORECASE):
            claims.append(AtomicClaim(
                claim_id=f"clm_cbi_lti_ftb_{uuid.uuid4().hex[:6]}",
                canonical_entity_id="ent_cbi_lti_4x",
                predicate="has_max_lti_multiplier",
                value=4.0,
                qualifiers={"borrower_type": "first_time_buyer", "jurisdiction": "IE"},
                temporal_validity=BiTemporalRecord(
                    valid_time=ValidTime(effective_date=datetime(2023, 1, 1, tzinfo=timezone.utc)),
                    lifecycle_status=LifecycleStatus.ACTIVE
                ),
                source_url=source_url,
                source_tier=source_tier,
                provenance_chain={"excerpt": "Central Bank lending limit allows up to 4.0x income for first-time buyers"},
                confidence_score=98.0 if source_tier == SourceTier.TIER_1_STATUTORY else 85.0
            ))

        # 4. Croí Cónaithe Grant Check
        if re.search(r'(?:cro[ií]\s*c[oó]naithe|vacant property grant)[^\n]*?(?:€|EUR)\s*50[,.]?000', text, re.IGNORECASE):
            claims.append(AtomicClaim(
                claim_id=f"clm_croi_conaithe_standard_{uuid.uuid4().hex[:6]}",
                canonical_entity_id="ent_grant_croi_conaithe",
                predicate="has_standard_grant_ceiling_eur",
                value=50000,
                qualifiers={"property_state": "vacant_2_years"},
                temporal_validity=BiTemporalRecord(
                    valid_time=ValidTime(effective_date=datetime(2023, 5, 1, tzinfo=timezone.utc)),
                    lifecycle_status=LifecycleStatus.ACTIVE
                ),
                source_url=source_url,
                source_tier=source_tier,
                provenance_chain={"excerpt": "Croí Cónaithe grant of up to €50,000 for vacant properties"},
                confidence_score=95.0 if source_tier == SourceTier.TIER_1_STATUTORY else 85.0
            ))

        # Security & Provenance Post-Processing: PII scrub, HMAC signing & Abstention Gate
        verified_claims: List[AtomicClaim] = []
        for clm in claims:
            # 1. PII Scrubbing on excerpts
            excerpt = clm.provenance_chain.get("excerpt", "")
            if excerpt:
                sanitized_excerpt, _ = PIIScrubber.scrub_text(excerpt)
                clm.provenance_chain["excerpt"] = sanitized_excerpt

            # 2. Cryptographic Provenance HMAC Signature
            eff_date = ""
            if clm.temporal_validity and clm.temporal_validity.valid_time:
                eff_date = clm.temporal_validity.valid_time.effective_date.isoformat()

            sig = ProvenanceEngine.sign_claim(
                claim_id=clm.claim_id,
                predicate=clm.predicate,
                value=clm.value,
                source_url=clm.source_url,
                effective_date=eff_date
            )
            clm.provenance_chain["hmac_signature"] = sig

            # 3. Abstention Gate Check
            is_valid, reason = AbstentionGate.evaluate_claim(
                predicate=clm.predicate,
                value=clm.value,
                confidence=clm.confidence_score / 100.0
            )
            clm.provenance_chain["abstention_verified"] = is_valid
            clm.provenance_chain["abstention_reason"] = reason

            if is_valid:
                verified_claims.append(clm)
            else:
                logger.warning(f"Claim {clm.claim_id} abstained by cognitive gate: {reason}")

        return verified_claims

    def extract_claims_from_exa_highlights(self, exa_response: Dict[str, Any]) -> List[AtomicClaim]:
        """Sequence D (Zero-Token Fast-Path Extraction):
        Extracts verified, HMAC-signed, PII-scrubbed atomic claims directly from Exa AI's
        server-side semantic highlights (~200 tokens vs 40,000-token PDFs).
        """
        if not exa_response or not exa_response.get("success"):
            return []

        all_claims: List[AtomicClaim] = []
        for item in exa_response.get("results", []):
            url = item.get("url", "")
            highlights = item.get("highlights") or []
            text_snippet = "\n".join(highlights) if highlights else item.get("text", "")
            if not text_snippet or not url:
                continue
            extracted = self.extract_claims_from_text(text=text_snippet, source_url=url)
            for clm in extracted:
                clm.provenance_chain["extraction_channel"] = "exa_fast_path_highlights"
                all_claims.append(clm)
        return all_claims

    def process_and_reconcile_claim(self, claim: AtomicClaim) -> Tuple[AtomicClaim, List[str]]:
        """Stores or reconciles a newly extracted claim against the historical evidence base.
        
        Returns:
            Tuple of (Reconciled AtomicClaim, list of alert messages describing corroborations or contradictions)
        """
        alerts: List[str] = []
        existing_claims = self.repo.find_claims_by_entity_and_predicate(
            entity_id=claim.canonical_entity_id,
            predicate=claim.predicate
        )

        # Check for corroboration or contradiction
        for existing in existing_claims:
            if existing.claim_id == claim.claim_id:
                continue

            # Check if this applies to the same scope (e.g. same county)
            matches_scope = True
            for qk in ["county", "property_type", "borrower_type"]:
                if qk in claim.qualifiers and qk in existing.qualifiers:
                    if str(claim.qualifiers[qk]).lower() != str(existing.qualifiers[qk]).lower():
                        matches_scope = False
                        break

            if not matches_scope:
                continue

            if claim.value == existing.value:
                # Corroboration
                claim.verification_status = VerificationStatus.CORROBORATED
                existing.verification_status = VerificationStatus.CORROBORATED
                if existing.claim_id not in claim.corroborating_claim_ids:
                    claim.corroborating_claim_ids.append(existing.claim_id)
                if claim.claim_id not in existing.corroborating_claim_ids:
                    existing.corroborating_claim_ids.append(claim.claim_id)
                
                # Boost confidence
                claim.confidence_score = min(100.0, claim.confidence_score + 5.0)
                existing.confidence_score = min(100.0, existing.confidence_score + 5.0)
                self.repo.save_claim(existing)
                alerts.append(f"Corroborated: Claim {claim.claim_id} confirmed by existing claim {existing.claim_id}")

            else:
                # Contradiction detected
                claim.verification_status = VerificationStatus.CONTESTED
                existing.verification_status = VerificationStatus.CONTESTED
                if existing.claim_id not in claim.conflicting_claim_ids:
                    claim.conflicting_claim_ids.append(existing.claim_id)
                if claim.claim_id not in existing.conflicting_claim_ids:
                    existing.conflicting_claim_ids.append(claim.claim_id)

                # Authority hierarchy: If new is Tier 1 (Statutory) and existing is Tier 3 (Media),
                # Tier 1 prevails and existing is refuted
                if claim.source_tier == SourceTier.TIER_1_STATUTORY and existing.source_tier > SourceTier.TIER_1_STATUTORY:
                    existing.verification_status = VerificationStatus.REFUTED
                    existing.temporal_validity.lifecycle_status = LifecycleStatus.SUPERSEDED
                    claim.verification_status = VerificationStatus.CORROBORATED
                    alerts.append(f"Contradiction Resolved: Tier 1 Statutory claim {claim.claim_id} refuted lower-tier claim {existing.claim_id}")
                else:
                    alerts.append(f"ALERT: Contradiction detected between claim {claim.claim_id} (value: {claim.value}) and {existing.claim_id} (value: {existing.value})")
                    # Sequence C (Autonomous Contradiction Adjudicator):
                    # Dispatch statutory legal query into Synchronized Mesh (Exa AI -> Irish Statute Book / Gov.ie)
                    if self.mesh_director and hasattr(self.mesh_director, "dispatch_grok_directive"):
                        try:
                            adjudication_query = (
                                f"Statutory Instrument official Irish housing rule {claim.canonical_entity_id} "
                                f"{claim.predicate} {claim.qualifiers.get('county', 'Ireland')}"
                            )
                            task_id = self.mesh_director.dispatch_grok_directive(
                                directive_type="STATUTORY_ADJUDICATION",
                                target=adjudication_query,
                                priority=1,
                                metadata={
                                    "claim_ids": [claim.claim_id, existing.claim_id],
                                    "reason": f"Unresolved conflict: {claim.value} vs {existing.value}"
                                }
                            )
                            alerts.append(f"MESH_DISPATCHED: Statutory adjudication task {task_id} queued for Exa AI")
                        except Exception as mesh_err:
                            logger.warning(f"Failed to dispatch contradiction adjudication to mesh: {mesh_err}")

                self.repo.save_claim(existing)

        if not claim.corroborating_claim_ids and not claim.conflicting_claim_ids:
            if claim.source_tier == SourceTier.TIER_1_STATUTORY:
                claim.verification_status = VerificationStatus.CORROBORATED
            else:
                claim.verification_status = VerificationStatus.UNVERIFIED

        self.repo.save_claim(claim)
        return claim, alerts
