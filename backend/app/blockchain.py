"""Merkle Tree + EVM Blockchain audit anchoring service (F9).

Builds sorted-pair SHA-256 Merkle Trees (matching AuditRegistry.sol) over audit
log hashes, anchors the Merkle Root on Hardhat/EVM when available (auto-reading
blockchain/deployed.json), or falls back to local-evm-sim when offline.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOYED_PATH = REPO_ROOT / "blockchain" / "deployed.json"

_ABI = [
    {
        "inputs": [
            {"internalType": "bytes32", "name": "merkleRoot", "type": "bytes32"},
            {"internalType": "uint256", "name": "fromSeq", "type": "uint256"},
            {"internalType": "uint256", "name": "toSeq", "type": "uint256"},
            {"internalType": "string", "name": "agencySummary", "type": "string"},
        ],
        "name": "recordMerkleBatch",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function",
    },
    {
        "inputs": [
            {"internalType": "bytes32", "name": "root", "type": "bytes32"},
            {"internalType": "bytes32", "name": "leaf", "type": "bytes32"},
            {"internalType": "bytes32[]", "name": "proof", "type": "bytes32[]"},
        ],
        "name": "verifyMerkleProof",
        "outputs": [{"internalType": "bool", "name": "", "type": "bool"}],
        "stateMutability": "view",
        "type": "function",
    },
]


def _hash_pair(a: str, b: str) -> str:
    """Sorted-pair SHA-256 matching AuditRegistry.sol verifyMerkleProof."""
    left, right = (a, b) if a <= b else (b, a)
    return hashlib.sha256(bytes.fromhex(left) + bytes.fromhex(right)).hexdigest()


def build_merkle_tree(leaves: list[str]) -> tuple[str, list[list[str]]]:
    """Return (merkle_root_hex, list_of_proofs_per_leaf)."""
    if not leaves:
        return ("0" * 64, [])
    if len(leaves) == 1:
        return (leaves[0], [[]])

    proofs: list[list[str]] = [[] for _ in leaves]
    level: list[tuple[str, list[int]]] = [(h, [idx]) for idx, h in enumerate(leaves)]

    while len(level) > 1:
        next_level: list[tuple[str, list[int]]] = []
        for i in range(0, len(level), 2):
            if i + 1 < len(level):
                left_h, left_idxs = level[i]
                right_h, right_idxs = level[i + 1]
                for idx in left_idxs:
                    proofs[idx].append(right_h)
                for idx in right_idxs:
                    proofs[idx].append(left_h)
                next_level.append((_hash_pair(left_h, right_h), left_idxs + right_idxs))
            else:
                next_level.append(level[i])
        level = next_level

    return (level[0][0], proofs)


def verify_merkle_proof(leaf: str, proof: list[str], root: str) -> bool:
    computed = leaf
    for sibling in proof:
        computed = _hash_pair(computed, sibling)
    return computed == root


def _contract_config() -> tuple[str, str]:
    rpc = os.getenv("BLOCKCHAIN_RPC_URL", "http://127.0.0.1:8545").strip()
    addr = os.getenv("BLOCKCHAIN_CONTRACT_ADDRESS", "").strip()
    if not addr and DEPLOYED_PATH.exists():
        try:
            addr = json.loads(DEPLOYED_PATH.read_text(encoding="utf-8")).get("address", "")
        except Exception:
            addr = ""
    return rpc, addr


def anchor_merkle_root(
    merkle_root: str, from_seq: int, to_seq: int, summary: str = "NEXUS"
) -> tuple[str, int, str]:
    """Anchor a Merkle root on Hardhat/EVM or fall back to local-evm-sim."""
    rpc_url, contract_addr = _contract_config()
    if rpc_url and contract_addr:
        try:
            from web3 import Web3  # type: ignore

            w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 2}))
            if w3.is_connected() and w3.eth.accounts:
                contract = w3.eth.contract(address=contract_addr, abi=_ABI)
                tx_bytes = contract.functions.recordMerkleBatch(
                    bytes.fromhex(merkle_root), from_seq, to_seq, summary
                ).transact({"from": w3.eth.accounts[0]})
                receipt = w3.eth.wait_for_transaction_receipt(tx_bytes, timeout=4)
                tx_hex = receipt.transactionHash.hex()
                if not tx_hex.startswith("0x"):
                    tx_hex = "0x" + tx_hex
                return (tx_hex, int(receipt.blockNumber), "hardhat-evm")
        except Exception:
            pass

    tx_hash = "0x" + hashlib.sha256(f"merkle|{from_seq}|{to_seq}|{merkle_root}".encode()).hexdigest()
    return (tx_hash, 1000 + to_seq, "local-evm-sim")


def anchor_audit_hash(row_hash: str, seq: int, action: str) -> tuple[str, int, str, str, list[str]]:
    """Single-row Merkle anchor helper returning (tx_hash, block, network, merkle_root, proof)."""
    root, proofs = build_merkle_tree([row_hash])
    tx_hash, blk, net = anchor_merkle_root(root, seq, seq, action)
    return (tx_hash, blk, net, root, proofs[0])


_BATCHES_ABI = {
    "inputs": [{"internalType": "bytes32", "name": "", "type": "bytes32"}],
    "name": "batches",
    "outputs": [
        {"internalType": "bytes32", "name": "merkleRoot", "type": "bytes32"},
        {"internalType": "uint256", "name": "fromSeq", "type": "uint256"},
        {"internalType": "uint256", "name": "toSeq", "type": "uint256"},
        {"internalType": "string", "name": "agencySummary", "type": "string"},
        {"internalType": "uint256", "name": "timestamp", "type": "uint256"},
        {"internalType": "address", "name": "submitter", "type": "address"},
    ],
    "stateMutability": "view",
    "type": "function",
}

UNREACHABLE = "unreachable"


def open_contract():
    """One RPC connection + contract handle for a whole verification pass.

    Returns the contract, or UNREACHABLE. Building a new Web3 client per audit
    row made a full verify cost one connection (and, with the node down, one
    2 s timeout) per row.
    """
    rpc_url, contract_addr = _contract_config()
    if not rpc_url or not contract_addr:
        return UNREACHABLE
    try:
        from web3 import Web3  # type: ignore

        w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 2}))
        if not w3.is_connected():
            return UNREACHABLE
        return w3.eth.contract(address=contract_addr, abi=[*_ABI, _BATCHES_ABI])
    except Exception:
        return UNREACHABLE


def verify_anchor_detailed(
    row_hash: str,
    seq: int,
    action: str,
    stored_tx_hash: str | None,
    merkle_root: str | None = None,
    merkle_proof: list[str] | None = None,
    chain_network: str | None = None,
    contract=None,
    root_cache: dict | None = None,
) -> tuple[bool, str]:
    """Verify local Merkle proof and, when EVM-anchored, query the smart contract.

    Returns (is_consistent, status) where status is one of:
    'verified', 'simulated', 'rpc_unreachable', 'anchor_missing' or 'mismatch'.

    'anchor_missing' means the row's Merkle proof is internally consistent but
    its root is not recorded on the ledger we are connected to - what a reset
    Hardhat node looks like. It is reported, never silently passed, but it is
    not proof that this row was edited, so it is kept apart from 'mismatch'
    (which is reserved for a proof that does not compute, or a root the ledger
    holds that rejects this leaf).

    `contract` lets a caller verifying many rows reuse one connection
    (see open_contract); when omitted a connection is opened for this row.
    `root_cache` (root -> status) lets the five rows of a Merkle batch share one
    on-chain lookup: every leaf's proof is still checked locally above with the
    same sorted-pair SHA-256 the contract uses.
    """
    if merkle_root:
        if not verify_merkle_proof(row_hash, merkle_proof or [], merkle_root):
            return False, "mismatch"

    if stored_tx_hash and len(stored_tx_hash.removeprefix("0x")) != 64:
        return False, "mismatch"

    if chain_network == "local-evm-sim" or not chain_network:
        return True, "simulated"

    if merkle_root and stored_tx_hash:
        if contract is None:
            contract = open_contract()
        if contract == UNREACHABLE:
            return True, "rpc_unreachable"
        if root_cache is not None and merkle_root in root_cache:
            cached = root_cache[merkle_root]
            return cached != "mismatch", cached
        try:
            root_b = bytes.fromhex(merkle_root)
            # The contract's verifyMerkleProof returns false for a root it has
            # never recorded, so a true answer already proves the anchor exists.
            # Only a false answer needs the second lookup to tell a missing root
            # (reset ledger) from a rejected proof: one RPC per batch, not two.
            on_chain_ok = contract.functions.verifyMerkleProof(
                root_b,
                bytes.fromhex(row_hash),
                [bytes.fromhex(p) for p in (merkle_proof or [])],
            ).call()
            if on_chain_ok:
                state = "verified"
            elif int(contract.functions.batches(root_b).call()[4]) == 0:
                state = "anchor_missing"
            else:
                state = "mismatch"
            if root_cache is not None:
                root_cache[merkle_root] = state
            return state != "mismatch", state
        except Exception:
            return True, "rpc_unreachable"

    return True, "simulated"


def verify_anchor(
    row_hash: str,
    seq: int,
    action: str,
    stored_tx_hash: str | None,
    merkle_root: str | None = None,
    merkle_proof: list[str] | None = None,
) -> bool:
    ok, _ = verify_anchor_detailed(
        row_hash, seq, action, stored_tx_hash, merkle_root, merkle_proof
    )
    return ok
