"""Append-only, SHA-256 hash-chained audit log.

Shared file. This is the one piece whose failure is invisible on screen - a
broken chain looks exactly like a working one until someone verifies it - which
is why it is also the only thing in the project with a pytest.

The payload format is copied character for character from CLAUDE.md Section 5.
Do not reformat it, do not reorder the fields, do not "tidy" the separators:
verify_chain has to rebuild a byte-identical string years of rows later, and
any change here silently invalidates every row already written.
"""

import hashlib
import json
from datetime import datetime, timezone

from fastapi import Depends, Request
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_admin
from app.blockchain import (
    anchor_audit_hash,
    anchor_merkle_root,
    build_merkle_tree,
    open_contract,
    verify_anchor_detailed,
)
from app.database import get_db
from app.models import AuditLog, User

GENESIS_PREV_HASH = "0" * 64

# Any 64-bit constant works; it only has to be the same in every process that
# writes a row. Chosen once and never changed.
_SEQ_LOCK_KEY = 8_615_294_301_776_113


def compute_hash(
    seq: int,
    user_id: int | None,
    action: str,
    resource_type: str | None,
    resource_id: str | None,
    timestamp: datetime,
    details: dict,
    prev_hash: str,
) -> str:
    """The chain hash for one row. CLAUDE.md Section 5, verbatim."""
    payload = (
        f"{seq}|{user_id}|{action}|{resource_type}|{resource_id}|"
        f"{timestamp.isoformat()}|{json.dumps(details, sort_keys=True)}|{prev_hash}"
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def write_audit(
    db: Session,
    user: User | None,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    details: dict | None = None,
) -> AuditLog:
    """Append one row to the chain.

    Flushes but does not commit - the caller owns the transaction, which is what
    lets the test wrap a whole chain in one rollback.
    """
    details = details or {}

    # Two concurrent requests reading max(seq) at the same time would both write
    # the same seq: one hits the unique constraint, or worse the chain forks.
    # A transaction-scoped advisory lock serialises just this read-then-write.
    # It costs nothing at demo scale and the alternative failure is invisible.
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _SEQ_LOCK_KEY})

    last = db.execute(
        select(AuditLog).order_by(AuditLog.seq.desc()).limit(1)
    ).scalar_one_or_none()
    seq = 1 if last is None else last.seq + 1
    prev_hash = GENESIS_PREV_HASH if last is None else last.hash

    # Naive UTC, set here rather than by Postgres. models.py explains why: the
    # hash embeds timestamp.isoformat(), so the value in the hash has to be
    # exactly the value stored, and a timestamptz can come back rendered in a
    # different session timezone on the other machine.
    timestamp = datetime.now(timezone.utc).replace(tzinfo=None)

    row_hash = compute_hash(
        seq, user.id if user else None, action, resource_type,
        resource_id, timestamp, details, prev_hash,
    )
    tx_hash, block_number, chain_network, merkle_root, merkle_proof = anchor_audit_hash(
        row_hash, seq, action
    )

    row = AuditLog(
        seq=seq,
        user_id=user.id if user else None,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details,
        timestamp=timestamp,
        prev_hash=prev_hash,
        hash=row_hash,
        tx_hash=tx_hash,
        block_number=block_number,
        chain_network=chain_network,
        merkle_root=merkle_root,
        merkle_proof=merkle_proof,
    )
    db.add(row)
    db.flush()

    # Multi-row Merkle batching: every 5 rows, build a shared Merkle tree over
    # the batch and anchor one Merkle root on-chain for all 5 rows.
    unbatched = (
        db.execute(
            select(AuditLog)
            .where(AuditLog.seq > max(0, seq - 5), AuditLog.seq <= seq)
            .order_by(AuditLog.seq)
        )
        .scalars()
        .all()
    )
    if len(unbatched) == 5 and seq % 5 == 0:
        leaves = [r.hash for r in unbatched]
        batch_root, proofs = build_merkle_tree(leaves)
        b_tx, b_blk, b_net = anchor_merkle_root(
            batch_root, unbatched[0].seq, unbatched[-1].seq, f"BATCH_{unbatched[0].seq}_{unbatched[-1].seq}"
        )
        for r, proof in zip(unbatched, proofs):
            r.merkle_root = batch_root
            r.merkle_proof = proof
            r.tx_hash = b_tx
            r.block_number = b_blk
            r.chain_network = b_net
        db.flush()

    return row


