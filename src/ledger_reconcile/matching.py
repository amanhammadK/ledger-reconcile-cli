"""Vendor name normalization, similarity scoring, and reference matching."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

_CORPORATE_SUFFIXES = frozenset(
    {
        "inc",
        "incorporated",
        "llc",
        "ltd",
        "limited",
        "corp",
        "corporation",
        "co",
        "company",
        "plc",
        "gmbh",
        "ag",
        "sa",
        "lp",
        "llp",
        "holdings",
        "group",
        "services",
        "solutions",
    }
)

_PAYMENT_NOISE_TOKENS = frozenset(
    {
        "ach",
        "debit",
        "wire",
        "payment",
        "pmt",
        "transfer",
        "pos",
        "card",
        "autopay",
        "billpay",
        "check",
        "eft",
        "sepa",
    }
)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def normalize_identifier(value: str) -> str:
    """Normalize an invoice ID or PO number for case-insensitive comparison."""
    return value.strip().upper()


def normalize_vendor(name: str, *, strip_payment_noise: bool = False) -> str:
    """Normalize a vendor or bank counterparty name for reliable comparison."""
    cleaned = _NON_ALNUM_RE.sub(" ", name.lower()).strip()
    if not cleaned:
        return ""
    tokens = cleaned.split()
    filtered = [
        token
        for token in tokens
        if token not in _CORPORATE_SUFFIXES
        and (not strip_payment_noise or token not in _PAYMENT_NOISE_TOKENS)
    ]
    if not filtered:
        filtered = tokens
    return " ".join(filtered)


def vendor_similarity(left: str, right: str) -> float:
    """Compute a [0.0, 1.0] similarity score between two vendor/counterparty strings.

    Combines normalized token overlap, character sequence similarity, and containment
    matching so bank narratives like 'ACH DEBIT ACME CLOUD #4401' match 'Acme Cloud Inc.'.
    """
    norm_left = normalize_vendor(left, strip_payment_noise=True)
    norm_right = normalize_vendor(right, strip_payment_noise=True)
    if not norm_left or not norm_right:
        return 0.0
    if norm_left == norm_right:
        return 1.0

    seq_ratio = SequenceMatcher(None, norm_left, norm_right).ratio()

    tokens_left = set(norm_left.split())
    tokens_right = set(norm_right.split())
    overlap = len(tokens_left & tokens_right)
    union = len(tokens_left | tokens_right)
    jaccard = overlap / union if union else 0.0
    min_len = min(len(tokens_left), len(tokens_right))
    containment_tokens = overlap / min_len if min_len else 0.0

    substring_score = 0.0
    shorter, longer = (
        (norm_left, norm_right) if len(norm_left) <= len(norm_right) else (norm_right, norm_left)
    )
    if len(shorter) >= 4 and shorter in longer:
        substring_score = 0.90

    combined = max(
        seq_ratio,
        0.5 * jaccard + 0.5 * seq_ratio,
        0.85 * containment_tokens if overlap >= 1 and min_len >= 1 else 0.0,
        substring_score,
    )
    return min(1.0, round(combined, 4))


def transaction_references_invoice(
    invoice_id: str,
    reference: str | None,
    memo: str | None,
    counterparty: str,
) -> bool:
    """Return True if a bank transaction explicitly mentions the invoice identifier."""
    inv_clean = normalize_identifier(invoice_id)
    if len(inv_clean) < 3:
        return False

    inv_compact = re.sub(r"[^A-Z0-9]", "", inv_clean)
    haystack = " ".join(part for part in (reference, memo, counterparty) if part).upper()
    if not haystack:
        return False

    pattern = rf"(?<![A-Z0-9]){re.escape(inv_clean)}(?![A-Z0-9])"
    if re.search(pattern, haystack):
        return True

    if len(inv_compact) >= 5:
        haystack_compact = re.sub(r"[^A-Z0-9]", "", haystack)
        if inv_compact in haystack_compact:
            return True

    return False
