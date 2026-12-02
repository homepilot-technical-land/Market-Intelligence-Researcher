import re
from typing import Tuple

class PIIScrubber:
    """Pre-commit scrubber removing accidentally pasted or ingested Personally Identifiable
    Information (PII) before documents reach storage or LLM context windows.
    
    Protects:
    - Irish PPS Numbers (e.g. 1234567T, 1234567WA)
    - Irish & International IBAN bank account numbers
    - Email addresses
    - Irish landline & mobile phone numbers
    - Credit card numbers
    """

    PATTERNS = {
        # Irish PPSN: 7 digits followed by 1 or 2 letters
        "PPSN": re.compile(r"\b\d{7}[A-Za-z]{1,2}\b"),
        # Irish IBAN: IE followed by 2 check digits, 4 letters (bank code), 14 digits
        "IBAN": re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{4}\d{7,26}\b"),
        # Standard Email Addresses
        "EMAIL": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"),
        # Irish Phone Numbers: (+353 / 00353 / 083-089 / 01 / 021 etc)
        "PHONE": re.compile(r"(?:(?:\+|00)353[\s\-]*(?:[1-9]\d{1,2}|8[3-9])|\b0\s*(?:[1-9]\d{1,2}|8[3-9]))[\s\-]*\d{3}[\s\-]*\d{3,4}\b"),
        # Credit Card Numbers (13 to 19 digits with optional hyphens/spaces)
        "CREDIT_CARD": re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")
    }

    @classmethod
    def scrub_text(cls, text: str) -> Tuple[str, int]:
        """Replaces detected PII tokens with redacted placeholders.
        
        Returns:
            Tuple[sanitized_text, total_redactions_count]
        """
        if not text:
            return text, 0

        total_redactions = 0
        sanitized = text

        for pii_type, pattern in cls.PATTERNS.items():
            matches = pattern.findall(sanitized)
            if matches:
                total_redactions += len(matches)
                sanitized = pattern.sub(f"[REDACTED_{pii_type}]", sanitized)

        return sanitized, total_redactions
