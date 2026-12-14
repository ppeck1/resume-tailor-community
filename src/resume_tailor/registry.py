"""Verify curated evidence and current approval using a private local registry."""

from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path, PureWindowsPath
import re

from pydantic import AwareDatetime, Field

from typing import Literal

from .contracts import (Candidate, Contract, Credential, Digest, Evidence, Id, Identity, Line,
                        canonical_json_bytes, subject_matches_excerpt)


class SourceBinding(Contract):
    path: Line
    kind: Literal["retained_text", "candidate_attestation"]


class FactApproval(Contract):
    version: Digest
    status: Literal["approved", "review", "revoked"]
    actor: Line
    reviewed_at: AwareDatetime


class EvidenceRegistry(Contract):
    schema_version: Literal["1.0"]
    candidate_id: Id
    revision: int = Field(ge=1)
    identity: FactApproval
    sources: dict[Id, SourceBinding]
    roles: dict[Id, FactApproval]
    evidence: dict[Id, FactApproval]
    credentials: dict[Id, FactApproval] = Field(default_factory=dict)


LINE_SPAN = re.compile(r"line ([1-9][0-9]{0,7})(?:-([1-9][0-9]{0,7}))?")
MAX_SOURCE_BYTES = 2_000_000


@contextmanager
def freeze_registry(path: Path):
    """Hold a Windows read-only handle that denies concurrent write and replacement."""
    if os.name != "nt":
        yield
        return

    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    open_file.restype = wintypes.HANDLE
    close_file = kernel.CloseHandle
    close_file.argtypes = (wintypes.HANDLE,)
    close_file.restype = wintypes.BOOL

    generic_read, file_share_read, open_existing = 0x80000000, 1, 3
    handle = open_file(str(path.resolve(strict=True)), generic_read, file_share_read,
                       None, open_existing, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY)
    except OSError:
        close_file(handle)
        raise
    try:
        yield
    finally:
        os.close(descriptor)


def object_version(value: Contract) -> str:
    return "sha256:" + sha256(canonical_json_bytes(value)).hexdigest()


def registry_input_versions(candidate: Candidate, identity: Identity) -> dict:
    versions = {
        "candidate_id": candidate.id,
        "identity": object_version(identity),
        "roles": {role.id: object_version(role) for role in candidate.roles},
        "evidence": {item.id: object_version(item) for item in candidate.evidence},
    }
    if candidate.credentials:
        versions["credentials"] = {item.id: object_version(item) for item in candidate.credentials}
    return versions


def check_approval(approval: FactApproval | None, value: Contract, label: str) -> None:
    if approval is None or approval.status != "approved":
        raise ValueError(f"{label} lacks active approval in the evidence registry")
    if approval.version != object_version(value):
        raise ValueError(f"{label} differs from its approved version")


def read_source(root: Path, binding: SourceBinding, expected: str, source_id: str) -> tuple[str, ...]:
    windows = PureWindowsPath(binding.path)
    if windows.drive or windows.root or any(part == ".." or ":" in part for part in windows.parts):
        raise ValueError(f"source {source_id} needs a safe path relative to the registry")
    path = root / Path(*windows.parts)
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError(f"source {source_id} is outside the registry folder or is not a file")
    raw = source_bytes(resolved, f"source {source_id}")
    if "sha256:" + sha256(raw).hexdigest() != expected:
        raise ValueError(f"source {source_id} differs from the candidate bundle hash")
    return tuple(raw.decode("utf-8-sig").splitlines())


def source_bytes(path: Path, label: str) -> bytes:
    with path.open("rb") as source:
        raw = source.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValueError(f"{label} exceeds the local source size limit")
    return raw


def anchored_excerpt(lines: tuple[str, ...], locator: str, label: str) -> str:
    span = LINE_SPAN.fullmatch(locator)
    if not span:
        raise ValueError(f"{label} needs a line locator such as 'line 3' or 'line 3-5'")
    start = int(span[1])
    end = int(span[2]) if span[2] else start
    if not 1 <= start <= end <= len(lines) or end - start > 100:
        raise ValueError(f"{label} has an out-of-range source locator")
    return " ".join(" ".join(lines[start - 1:end]).split())


def record_matches_excerpt(record, excerpt: str) -> bool:
    if isinstance(record, Evidence):
        return " ".join(record.claim.split()) in excerpt
    if isinstance(record, Credential):
        return " ".join(record.text.split()) == excerpt
    return subject_matches_excerpt(record, excerpt)


def verify_registry(
    path: Path, candidate: Candidate, identity: Identity,
) -> dict:
    path = path.resolve(strict=True)
    with path.open("rb") as handle:
        raw = handle.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValueError("the evidence registry exceeds the local size limit")
    registry = EvidenceRegistry.model_validate_json(raw)
    if registry.candidate_id != candidate.id or registry.candidate_id != identity.candidate_id:
        raise ValueError("evidence registry does not belong to this candidate")
    check_approval(registry.identity, identity, "candidate identity and contacts")

    role_by_id = {role.id: role for role in candidate.roles}
    eligible = {item.id: item for item in candidate.evidence if item.status == "approved" and "resume" in item.allowed_uses}
    if not eligible:
        raise ValueError("the candidate has no evidence approved for resume use")
    role_ids = {item.role_id for item in eligible.values()}
    sources = {item.id: item for item in candidate.sources}
    excerpts: dict[str, tuple[str, ...]] = {}

    def excerpt_for(source_id: str, locator: str, label: str) -> str:
        if source_id not in excerpts:
            binding = registry.sources.get(source_id)
            if binding is None:
                raise ValueError(f"source {source_id} has no retained source or recorded attestation")
            excerpts[source_id] = read_source(path.parent, binding, sources[source_id].sha256, source_id)
        return anchored_excerpt(excerpts[source_id], locator, label)

    for role_id in sorted(role_ids):
        role = role_by_id[role_id]
        label = f"role {role_id}"
        check_approval(registry.roles.get(role_id), role, label)
        source_text = excerpt_for(role.source_id, role.locator, label)
        if not record_matches_excerpt(role, source_text):
            raise ValueError(f"{label} has a detail absent from {role.locator} in source {role.source_id}")
    for item in sorted(eligible.values(), key=lambda evidence: evidence.id):
        label = f"evidence {item.id}"
        check_approval(registry.evidence.get(item.id), item, label)
        source_text = excerpt_for(item.source_id, item.locator, label)
        if not record_matches_excerpt(item, source_text):
            raise ValueError(f"{label} claim is absent from {item.locator} in source {item.source_id}")
    credential_ids = []
    for credential in candidate.credentials:
        if credential.status != "approved" or "resume" not in credential.allowed_uses:
            continue
        label = f"credential {credential.id}"
        check_approval(registry.credentials.get(credential.id), credential, label)
        source_text = excerpt_for(credential.source_id, credential.locator, label)
        if not record_matches_excerpt(credential, source_text):
            raise ValueError(f"{label} display text must match {credential.locator} in source {credential.source_id}")
        credential_ids.append(credential.id)
    stamp = {
        "revision": registry.revision,
        "sha256": "sha256:" + sha256(raw).hexdigest(),
        "role_ids": sorted(role_ids),
        "evidence_ids": sorted(eligible),
    }
    if credential_ids:
        stamp["credential_ids"] = sorted(credential_ids)
    return stamp
