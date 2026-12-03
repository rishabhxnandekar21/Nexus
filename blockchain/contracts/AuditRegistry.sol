// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title Nexus AuditRegistry (Merkle Batch Edition)
/// @notice Anchors SHA-256 Merkle Roots of off-chain audit log batches.
///         Zero PII is ever stored on-chain.
contract AuditRegistry {
    struct MerkleBatch {
        bytes32 merkleRoot;
        uint256 fromSeq;
        uint256 toSeq;
        string agencySummary;
        uint256 timestamp;
        address submitter;
    }

    mapping(bytes32 => MerkleBatch) public batches;
    bytes32[] public batchRoots;

    event MerkleBatchAnchored(
        bytes32 indexed merkleRoot,
        uint256 fromSeq,
        uint256 toSeq,
        string agencySummary,
        uint256 timestamp,
        address indexed submitter
    );

    function recordMerkleBatch(
        bytes32 merkleRoot,
        uint256 fromSeq,
        uint256 toSeq,
        string calldata agencySummary
    ) external {
        require(batches[merkleRoot].timestamp == 0, "Batch root already anchored");
        batches[merkleRoot] = MerkleBatch({
            merkleRoot: merkleRoot,
            fromSeq: fromSeq,
            toSeq: toSeq,
            agencySummary: agencySummary,
            timestamp: block.timestamp,
            submitter: msg.sender
        });
        batchRoots.push(merkleRoot);
        emit MerkleBatchAnchored(merkleRoot, fromSeq, toSeq, agencySummary, block.timestamp, msg.sender);
    }

    function verifyMerkleProof(
        bytes32 root,
        bytes32 leaf,
        bytes32[] calldata proof
    ) external view returns (bool) {
        if (batches[root].timestamp == 0) return false;
        bytes32 computed = leaf;
        for (uint256 i = 0; i < proof.length; i++) {
            bytes32 sibling = proof[i];
            if (computed <= sibling) {
                computed = sha256(abi.encodePacked(computed, sibling));
            } else {
                computed = sha256(abi.encodePacked(sibling, computed));
            }
        }
        return computed == root;
    }

    function batchCount() external view returns (uint256) {
        return batchRoots.length;
    }
}
