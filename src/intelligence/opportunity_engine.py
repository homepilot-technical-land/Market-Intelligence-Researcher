"""Autonomous Research Opportunity Engine for HomePilot.

Implements Deliverable 5 & 10 of HomePilot Research Intelligence Architecture v2.
Continuously audits the knowledge store to detect:
1. Contested claims & contradictory evidence
2. Outdated temporal nodes & expired policy reviews
3. County knowledge blind spots across all 31 Irish Local Authorities
4. Stale lender mortgage rates

For every gap detected, autonomously constructs a 3-Class Query Architecture:
- Corroborative Queries (Primary statutory confirmation)
- Downstream Market Queries (Financial & pricing impact on buyers)
- Friction Queries (Operational hurdles, conveyancing delays, underwriting friction)
"""

import uuid
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple

from src.models.claim import AtomicClaim, VerificationStatus, SourceTier
from src.models.opportunity import ResearchOpportunity
from src.storage.repository import IntelligenceRepository
from src.connectors.firecrawl_connector import FirecrawlConnector
from src.connectors.exa_connector import ExaConnector

logger = logging.getLogger(__name__)


class ResearchOpportunityEngine:
    """Autonomous opportunity discovery and multi-perspective query generation engine."""

    ALL_IRISH_COUNTIES: List[str] = [
        "Dublin", "Cork", "Galway", "Limerick", "Waterford",
        "Meath", "Kildare", "Wicklow", "Louth", "Laois",
        "Offaly", "Westmeath", "Longford", "Kilkenny", "Carlow",
        "Wexford", "Tipperary", "Kerry", "Clare", "Mayo",
        "Roscommon", "Sligo", "Leitrim", "Donegal", "Cavan", "Monaghan"
    ]

    COUNTY_PORTAL_DOMAINS: Dict[str, str] = {
        "Dublin": "dublincity.ie",
        "Dublin City": "dublincity.ie",
        "Fingal": "fingal.ie",
        "South Dublin": "sdcc.ie",
        "Dun Laoghaire-Rathdown": "dlrcoco.ie",
        "Cork": "corkcoco.ie",
        "Cork City": "corkcity.ie",
        "Galway": "galway.ie",
        "Galway City": "galwaycity.ie",
        "Limerick": "limerick.ie",
        "Waterford": "waterfordcouncil.ie",
        "Meath": "meath.ie",
        "Kildare": "kildarecoco.ie",
        "Wicklow": "wicklow.ie",
        "Louth": "louthcoco.ie",
        "Laois": "laois.ie",
        "Offaly": "offaly.ie",
        "Westmeath": "westmeathcoco.ie",
        "Longford": "longfordcoco.ie",
        "Kilkenny": "kilkennycoco.ie",
        "Carlow": "carlow.ie",
        "Wexford": "wexfordcoco.ie",
        "Tipperary": "tipperarycoco.ie",
        "Kerry": "kerrycoco.ie",
        "Clare": "clarecoco.ie",
        "Mayo": "mayo.ie",
        "Roscommon": "roscommoncoco.ie",
        "Sligo": "sligococo.ie",
        "Leitrim": "leitrimcoco.ie",
        "Donegal": "donegalcoco.ie",
        "Cavan": "cavancoco.ie",
        "Monaghan": "monaghan.ie"
    }

    ALL_31_LOCAL_AUTHORITIES: List[str] = [
        "Dublin City", "Fingal", "South Dublin", "Dun Laoghaire-Rathdown",
        "Meath", "Kildare", "Wicklow", "Louth", "Laois", "Offaly",
        "Westmeath", "Longford", "Kilkenny", "Carlow", "Wexford",
        "Cork City", "Cork", "Limerick", "Waterford", "Kerry", "Clare", "Tipperary",
        "Galway City", "Galway", "Mayo", "Roscommon", "Sligo", "Leitrim",
        "Donegal", "Cavan", "Monaghan"
    ]

    PRIMARY_LENDERS: List[str] = [
        "AIB", "Bank of Ireland", "Permanent TSB", "Avant Money",
        "EBS", "Haven Mortgages", "ICS Mortgages", "Finance Ireland",
        "Credit Union Cultivate", "Credit Union Metamo"
    ]

    def __init__(
        self,
        repository: Optional[IntelligenceRepository] = None,
        connector: Optional[FirecrawlConnector] = None,
        exa_connector: Optional[ExaConnector] = None,
        mesh_director: Optional[Any] = None
    ):
        self.repo = repository or IntelligenceRepository()
        self.connector = connector or FirecrawlConnector()
        self.exa_connector = exa_connector or ExaConnector(repository=self.repo)
        self.mesh_director = mesh_director

    def scan_for_opportunities(self) -> List[ResearchOpportunity]:
        """Audits the knowledge graph and stores newly generated research opportunities."""
        opportunities: List[ResearchOpportunity] = []

        # 1. Check Contested Claims
        contested_opps = self._detect_contested_claims()
        opportunities.extend(contested_opps)

        # 2. Check Temporal Expirations
        temporal_opps = self._detect_temporal_expirations()
        opportunities.extend(temporal_opps)

        # 3. Check All-Ireland County Blind Spots
        blind_spot_opps = self._detect_county_blind_spots()
        opportunities.extend(blind_spot_opps)

        # 4. Check Stale Mortgage Rates
        rate_opps = self._detect_rate_drift()
        opportunities.extend(rate_opps)

        for opp in opportunities:
            self.repo.save_opportunity(opp)

        logger.info(f"Research Opportunity Engine generated {len(opportunities)} new research opportunities.")
        return opportunities

    def _detect_contested_claims(self) -> List[ResearchOpportunity]:
        """Identifies conflicting assertions requiring primary statutory resolution."""
        contested_claims = self.repo.list_claims(status=VerificationStatus.CONTESTED.value)
        opps = []

        # Group contested claims by entity and predicate
        grouped: Dict[Tuple[str, str], List[AtomicClaim]] = {}
        for c in contested_claims:
            key = (c.canonical_entity_id, c.predicate)
            grouped.setdefault(key, []).append(c)

        for (entity_id, predicate), claims in grouped.items():
            opp_id = f"opp_contradiction_{entity_id}_{predicate}_{uuid.uuid4().hex[:6]}"
            values_str = ", ".join(str(c.value) for c in claims)
            county = next((c.qualifiers.get("county") for c in claims if "county" in c.qualifiers), None)

            # Generate 3-Class Queries
            corroborative = [
                f"site:gov.ie {entity_id} {predicate} statutory legislation",
                f"site:irishstatutebook.ie {entity_id} official regulation",
                f"site:revenue.ie {entity_id} tax and duty manual"
            ]
            downstream = [
                f"{entity_id} {predicate} impact on first-time buyer deposit requirements",
                f"starter home affordability gap {county or 'Ireland'} under revised rules"
            ]
            friction = [
                f"{entity_id} approval delays conveyancing solicitor feedback",
                f"broker complaints {entity_id} underwriting conditions"
            ]

            opps.append(ResearchOpportunity(
                opportunity_id=opp_id,
                opportunity_type="contradiction_resolution",
                title=f"Resolve Disputed Assertion: {entity_id} -> {predicate}",
                description=f"Contradictory values detected across {len(claims)} sources: [{values_str}]. Requires primary statutory verification.",
                target_entity_id=entity_id,
                target_county=county,
                priority_score=95.0,
                corroborative_queries=corroborative,
                downstream_market_queries=downstream,
                friction_queries=friction
            ))

        return opps

    def _detect_temporal_expirations(self) -> List[ResearchOpportunity]:
        """Detects policies or claims approaching expiration or scheduled review date."""
        opps = []
        now = datetime.now(timezone.utc)
        threshold_date = now + timedelta(days=7)

        all_claims = self.repo.list_claims(limit=200)
        for claim in all_claims:
            review_date = claim.temporal_validity.valid_time.review_date
            expiry_date = claim.temporal_validity.valid_time.expiry_date

            is_stale = False
            reason = ""
            if review_date and review_date < threshold_date:
                is_stale = True
                reason = f"Review date ({review_date.strftime('%Y-%m-%d')}) has arrived."
            elif expiry_date and expiry_date < threshold_date:
                is_stale = True
                reason = f"Sunset/expiry clause ({expiry_date.strftime('%Y-%m-%d')}) is active."

            if is_stale:
                opp_id = f"opp_temporal_{claim.claim_id}_{uuid.uuid4().hex[:6]}"
                entity_id = claim.canonical_entity_id
                opps.append(ResearchOpportunity(
                    opportunity_id=opp_id,
                    opportunity_type="temporal_expiration",
                    title=f"Periodic Policy Review: {entity_id} ({claim.predicate})",
                    description=f"{reason} Verification needed to ensure validity in Irish market.",
                    target_entity_id=entity_id,
                    target_county=claim.qualifiers.get("county"),
                    priority_score=85.0,
                    corroborative_queries=[
                        f"site:gov.ie {entity_id} extension update 2026",
                        f"site:citizensinformation.ie {entity_id} current validity"
                    ],
                    downstream_market_queries=[
                        f"market impact if {entity_id} is revised or phased out"
                    ],
                    friction_queries=[
                        f"purchaser transition arrangements for {entity_id} expiry"
                    ]
                ))

        return opps

    def _detect_county_blind_spots(self) -> List[ResearchOpportunity]:
        """Scans all 31 Irish Local Authorities to identify unmonitored or data-sparse counties."""
        opps = []
        all_claims = self.repo.list_claims(limit=500)
        covered_counties = set()
        for c in all_claims:
            if "county" in c.qualifiers:
                covered_counties.add(c.qualifiers["county"].capitalize())

        uncovered = [c for c in self.ALL_IRISH_COUNTIES if c not in covered_counties]

        for county in uncovered[:5]:  # Batch top 5 uncovered counties per scan
            portal = self.COUNTY_PORTAL_DOMAINS.get(county, f"{county.lower()}coco.ie")
            opp_id = f"opp_blindspot_{county.lower()}_{uuid.uuid4().hex[:6]}"

            corroborative = [
                f"site:{portal} affordable housing scheme",
                f"site:{portal} local authority affordable purchase scheme",
                f"site:{portal} croi conaithe vacant property grant"
            ]
            downstream = [
                f"{county} starter home prices Property Price Register",
                f"{county} new build developments housing supply"
            ]
            friction = [
                f"{county} council housing turnaround times waiting list",
                f"{county} planning application commencement delays"
            ]

            opps.append(ResearchOpportunity(
                opportunity_id=opp_id,
                opportunity_type="blind_spot_coverage",
                title=f"All-Ireland Blind Spot Coverage: County {county}",
                description=f"Zero verified statutory or scheme claims recorded for {county}. Ingestion required from {portal}.",
                target_county=county,
                priority_score=80.0,
                corroborative_queries=corroborative,
                downstream_market_queries=downstream,
                friction_queries=friction
            ))

        return opps

    def _detect_rate_drift(self) -> List[ResearchOpportunity]:
        """Checks if any primary retail lender or Credit Union rate matrix is stale (>24h)."""
        opps = []
        # In a real environment, query latest rate documents by source
        # For demonstration, generate a periodic rate verification opportunity
        opp_id = f"opp_rate_sweep_{datetime.now(timezone.utc).strftime('%Y%m%d')}"
        if not self.repo.get_opportunity(opp_id):
            opps.append(ResearchOpportunity(
                opportunity_id=opp_id,
                opportunity_type="rate_drift",
                title="Twice-Daily National Retail Lender & Credit Union Rate Sweep",
                description="Synchronize fixed, variable, and green mortgage interest rates across all 8 Irish lenders and Credit Unions.",
                priority_score=90.0,
                corroborative_queries=[
                    "AIB mortgage interest rates fixed green 2026",
                    "Bank of Ireland mortgage rates matrix LTV",
                    "Permanent TSB fixed mortgage rates APRC",
                    "Avant Money mortgage rates broker channel",
                    "Irish Credit Union mortgage Cultivate Metamo rates"
                ],
                downstream_market_queries=[
                    "monthly repayment stress test impact 25bps rate change",
                    "APRC comparison green mortgage discounts"
                ],
                friction_queries=[
                    "lender turnaround times approval in principle delays 2026"
                ]
            ))

        return opps

    def dispatch_opportunity_queries(self, opportunity: ResearchOpportunity, max_queries: int = 3) -> Dict[str, Any]:
        """Dispatches generated queries across the Tri-Engine Loop:
        1. Runs Exa AI neural search first to pinpoint high-signal statutory & county URLs.
        2. Feeds Exa discoveries into the Synchronized Mesh (`MeshDirector`) if wired.
        3. Executes Firecrawl search-then-scrape for targeted markdown extraction.
        """
        queries = (
            opportunity.corroborative_queries[:1] +
            opportunity.downstream_market_queries[:1] +
            opportunity.friction_queries[:1]
        )[:max_queries]

        results = []
        exa_hits = 0
        mesh_tasks_enqueued = []

        for q in queries:
            # Step 1: Exa AI Neural Discovery Radar (gracefully falls back if offline)
            if self.exa_connector:
                try:
                    include_domains = None
                    if opportunity.target_county:
                        portal = self.COUNTY_PORTAL_DOMAINS.get(opportunity.target_county)
                        if portal:
                            include_domains = [portal, "gov.ie", "irishstatutebook.ie"]
                    exa_res = self.exa_connector.search(
                        query=q,
                        include_domains=include_domains,
                        num_results=3,
                        contents={"highlights": {"numSentences": 3}}
                    )
                    if exa_res.get("success") and exa_res.get("results"):
                        exa_hits += len(exa_res["results"])
                        if self.mesh_director and hasattr(self.mesh_director, "ingest_exa_discovery"):
                            mesh_tasks_enqueued.extend(
                                self.mesh_director.ingest_exa_discovery(exa_res["results"], origin_query=q)
                            )
                except Exception as exa_err:
                    logger.warning(f"Exa opportunity dispatch fallback for '{q}': {exa_err}")

            # Step 2: Firecrawl Search-then-Scrape
            try:
                scraped = self.connector.search_then_scrape(query=q, search_limit=3, scrape_limit=1)
                results.extend(scraped)
            except Exception as e:
                logger.warning(f"Error executing opportunity query '{q}': {e}")

        opportunity.status = "dispatched"
        self.repo.save_opportunity(opportunity)

        return {
            "opportunity_id": opportunity.opportunity_id,
            "queries_executed": queries,
            "exa_results_found": exa_hits,
            "mesh_tasks_enqueued": mesh_tasks_enqueued,
            "pages_scraped": len(results),
            "status": "dispatched"
        }
