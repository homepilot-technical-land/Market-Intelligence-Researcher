"""Canonical All-Ireland 31 Local Authorities Domain & Entity Resolver.

Provides a single source of truth shared across Firecrawl, Exa AI, ClaimEvidenceEngine,
and MeshDirector so every one of Ireland's 31 Local Authorities (including non-`coco.ie`
domains such as fingal.ie, sdcc.ie, wicklow.ie, laois.ie, offaly.ie, carlow.ie,
limerick.ie, mayo.ie, monaghan.ie, galway.ie) receives identical Tier 1 authority
and lateral propagation treatment.
"""

from typing import Set, List
from urllib.parse import urlparse

ALL_31_LOCAL_AUTHORITY_DOMAINS: Set[str] = {
    # Leinster (15)
    "dublincity.ie",
    "fingal.ie",
    "sdcc.ie",
    "dlrcoco.ie",
    "meath.ie",
    "kildarecoco.ie",
    "kildare.ie",
    "wicklow.ie",
    "louthcoco.ie",
    "laois.ie",
    "offaly.ie",
    "westmeathcoco.ie",
    "longfordcoco.ie",
    "kilkennycoco.ie",
    "carlow.ie",
    "wexfordcoco.ie",
    # Munster (7)
    "corkcity.ie",
    "corkcoco.ie",
    "limerick.ie",
    "waterfordcouncil.ie",
    "kerrycoco.ie",
    "clarecoco.ie",
    "tipperarycoco.ie",
    # Connacht (6)
    "galwaycity.ie",
    "galway.ie",
    "galwaycoco.ie",
    "mayo.ie",
    "roscommoncoco.ie",
    "sligococo.ie",
    "leitrimcoco.ie",
    # Ulster / Border (3)
    "donegalcoco.ie",
    "cavancoco.ie",
    "monaghan.ie"
}

ALL_IRISH_COUNTY_NAMES: List[str] = [
    "Dublin City", "Fingal", "South Dublin", "Dún Laoghaire-Rathdown", "Dun Laoghaire-Rathdown",
    "Cork City", "Galway City",
    "Dublin", "Cork", "Galway", "Limerick", "Waterford",
    "Meath", "Kildare", "Wicklow", "Louth", "Laois",
    "Offaly", "Westmeath", "Longford", "Kilkenny", "Carlow",
    "Wexford", "Tipperary", "Kerry", "Clare", "Mayo",
    "Roscommon", "Sligo", "Leitrim", "Donegal", "Cavan", "Monaghan"
]


def is_local_authority_url(url: str) -> bool:
    """Returns True if the URL belongs to any of Ireland's 31 Local Authorities."""
    if not url:
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if not host:
        return False
    if host in ALL_31_LOCAL_AUTHORITY_DOMAINS:
        return True
    if any(host.endswith(f".{d}") for d in ALL_31_LOCAL_AUTHORITY_DOMAINS):
        return True
    return host.endswith(".ie") and ("coco.ie" in host or "council.ie" in host)
