"""Bank/ledger transaction reconciliation engine with exact-Decimal subset-sum matching."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .auditor import audit_invoices
from .matching import transaction_references_invoice, vendor_similarity
from .models import (
    AuditConfig,
    AuditFinding,
    BankTransaction,
    FindingCode,
    Invoice,
    MatchType,
    ReconcileConfig,
    ReconciliationMatch,
    ReconciliationReport,
    Severity,
)
from .money import decimal_str, quantize_money


@dataclass(frozen=True)
class _IndexedTx:
    idx: int
    tx: BankTransaction
    payment_amount: Decimal


def build_audit_report(
    invoices: Sequence[Invoice],
    audit_config: AuditConfig | None = None,
) -> ReconciliationReport:
    """Audit invoices without bank transactions and wrap into a ReconciliationReport."""
    findings = tuple(audit_invoices(invoices, config=audit_config))
    inv_total = sum((inv.total for inv in invoices), Decimal("0"))
    return ReconciliationReport(
        invoices_total_count=len(invoices),
        transactions_total_count=0,
        invoices_total_amount=quantize_money(inv_total),
        transactions_total_amount=Decimal("0.00"),
        matched_invoice_amount=Decimal("0.00"),
        matched_transaction_amount=Decimal("0.00"),
        unmatched_invoice_amount=quantize_money(inv_total),
        unmatched_transaction_amount=Decimal("0.00"),
        matches=(),
        unmatched_invoices=tuple(invoices),
        unmatched_transactions=(),
        findings=findings,
        audit_only=True,
    )


def _extract_outflow_transactions(
    transactions: Sequence[BankTransaction],
    debit_sign_mode: str,
) -> tuple[list[_IndexedTx], int]:
    """Select outgoing payment transactions according to debit_sign_mode.

    - 'auto': if any transaction is negative, negative amounts represent debits/payments
      and positive amounts are treated as inflows (ignored for AP invoice matching).
      If all transactions are non-negative, positive amounts represent payments.
    - 'negative': only negative amounts are treated as payments.
    - 'positive': only positive amounts are treated as payments.
    - 'any': all non-zero transactions are considered by absolute value.
    """
    mode = debit_sign_mode.lower().strip()
    if mode not in {"auto", "negative", "positive", "any"}:
        raise ValueError(
            f"Invalid debit_sign_mode {debit_sign_mode!r}; "
            "expected auto, negative, positive, or any"
        )

    has_negative = any(tx.amount < Decimal("0") for tx in transactions)
    effective_mode = ("negative" if has_negative else "positive") if mode == "auto" else mode

    selected: list[_IndexedTx] = []
    ignored = 0
    for idx, tx in enumerate(transactions):
        if effective_mode == "negative":
            if tx.amount < Decimal("0"):
                selected.append(_IndexedTx(idx=idx, tx=tx, payment_amount=-tx.amount))
            else:
                ignored += 1
        elif effective_mode == "positive":
            if tx.amount > Decimal("0"):
                selected.append(_IndexedTx(idx=idx, tx=tx, payment_amount=tx.amount))
            else:
                ignored += 1
        else:
            if tx.amount != Decimal("0"):
                selected.append(_IndexedTx(idx=idx, tx=tx, payment_amount=abs(tx.amount)))
            else:
                ignored += 1
    return selected, ignored


def _in_date_window(inv: Invoice, tx: BankTransaction, cfg: ReconcileConfig) -> bool:
    delta_days = (tx.date - inv.issue_date).days
    return -cfg.date_window_before_days <= delta_days <= cfg.date_window_after_days


def _pair_score(inv: Invoice, tx: BankTransaction) -> tuple[bool, float, int]:
    ref_hit = transaction_references_invoice(inv.invoice_id, tx.reference, tx.memo, tx.counterparty)
    sim = vendor_similarity(inv.vendor, tx.counterparty)
    delta_days = abs((tx.date - inv.issue_date).days)
    return ref_hit, sim, delta_days


def _compute_confidence(
    *,
    exact_amount: bool,
    ref_hit: bool,
    vendor_sim: float,
    date_delta: int,
    is_split: bool = False,
) -> Decimal:
    score = Decimal("0.55")
    if exact_amount:
        score += Decimal("0.20")
    if ref_hit:
        score += Decimal("0.20")
    score += Decimal(str(round(vendor_sim * 0.20, 4)))
    if date_delta <= 7:
        score += Decimal("0.05")
    elif date_delta > 30:
        score -= Decimal("0.05")
    if is_split:
        score -= Decimal("0.05")
    score = max(Decimal("0.00"), min(Decimal("1.00"), score))
    return quantize_money(score)


def _find_best_subset_sum(
    target: Decimal,
    candidates: list[tuple[int, Decimal, int, bool, float]],
    *,
    tolerance: Decimal,
    max_parts: int,
) -> list[int] | None:
    """Find the best subset of size 2..max_parts whose Decimal sum is within tolerance of target.

    Each candidate tuple is: (item_index, amount, date_delta, ref_hit, vendor_sim).
    Uses exact Decimal branch-and-bound with suffix sum pruning.
    """
    n = len(candidates)
    if n < 2 or max_parts < 2:
        return None

    # Sort descending by amount for effective upper/lower bound pruning
    ordered = sorted(
        candidates,
        key=lambda c: (-c[1], not c[3], -c[4], c[2], c[0]),
    )
    amounts = [c[1] for c in ordered]
    upper_bound = target + tolerance
    lower_bound = target - tolerance

    suffix_sums = [Decimal("0")] * (n + 1)
    for i in range(n - 1, -1, -1):
        suffix_sums[i] = suffix_sums[i + 1] + amounts[i]

    best_key: tuple[Decimal, int, int, int, tuple[int, ...]] | None = None
    best_indices: list[int] | None = None
    chosen: list[int] = []

    def dfs(start: int, running_sum: Decimal) -> None:
        nonlocal best_key, best_indices

        if len(chosen) >= 2:
            diff = abs(running_sum - target)
            if diff <= tolerance:
                max_delta = max(ordered[pos][2] for pos in chosen)
                ref_hits = sum(1 for pos in chosen if ordered[pos][3])
                item_ids = tuple(sorted(ordered[pos][0] for pos in chosen))
                rank_key = (diff, len(chosen), -ref_hits, max_delta, item_ids)
                if best_key is None or rank_key < best_key:
                    best_key = rank_key
                    best_indices = [ordered[pos][0] for pos in chosen]

        if len(chosen) == max_parts or start >= n:
            return
        if running_sum + suffix_sums[start] < lower_bound:
            return

        for pos in range(start, n):
            next_sum = running_sum + amounts[pos]
            if next_sum > upper_bound:
                continue
            # Even taking all remaining items after pos cannot reach lower_bound
            if next_sum + suffix_sums[pos + 1] < lower_bound:
                continue
            chosen.append(pos)
            dfs(pos + 1, next_sum)
            chosen.pop()

    dfs(0, Decimal("0"))
    return best_indices


def reconcile(
    invoices: Sequence[Invoice],
    transactions: Sequence[BankTransaction],
    *,
    audit_config: AuditConfig | None = None,
    reconcile_config: ReconcileConfig | None = None,
) -> ReconciliationReport:
    """Audit invoices and reconcile them against bank/ledger transactions."""
    a_cfg = audit_config or AuditConfig()
    r_cfg = reconcile_config or ReconcileConfig()

    findings: list[AuditFinding] = list(audit_invoices(invoices, config=a_cfg))
    outflows, ignored_inflows = _extract_outflow_transactions(transactions, r_cfg.debit_sign_mode)

    unmatched_inv_indices: set[int] = set(range(len(invoices)))
    unmatched_tx_indices: set[int] = set(range(len(outflows)))
    matches: list[ReconciliationMatch] = []

    # Pass 1 & 2: Exact 1-to-1 matches (Pass 1 prioritizes explicit reference hits)
    exact_candidates: list[tuple[tuple[int, float, int, str, str], int, int, bool, float, int]] = []
    for inv_idx in unmatched_inv_indices:
        inv = invoices[inv_idx]
        if inv.total <= Decimal("0"):
            continue
        for tx_pos in unmatched_tx_indices:
            itx = outflows[tx_pos]
            if inv.currency != itx.tx.currency:
                continue
            if itx.payment_amount != inv.total:
                continue
            if not _in_date_window(inv, itx.tx, r_cfg):
                continue
            ref_hit, sim, delta = _pair_score(inv, itx.tx)
            if not ref_hit and sim < r_cfg.vendor_similarity_threshold:
                continue
            priority = (0 if ref_hit else 1, -sim, delta, inv.invoice_id, itx.tx.transaction_id)
            exact_candidates.append((priority, inv_idx, tx_pos, ref_hit, sim, delta))

    exact_candidates.sort(key=lambda item: item[0])
    for _, inv_idx, tx_pos, ref_hit, sim, delta in exact_candidates:
        if inv_idx not in unmatched_inv_indices or tx_pos not in unmatched_tx_indices:
            continue
        inv = invoices[inv_idx]
        itx = outflows[tx_pos]
        unmatched_inv_indices.remove(inv_idx)
        unmatched_tx_indices.remove(tx_pos)
        confidence = _compute_confidence(
            exact_amount=True, ref_hit=ref_hit, vendor_sim=sim, date_delta=delta
        )
        note = (
            "Exact reference + amount match"
            if ref_hit
            else f"Exact amount + vendor match ({sim:.2f})"
        )
        matches.append(
            ReconciliationMatch(
                match_type=MatchType.EXACT,
                invoice_ids=(inv.invoice_id,),
                transaction_ids=(itx.tx.transaction_id,),
                invoice_total=inv.total,
                transaction_total=itx.payment_amount,
                variance=Decimal("0.00"),
                date_delta_days=delta,
                confidence=confidence,
                notes=note,
            )
        )

    # Pass 3: 1-to-1 Tolerance window matches
    if r_cfg.amount_tolerance > Decimal("0"):
        tol_candidates: list[
            tuple[tuple[Decimal, int, float, int, str, str], int, int, bool, float, int]
        ] = []
        for inv_idx in unmatched_inv_indices:
            inv = invoices[inv_idx]
            if inv.total <= Decimal("0"):
                continue
            for tx_pos in unmatched_tx_indices:
                itx = outflows[tx_pos]
                if inv.currency != itx.tx.currency:
                    continue
                diff = abs(itx.payment_amount - inv.total)
                if diff == Decimal("0") or diff > r_cfg.amount_tolerance:
                    continue
                if not _in_date_window(inv, itx.tx, r_cfg):
                    continue
                ref_hit, sim, delta = _pair_score(inv, itx.tx)
                if not ref_hit and sim < r_cfg.vendor_similarity_threshold:
                    continue
                priority = (
                    diff,
                    0 if ref_hit else 1,
                    -sim,
                    delta,
                    inv.invoice_id,
                    itx.tx.transaction_id,
                )
                tol_candidates.append((priority, inv_idx, tx_pos, ref_hit, sim, delta))

        tol_candidates.sort(key=lambda item: item[0])
        for _, inv_idx, tx_pos, ref_hit, sim, delta in tol_candidates:
            if inv_idx not in unmatched_inv_indices or tx_pos not in unmatched_tx_indices:
                continue
            inv = invoices[inv_idx]
            itx = outflows[tx_pos]
            unmatched_inv_indices.remove(inv_idx)
            unmatched_tx_indices.remove(tx_pos)
            variance = quantize_money(itx.payment_amount - inv.total)
            confidence = _compute_confidence(
                exact_amount=False, ref_hit=ref_hit, vendor_sim=sim, date_delta=delta
            )
            matches.append(
                ReconciliationMatch(
                    match_type=MatchType.TOLERANCE,
                    invoice_ids=(inv.invoice_id,),
                    transaction_ids=(itx.tx.transaction_id,),
                    invoice_total=inv.total,
                    transaction_total=itx.payment_amount,
                    variance=variance,
                    date_delta_days=delta,
                    confidence=confidence,
                    notes=f"Matched within tolerance ({decimal_str(variance)} variance)",
                )
            )
            findings.append(
                AuditFinding(
                    code=FindingCode.AMOUNT_WITHIN_TOLERANCE,
                    severity=Severity.INFO,
                    invoice_id=inv.invoice_id,
                    transaction_id=itx.tx.transaction_id,
                    expected=inv.total,
                    actual=itx.payment_amount,
                    difference=variance,
                    message=(
                        f"Invoice {inv.invoice_id} matched to transaction {itx.tx.transaction_id} "
                        f"within tolerance: invoice {decimal_str(inv.total)}, "
                        f"paid {decimal_str(itx.payment_amount)} (variance {decimal_str(variance)})"
                    ),
                )
            )

    # Pass 4: Split-payment subset-sum matches (1 invoice -> 2..K transactions)
    if r_cfg.enable_split_payments and r_cfg.max_split_parts >= 2:
        ordered_invs = sorted(
            unmatched_inv_indices,
            key=lambda idx: (
                -invoices[idx].total,
                invoices[idx].issue_date,
                invoices[idx].invoice_id,
            ),
        )
        for inv_idx in ordered_invs:
            if inv_idx not in unmatched_inv_indices:
                continue
            inv = invoices[inv_idx]
            if inv.total <= Decimal("0"):
                continue

            tx_candidates: list[tuple[int, Decimal, int, bool, float]] = []
            for tx_pos in unmatched_tx_indices:
                itx = outflows[tx_pos]
                if inv.currency != itx.tx.currency:
                    continue
                if itx.payment_amount >= inv.total + r_cfg.amount_tolerance:
                    continue
                if not _in_date_window(inv, itx.tx, r_cfg):
                    continue
                ref_hit, sim, delta = _pair_score(inv, itx.tx)
                if not ref_hit and sim < r_cfg.vendor_similarity_threshold:
                    continue
                tx_candidates.append((tx_pos, itx.payment_amount, delta, ref_hit, sim))

            if len(tx_candidates) < 2:
                continue

            tx_candidates.sort(key=lambda c: (not c[3], -c[4], c[2], c[0]))
            bounded = tx_candidates[: r_cfg.max_split_candidates]
            subset = _find_best_subset_sum(
                inv.total,
                bounded,
                tolerance=r_cfg.amount_tolerance,
                max_parts=r_cfg.max_split_parts,
            )
            if subset is None:
                continue

            unmatched_inv_indices.remove(inv_idx)
            for tx_pos in subset:
                unmatched_tx_indices.remove(tx_pos)

            matched_txs = [
                outflows[pos] for pos in sorted(subset, key=lambda p: outflows[p].tx.date)
            ]
            tx_sum = quantize_money(sum((t.payment_amount for t in matched_txs), Decimal("0")))
            variance = quantize_money(tx_sum - inv.total)
            max_delta = max(abs((t.tx.date - inv.issue_date).days) for t in matched_txs)
            any_ref = any(
                transaction_references_invoice(
                    inv.invoice_id, t.tx.reference, t.tx.memo, t.tx.counterparty
                )
                for t in matched_txs
            )
            avg_sim = sum(
                vendor_similarity(inv.vendor, t.tx.counterparty) for t in matched_txs
            ) / len(matched_txs)
            confidence = _compute_confidence(
                exact_amount=(variance == Decimal("0")),
                ref_hit=any_ref,
                vendor_sim=avg_sim,
                date_delta=max_delta,
                is_split=True,
            )
            matches.append(
                ReconciliationMatch(
                    match_type=MatchType.SPLIT_PAYMENT,
                    invoice_ids=(inv.invoice_id,),
                    transaction_ids=tuple(t.tx.transaction_id for t in matched_txs),
                    invoice_total=inv.total,
                    transaction_total=tx_sum,
                    variance=variance,
                    date_delta_days=max_delta,
                    confidence=confidence,
                    notes=f"Split payment across {len(matched_txs)} transactions",
                )
            )
            if variance != Decimal("0"):
                findings.append(
                    AuditFinding(
                        code=FindingCode.AMOUNT_WITHIN_TOLERANCE,
                        severity=Severity.INFO,
                        invoice_id=inv.invoice_id,
                        expected=inv.total,
                        actual=tx_sum,
                        difference=variance,
                        message=(
                            f"Split payment for invoice {inv.invoice_id} matched within tolerance "
                            f"(variance {decimal_str(variance)})"
                        ),
                    )
                )

    # Pass 5: Consolidated/batch payment subset-sum matches (2..K invoices -> 1 transaction)
    if r_cfg.enable_batch_payments and r_cfg.max_split_parts >= 2:
        ordered_txs = sorted(
            unmatched_tx_indices,
            key=lambda pos: (
                -outflows[pos].payment_amount,
                outflows[pos].tx.date,
                outflows[pos].tx.transaction_id,
            ),
        )
        for tx_pos in ordered_txs:
            if tx_pos not in unmatched_tx_indices:
                continue
            itx = outflows[tx_pos]

            inv_candidates: list[tuple[int, Decimal, int, bool, float]] = []
            for inv_idx in unmatched_inv_indices:
                inv = invoices[inv_idx]
                if inv.total <= Decimal("0") or inv.currency != itx.tx.currency:
                    continue
                if inv.total >= itx.payment_amount + r_cfg.amount_tolerance:
                    continue
                if not _in_date_window(inv, itx.tx, r_cfg):
                    continue
                ref_hit, sim, delta = _pair_score(inv, itx.tx)
                if not ref_hit and sim < r_cfg.vendor_similarity_threshold:
                    continue
                inv_candidates.append((inv_idx, inv.total, delta, ref_hit, sim))

            if len(inv_candidates) < 2:
                continue

            inv_candidates.sort(key=lambda c: (not c[3], -c[4], c[2], c[0]))
            bounded = inv_candidates[: r_cfg.max_split_candidates]
            subset = _find_best_subset_sum(
                itx.payment_amount,
                bounded,
                tolerance=r_cfg.amount_tolerance,
                max_parts=r_cfg.max_split_parts,
            )
            if subset is None:
                continue

            unmatched_tx_indices.remove(tx_pos)
            for inv_idx in subset:
                unmatched_inv_indices.remove(inv_idx)

            matched_invs = [
                invoices[idx] for idx in sorted(subset, key=lambda i: invoices[i].issue_date)
            ]
            inv_sum = quantize_money(sum((inv.total for inv in matched_invs), Decimal("0")))
            variance = quantize_money(itx.payment_amount - inv_sum)
            max_delta = max(abs((itx.tx.date - inv.issue_date).days) for inv in matched_invs)
            any_ref = any(
                transaction_references_invoice(
                    inv.invoice_id, itx.tx.reference, itx.tx.memo, itx.tx.counterparty
                )
                for inv in matched_invs
            )
            avg_sim = sum(
                vendor_similarity(inv.vendor, itx.tx.counterparty) for inv in matched_invs
            ) / len(matched_invs)
            confidence = _compute_confidence(
                exact_amount=(variance == Decimal("0")),
                ref_hit=any_ref,
                vendor_sim=avg_sim,
                date_delta=max_delta,
                is_split=True,
            )
            matches.append(
                ReconciliationMatch(
                    match_type=MatchType.BATCH_PAYMENT,
                    invoice_ids=tuple(inv.invoice_id for inv in matched_invs),
                    transaction_ids=(itx.tx.transaction_id,),
                    invoice_total=inv_sum,
                    transaction_total=itx.payment_amount,
                    variance=variance,
                    date_delta_days=max_delta,
                    confidence=confidence,
                    notes=f"Consolidated payment covering {len(matched_invs)} invoices",
                )
            )
            if variance != Decimal("0"):
                findings.append(
                    AuditFinding(
                        code=FindingCode.AMOUNT_WITHIN_TOLERANCE,
                        severity=Severity.INFO,
                        related_invoice_ids=tuple(inv.invoice_id for inv in matched_invs),
                        transaction_id=itx.tx.transaction_id,
                        expected=inv_sum,
                        actual=itx.payment_amount,
                        difference=variance,
                        message=(
                            f"Consolidated payment {itx.tx.transaction_id} matched "
                            f"{len(matched_invs)} invoices within tolerance "
                            f"(variance {decimal_str(variance)})"
                        ),
                    )
                )

    # Pass 6: Unmatched items and currency mismatch diagnostics
    unmatched_invs = tuple(invoices[i] for i in sorted(unmatched_inv_indices))
    unmatched_txs = tuple(outflows[p].tx for p in sorted(unmatched_tx_indices))

    for inv in unmatched_invs:
        # Check if an unmatched transaction matches vendor+amount+date but differs in currency
        for tx_pos in sorted(unmatched_tx_indices):
            itx = outflows[tx_pos]
            if inv.currency != itx.tx.currency and _in_date_window(inv, itx.tx, r_cfg):
                ref_hit, sim, _ = _pair_score(inv, itx.tx)
                if (ref_hit or sim >= r_cfg.vendor_similarity_threshold) and abs(
                    itx.payment_amount - inv.total
                ) <= r_cfg.amount_tolerance:
                    findings.append(
                        AuditFinding(
                            code=FindingCode.CURRENCY_MISMATCH,
                            severity=Severity.WARNING,
                            invoice_id=inv.invoice_id,
                            transaction_id=itx.tx.transaction_id,
                            expected=inv.total,
                            actual=itx.payment_amount,
                            message=(
                                f"Currency mismatch between invoice {inv.invoice_id} "
                                f"({inv.currency}) and transaction "
                                f"{itx.tx.transaction_id} ({itx.tx.currency})"
                            ),
                        )
                    )
                    break

        findings.append(
            AuditFinding(
                code=FindingCode.UNMATCHED_INVOICE,
                severity=Severity.WARNING,
                invoice_id=inv.invoice_id,
                expected=inv.total,
                message=(
                    f"Unmatched invoice {inv.invoice_id} ({inv.vendor}, "
                    f"{inv.issue_date.isoformat()}, {decimal_str(inv.total)} {inv.currency})"
                ),
            )
        )

    for tx_pos in sorted(unmatched_tx_indices):
        itx = outflows[tx_pos]
        findings.append(
            AuditFinding(
                code=FindingCode.UNMATCHED_TRANSACTION,
                severity=Severity.WARNING,
                transaction_id=itx.tx.transaction_id,
                actual=itx.payment_amount,
                message=(
                    f"Unmatched transaction {itx.tx.transaction_id} ({itx.tx.counterparty}, "
                    f"{itx.tx.date.isoformat()}, "
                    f"{decimal_str(itx.payment_amount)} {itx.tx.currency})"
                ),
            )
        )

    inv_total = quantize_money(sum((inv.total for inv in invoices), Decimal("0")))
    tx_total = quantize_money(sum((itx.payment_amount for itx in outflows), Decimal("0")))
    matched_inv_total = quantize_money(sum((m.invoice_total for m in matches), Decimal("0")))
    matched_tx_total = quantize_money(sum((m.transaction_total for m in matches), Decimal("0")))
    unmatched_inv_total = quantize_money(sum((inv.total for inv in unmatched_invs), Decimal("0")))
    unmatched_tx_total = quantize_money(
        sum((outflows[p].payment_amount for p in sorted(unmatched_tx_indices)), Decimal("0"))
    )

    return ReconciliationReport(
        invoices_total_count=len(invoices),
        transactions_total_count=len(outflows),
        invoices_total_amount=inv_total,
        transactions_total_amount=tx_total,
        matched_invoice_amount=matched_inv_total,
        matched_transaction_amount=matched_tx_total,
        unmatched_invoice_amount=unmatched_inv_total,
        unmatched_transaction_amount=unmatched_tx_total,
        matches=tuple(matches),
        unmatched_invoices=unmatched_invs,
        unmatched_transactions=unmatched_txs,
        findings=tuple(findings),
        audit_only=False,
        ignored_inflows_count=ignored_inflows,
    )
