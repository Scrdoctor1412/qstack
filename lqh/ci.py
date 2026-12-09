"""Export gate evidence for an exact commit and check it in CI."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re

from . import evidence as proof, state
from .repository import LqhError, git

VERSION = 2
OBJECT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
KEY_VARIABLE = "LQH_CI_SIGNING_KEY"


def repository_name(value):
    if not isinstance(value, str) or not REPOSITORY.fullmatch(value):
        raise LqhError("Use a repository name in owner/repo form")
    return value.casefold()


def signing_key():
    key = os.environ.get(KEY_VARIABLE, "").encode()
    if key and len(key) < 32:
        raise LqhError(f"{KEY_VARIABLE} must contain at least 32 bytes")
    return key


def signature(evidence, key):
    body = json.dumps(evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def export(root, task, target, args):
    if not task["contract"]:
        raise LqhError("Record an acceptance contract before exporting CI evidence")
    head_tree = git(root, "rev-parse", f'{target["head"]}^{{tree}}').decode().strip()
    if head_tree != target["tree"]:
        raise LqhError("Commit the candidate and record check and review evidence for that commit before export")
    status = state.current_status(root, task, target)
    if not task["evidence"].get(target["fingerprint"]):
        raise LqhError("No check or review is recorded for this commit. Rerun after committing")
    evidence = {
        "schema": VERSION, "repository": repository_name(args.repository),
        "issuer": state.identifier(args.issuer), "task": task["id"],
        "commit": target["head"], "base": target["base"], "tree": target["tree"],
        "fingerprint": target["fingerprint"], "contract_hash": target["contract_hash"],
        "tier": status["tier"], "status": status["status"], "missing": status["missing"],
        "knowledge_hash": target["knowledge_hash"], "review_providers": status["providers"],
        "device_builds": {name: result["build_hash"] for name, result in status["device_results"].items()},
    }
    key = signing_key()
    envelope = {"evidence": evidence, "signature": signature(evidence, key) if key else None}
    with Path(args.file).open("x", encoding="utf-8") as stream:
        json.dump(envelope, stream, ensure_ascii=True, indent=2)
        stream.write("\n")
    return {"file": args.file, "commit": evidence["commit"], "status": evidence["status"], "signed": bool(key)}


def validated_evidence(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("evidence"), dict):
        raise LqhError("Invalid CI evidence envelope")
    evidence = raw["evidence"]
    if type(evidence.get("schema")) is not int or evidence["schema"] not in (1, VERSION):
        raise LqhError("Unsupported CI evidence schema")
    for field in ("commit", "base", "tree", "fingerprint", "contract_hash"):
        pattern = OBJECT_ID if field in ("commit", "base", "tree") else DIGEST
        if not isinstance(evidence.get(field), str) or not pattern.fullmatch(evidence[field]):
            raise LqhError(f"Invalid CI evidence field {field}")
    for field in ("task", "issuer"):
        state.identifier(evidence.get(field))
    repository_name(evidence.get("repository"))
    if (evidence.get("status") not in ("PASS", "PENDING", "BLOCKED")
            or evidence.get("tier") not in tuple(state.TIERS)
            or not isinstance(evidence.get("missing"), list)
            or not all(isinstance(reason, str) for reason in evidence["missing"])
            or (evidence["status"] == "PASS" and evidence["missing"])):
        raise LqhError("Invalid CI gate status")
    if evidence["schema"] == VERSION:
        knowledge = evidence.get("knowledge_hash")
        if knowledge is not None and (not isinstance(knowledge, str) or not DIGEST.fullmatch(knowledge)):
            raise LqhError("Invalid project knowledge digest")
        providers = evidence.get("review_providers")
        if not isinstance(providers, list) or any(item not in proof.PROVIDERS for item in providers):
            raise LqhError("Invalid CI review providers")
        builds = evidence.get("device_builds", {})
        if not isinstance(builds, dict):
            raise LqhError("Invalid CI device builds")
        for name, build in builds.items():
            state.identifier(name)
            if not isinstance(build, str) or not proof.BUILD_HASH.fullmatch(build):
                raise LqhError("Invalid CI device build hash")
    return evidence


def gate(args):
    raw = state.payload_json(args.file)
    evidence = validated_evidence(raw)
    target_repo = repository_name(args.repository or os.environ.get("GITHUB_REPOSITORY"))
    target_sha = args.commit or os.environ.get("GITHUB_SHA")
    if not isinstance(target_sha, str) or not OBJECT_ID.fullmatch(target_sha):
        raise LqhError("Pass a full expected commit SHA or run with GITHUB_SHA")
    expected_issuer = state.identifier(args.issuer)
    contract_hash = args.contract_hash or os.environ.get("LQH_CI_CONTRACT_HASH")
    target_base = args.base or os.environ.get("LQH_CI_BASE")
    min_tier = args.min_tier or os.environ.get("LQH_CI_MIN_TIER")
    if contract_hash and not DIGEST.fullmatch(contract_hash):
        raise LqhError("Expected contract hash must be a SHA-256 digest")
    if target_base and not OBJECT_ID.fullmatch(target_base):
        raise LqhError("Expected base must be a full Git object ID")
    if min_tier and min_tier not in state.TIERS:
        raise LqhError("Expected minimum tier must be fast, standard or deep")
    key = signing_key()
    mac = raw.get("signature")
    signature_valid = bool(key and isinstance(mac, str) and DIGEST.fullmatch(mac)
                           and hmac.compare_digest(mac, signature(evidence, key)))
    problems = []
    if evidence["repository"].casefold() != target_repo:
        problems.append("Repository does not match")
    if evidence["commit"] != target_sha:
        problems.append("Commit does not match")
    if evidence["issuer"] != expected_issuer:
        problems.append("Issuer does not match")
    if not target_base:
        problems.append("An expected review base is required for acceptance")
    elif evidence["base"] != target_base:
        problems.append("Review base does not match")
    if not min_tier:
        problems.append("An expected minimum tier is required for acceptance")
    elif state.TIERS[evidence["tier"]][0] < state.TIERS[min_tier][0]:
        problems.append("Evidence tier is below the expected minimum")
    if not contract_hash:
        problems.append("An expected contract hash is required for acceptance")
    if contract_hash and evidence["contract_hash"] != contract_hash:
        problems.append("Contract hash does not match")
    if not signature_valid:
        problems.append("Trusted signature is missing or invalid")
    if evidence["schema"] != VERSION:
        problems.append("Evidence predates the current gate policy")
    if evidence["status"] != "PASS":
        problems.append("Recorded gate is " + evidence["status"])
    elif evidence["tier"] == "deep" and len(set(evidence.get("review_providers", []))) < 2:
        problems.append("Deep PASS needs two recorded review providers")
    accepted = not problems
    summary = {"mode": args.mode, "accepted": accepted, "signature_valid": signature_valid,
               "repository": target_repo, "commit": target_sha, "recorded_status": evidence["status"],
               "recorded_base": evidence["base"], "recorded_tier": evidence["tier"], "problems": problems}
    return summary, (2 if args.mode == "enforce" and not accepted else 0)
