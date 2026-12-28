"""Data-quality normalisation for ingested customer records.

Source systems spell the same customer and city many ways --
``SOHAN  SINGH``, ``sohan singh``, ``Bangalore`` vs ``Bengaluru`` --
which fragments reporting and weakens duplicate detection. These
helpers canonicalise display values at the ingestion boundary so the
stored payload is consistent, while staying conservative: anything
that already looks deliberately cased (``McDonald``, ``iGate``) is
left alone, and short all-caps words are treated as acronyms
(``ABC Traders``, ``IBM``) rather than shouting to be title-cased.
"""

import re

_WHITESPACE = re.compile(r"\s+")

# Former / colloquial Indian city names -> current official name.
# Keys are lower-cased; lookup happens after whitespace collapsing.
CITY_ALIASES = {
    "allahabad": "Prayagraj",
    "bangalore": "Bengaluru",
    "baroda": "Vadodara",
    "belgaum": "Belagavi",
    "bombay": "Mumbai",
    "calcutta": "Kolkata",
    "cochin": "Kochi",
    "gurgaon": "Gurugram",
    "hubli": "Hubballi",
    "madras": "Chennai",
    "mysore": "Mysuru",
    "pondicherry": "Puducherry",
    "poona": "Pune",
    "trivandrum": "Thiruvananthapuram",
    "vizag": "Visakhapatnam",
}


def _collapse(value: str) -> str:
    return _WHITESPACE.sub(" ", value).strip()


def _normalise_word(word: str) -> str:
    """Title-case a uniformly-cased word; preserve deliberate casing.

    Hyphenated parts are handled independently (``MARY-ANN`` ->
    ``Mary-Ann``). A short all-caps part (<= 3 letters) is kept as an
    acronym, so ``ABC Traders`` does not become ``Abc Traders``.
    """
    segments = word.split("-")
    parts = []
    for part in segments:
        letters = [ch for ch in part if ch.isalpha()]
        if not letters or len(segments) == 1 and part.isupper() and len(letters) <= 3:
            parts.append(part)
        elif part.isupper() or part.islower():
            parts.append(part.capitalize())
        else:
            parts.append(part)
    return "-".join(parts)


def normalize_customer_name(name: str | None) -> str | None:
    """Canonicalise a customer (person or business) name.

    Collapses repeated whitespace and title-cases uniformly-cased
    words. Returns ``None`` for empty input so callers can keep the
    field optional.
    """
    if not name:
        return None
    collapsed = _collapse(name)
    if not collapsed:
        return None
    return " ".join(_normalise_word(word) for word in collapsed.split(" "))


def normalize_city(city: str | None) -> str | None:
    """Canonicalise a city name, resolving known former names.

    ``bangalore`` and ``BANGALORE`` both become ``Bengaluru``; unknown
    cities are title-cased the same way as customer names.
    """
    if not city:
        return None
    collapsed = _collapse(city)
    if not collapsed:
        return None
    alias = CITY_ALIASES.get(collapsed.lower())
    if alias:
        return alias
    return " ".join(_normalise_word(word) for word in collapsed.split(" "))


# Well-known disposable / throwaway mailbox providers. A customer
# reachable only through one of these is a data-quality risk (the
# mailbox may vanish within hours), so ingestion warns rather than
# rejects: some legitimate signups do use them for privacy.
DISPOSABLE_EMAIL_DOMAINS = frozenset(
    {
        "10minutemail.com",
        "dispostable.com",
        "emailondeck.com",
        "fakeinbox.com",
        "getnada.com",
        "grr.la",
        "guerrillamail.com",
        "guerrillamailblock.com",
        "maildrop.cc",
        "mailinator.com",
        "mintemail.com",
        "mohmal.com",
        "mytemp.email",
        "sharklasers.com",
        "spam4.me",
        "temp-mail.org",
        "tempmail.com",
        "throwawaymail.com",
        "trashmail.com",
        "yopmail.com",
    }
)


def is_disposable_email(email: str | None) -> bool:
    """True when the email's domain is a disposable-mail provider.

    Subdomains count too (``x@inbox.mailinator.com``), because these
    providers hand out addresses under subdomains as well. Malformed
    input is simply not disposable -- format validation lives in the
    schema layer.
    """
    if not email or "@" not in email:
        return False
    domain = email.rsplit("@", 1)[1].strip().lower().rstrip(".")
    if not domain:
        return False
    return any(
        domain == provider or domain.endswith("." + provider)
        for provider in DISPOSABLE_EMAIL_DOMAINS
    )