def verify_chain_detailed(db: Session) -> dict:
    """Recompute every hash in seq order and classify on-chain anchor status.

    `valid` / `broken_at_seq` answer one question only: has any row been edited,
    reordered or deleted (hash chain + Merkle proof). Ledger availability is
    reported separately, because a reset local Hardhat node used to surface here
    as "chain broken at seq 1" - a false accusation of tampering.
    """
    rows = db.execute(select(AuditLog).order_by(AuditLog.seq)).scalars().all()

    expected_prev = GENESIS_PREV_HASH
    checked = 0
    counts = {"verified": 0, "simulated": 0, "rpc_unreachable": 0, "anchor_missing": 0}
    first_missing: int | None = None
    first_verified: int | None = None
    missing_seqs: list[int] = []
    contract = None  # opened lazily, once, on the first EVM-anchored row
    root_cache: dict[str, str] = {}  # one ledger lookup per Merkle batch root

    def result(valid: bool, broken_at: int | None, status: str) -> dict:
        return {
            "valid": valid,
            "broken_at_seq": broken_at,
            "checked": checked,
            "on_chain_status": status,
            "on_chain_verified": counts["verified"],
            "on_chain_simulated": counts["simulated"],
            "on_chain_unreachable": counts["rpc_unreachable"],
            "on_chain_anchor_missing": counts["anchor_missing"],
            "first_anchor_missing_seq": first_missing,
        }

    for row in rows:
        checked += 1
        if row.prev_hash != expected_prev:
            return result(False, row.seq, "mismatch")
        if compute_hash(
            row.seq, row.user_id, row.action, row.resource_type,
            row.resource_id, row.timestamp, row.details, row.prev_hash,
        ) != row.hash:
            return result(False, row.seq, "mismatch")
        if contract is None and row.chain_network not in (None, "local-evm-sim"):
            contract = open_contract()
        anchor_ok, anchor_state = verify_anchor_detailed(
            row.hash,
            row.seq,
            row.action,
            row.tx_hash,
            row.merkle_root,
            row.merkle_proof,
            row.chain_network,
            contract=contract,
            root_cache=root_cache,
        )
        if not anchor_ok:
            return result(False, row.seq, "mismatch")
        counts[anchor_state] = counts.get(anchor_state, 0) + 1
        if anchor_state == "anchor_missing":
            if first_missing is None:
                first_missing = row.seq
            missing_seqs.append(row.seq)
        elif anchor_state == "verified" and first_verified is None:
            first_verified = row.seq
        expected_prev = row.hash

    # A missing anchor BEFORE the connected ledger's first verified anchor is
    # what a reset node looks like. A missing anchor AFTER it cannot be a reset -
    # that ledger was live and recording then - so it is treated as tampering:
    # it is exactly the trace a "rewrite rows and recompute every later hash"
    # attack leaves behind.
    if first_verified is not None:
        forged = [s for s in missing_seqs if s > first_verified]
        if forged:
            return result(False, forged[0], "mismatch")

    if counts["anchor_missing"] > 0:
        overall = "anchor_missing"
    elif counts["rpc_unreachable"] > 0:
        overall = "rpc_unreachable"
    elif counts["verified"] > 0:
        overall = "verified"
    else:
        overall = "simulated"
    return result(True, None, overall)


def verify_chain(db: Session) -> dict:
    """Recompute every hash in seq order and report the first mismatch.

    Catches three things: a row whose contents were edited, a row whose stored
    hash was edited to match tampered contents, and a row deleted from the
    middle - the next row's prev_hash then points at a hash that is no longer
    its predecessor's.
    """
    res = verify_chain_detailed(db)
    return {
        "valid": res["valid"],
        "broken_at_seq": res["broken_at_seq"],
        "checked": res["checked"],
    }


def chain_length(db: Session) -> int:
    """Row count, for a stats page that should not pull the whole chain."""
    return db.execute(select(func.count()).select_from(AuditLog)).scalar_one()


def audited(action: str, resource_type: str | None = None, *, admin: bool = False):
    """Route dependency that resolves the caller and logs the access.

    Used in place of Depends(get_current_user), so a route physically cannot
    read graph data without writing a row - KICKOFF W1-5 and PRD F2. It commits
    the row itself: an access that then 500s is still an access, and the log is
    of attempts, not of successes.
    """
    resolve_user = require_admin if admin else get_current_user

    def dependency(
        request: Request,
        user: User = Depends(resolve_user),
        db: Session = Depends(get_db),
    ) -> User:
        params = dict(request.query_params)
        resource_id = next(
            (str(v) for k, v in request.path_params.items() if k.endswith("id")),
            None,
        )
        write_audit(
            db, user, action, resource_type, resource_id,
            {"path": request.url.path, "query": params},
        )
        db.commit()
        return user

    return dependency
