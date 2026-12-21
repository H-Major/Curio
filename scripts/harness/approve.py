"""Local, explicit review only. No CI job calls this code or receives its keys."""

import hashlib
import os
import tempfile
import time
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import Field

from contracts import Contract
from harness_versions import metadata as md

from . import ROOT, registry, targets
from .reports import Report, baseline, check

DAY = 86400


class Tested(Contract):
    report: Report
    harness: md.Harness


class Proposal(Contract):
    targets: list[str] = Field(min_length=1, max_length=256)
    base: md.Digest
    approved_tests: list[Tested]
    withdraw: list[md.Digest]
    revoke: list[md.Revocation]
    signed: md.Manifest


class Authorization(Contract):
    signer: md.Signer
    authorization: md.Signature


def prepare(
    base: md.Envelope,
    tested: list[Tested],
    withdraw: list[str],
    revoke: list[md.Revocation],
    issued: int,
    now: int,
    *,
    ids: tuple[str, ...] | None = None,
):
    check(0 <= now - issued <= DAY, "审核文件超过 24 小时或时间异常，请重新生成")
    old = base.signed
    ids = ids if ids is not None else targets.members(targets.SHARED)
    key = targets.group(ids)
    version = targets.catalog(key).format
    allowed_components = {
        c.id for h in ids for c in targets.BUILTINS.require(h).components if c.bundled
    }
    check(
        all(t.harness in ids for t in tested)
        and all(r.component in allowed_components for r in revoke),
        "审核操作与清单或插件不匹配",
    )
    if targets.catalog(key).bootstrap and old.format == 1:
        check(tested and not withdraw, "首次签发需要已测试的程序版本")
        old = old.model_copy(
            update={"format": version, "releases": [], "revoked": [], "revision": 0}
        )
    check(old.format == version, "清单类别不匹配")
    removed = set(withdraw)
    check(
        len(removed) == len(withdraw)
        and removed
        <= {md.digest(r.model_dump()) for r in old.releases if r.harness in ids},
        "待移除组合与当前清单不匹配",
    )
    denied = old.denied().keys() | {(r.component, r.version) for r in revoke}

    def allowed(r: md.Release):
        return not any((k, p.version) in denied for k, p in r.components().items())

    releases = [
        r
        for r in old.releases
        if allowed(r) and md.digest(r.model_dump()) not in removed
    ]
    selected = set()
    for item in tested:
        release = item.report.get(item.harness, base, now)
        key = (release.platform, release.harness)
        check(key not in selected and allowed(release), "重复选择或候选已停用")
        selected.add(key)
        indices = [
            i
            for i, r in enumerate(releases)
            if (r.platform, r.harness) == key
            and (r.app_from, r.app_until) == (release.app_from, release.app_until)
        ]
        # Keep the two most recent approved alternatives for this app range.
        for i in reversed(indices[2:]):
            releases.pop(i)
        releases.insert(indices[0] if indices else len(releases), release)
    updated = md.Manifest(
        format=old.format,
        revision=old.revision + 1,
        issued=issued,
        expires=issued + 180 * DAY,
        releases=releases,
        revoked=[*old.revoked, *revoke],
    )
    return Proposal(
        targets=list(ids),
        base=md.digest(base.model_dump()),
        approved_tests=tested,
        withdraw=withdraw,
        revoke=revoke,
        signed=updated,
    )


def draft(
    output: Path,
    reports: list[tuple[str, str]],
    withdraw: list[str],
    revoke: list[list[str]],
    renew: bool,
    *,
    ids: tuple[str, ...] | None = None,
):
    check(reports or revoke or withdraw or renew, "请明确选择要审核的变更或续期")
    now = int(time.time())
    tested = [
        Tested.model_validate({"report": Report.read(Path(path)), "harness": h})
        for path, h in reports
    ]
    denials = [
        md.Revocation.model_validate({"component": k, "version": v, "reason": r})
        for k, v, r in revoke
    ]
    ids = ids if ids is not None else targets.members(targets.SHARED)
    review = prepare(
        baseline(targets.group(ids)),
        tested,
        withdraw,
        denials,
        now,
        now,
        ids=ids,
    )
    raw = (review.model_dump_json(indent=2) + "\n").encode()
    check(len(raw) <= md.MAX_SIZE, "审核文件过大，请分批")
    with output.open("xb") as stream:
        stream.write(raw)
    print("待核对文件", output)
    print("SHA-256", hashlib.sha256(raw).hexdigest())


def secure(folder: Path):
    check(
        not folder.is_symlink()
        and folder.is_dir()
        and not folder.resolve().is_relative_to(ROOT),
        "密钥目录须独立于仓库",
    )
    if os.name == "posix":
        st = folder.stat()
        check(
            st.st_uid == os.getuid() and st.st_mode & 0o077 == 0,
            "私钥目录仅限所有者访问",
        )


def private(folder: Path, name: str):
    secure(folder)
    path = folder / (name + ".ed25519")
    check(
        path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1,
        "请检查签名密钥文件",
    )
    if os.name == "posix":
        check(
            path.stat().st_uid == os.getuid() and path.stat().st_mode & 0o077 == 0,
            "密钥应限制为 0600",
        )
    return Ed25519PrivateKey.from_private_bytes(path.read_bytes())


def replace(path: Path, raw: bytes):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        tmp.write(raw)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        if os.name == "posix":
            temp.chmod(path.stat().st_mode & 0o777 if path.exists() else 0o600)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def rotate(folder: Path):
    check(not os.environ.get("GITHUB_ACTIONS"), "测试任务不得轮换密钥")
    root = private(folder, "root")
    check(
        root.public_key().public_bytes_raw().hex() == md.PUBLIC.read_text().strip(),
        "根密钥与应用不匹配",
    )
    generation = max(baseline(key).signer.generation for key in targets.catalogs()) + 1
    key = Ed25519PrivateKey.generate()
    signer = md.Signer(
        generation=generation,
        public=key.public_key().public_bytes_raw().hex(),
        expires=int(time.time()) + 3 * 365 * DAY,
    )
    auth = Authorization(
        signer=signer,
        authorization=root.sign(
            md.KEY_DOMAIN + md.canonical(signer.model_dump())
        ).hex(),
    )
    path = folder / f"catalog-{generation}.ed25519"
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
    ) as stream:
        stream.write(key.private_bytes_raw())
    replace(folder / "authorization.json", auth.model_dump_json().encode())
    print(f"已生成第 {generation} 代签名密钥，还需审核并签发新清单。")


def review(raw: bytes, expected: str, base: md.Envelope):
    check(hashlib.sha256(raw).hexdigest() == expected, "审核文件摘要不一致")
    proposal = Proposal.model_validate(md.strict_json(raw))
    validated = prepare(
        base,
        proposal.approved_tests,
        proposal.withdraw,
        proposal.revoke,
        proposal.signed.issued,
        int(time.time()),
        ids=tuple(proposal.targets),
    )
    check(proposal == validated, "清单、测试或当前基线已变化，必须重新审核")
    return proposal


async def approve(path: Path, expected: str, folder: Path):
    check(not os.environ.get("GITHUB_ACTIONS"), "测试任务不得签名")
    raw = path.read_bytes()
    check(hashlib.sha256(raw).hexdigest() == expected, "审核文件摘要不一致")
    selected = targets.catalog(
        targets.group(tuple(Proposal.model_validate(md.strict_json(raw)).targets))
    )
    base = baseline(selected.id)
    proposed = review(raw, expected, base)
    tested = [
        t.report.get(t.harness, base, int(time.time())) for t in proposed.approved_tests
    ]
    await registry.confirm(tested)
    # Re-read after possible long downloads. No binary execution or archive extraction.
    lock = selected.path.with_suffix(".lock")
    try:
        with lock.open("xb"):
            pass
    except FileExistsError:
        raise ValueError("此清单正在签发，请稍后重新审核") from None
    try:
        proposed = review(path.read_bytes(), expected, baseline(selected.id))
        publish(selected, folder, base, proposed)
    finally:
        lock.unlink(missing_ok=True)


async def verify_release(path: Path, expected: str, online: bool = False):
    """Post-signing verification with public material only. Never install or publish."""
    from harness_versions.catalog import fetch

    raw = path.read_bytes()
    check(hashlib.sha256(raw).hexdigest() == expected, "审核文件摘要不一致")
    proposal = Proposal.model_validate(md.strict_json(raw))
    selected = targets.catalog(targets.group(tuple(proposal.targets)))
    check(selected.published, "请在插件声明中标记清单已发布并随应用交付")
    verified = baseline(selected.id)
    check(
        verified.signed == proposal.signed and verified.current(int(time.time())),
        "当前签名清单与已审内容不一致或已过期",
    )
    if selected.format == 3 and verified.signed.revision == 1:
        check(
            selected.first.read_bytes() == selected.path.read_bytes(), "首版副本不一致"
        )
    if online:
        url = md.CATALOG_URL.removesuffix("catalog.json") + selected.id + ".json"
        check(
            selected.verify(await fetch(url)) == verified,
            "公开清单与本地签发结果不一致",
        )
    print(selected.id, "验签通过，修订号", verified.signed.revision)


def publish(
    selected: targets.Catalog, folder: Path, base: md.Envelope, proposed: Proposal
):
    secure(folder)
    auth = Authorization.model_validate(
        md.strict_json((folder / "authorization.json").read_bytes())
    )
    key = private(folder, f"catalog-{auth.signer.generation}")
    signed = proposed.signed
    result = md.Envelope(
        **auth.model_dump(),
        signed=signed,
        signature=key.sign(md.LIST_DOMAIN + md.canonical(signed.model_dump())).hex(),
    )
    raw = (result.model_dump_json(indent=2) + "\n").encode()
    checked = selected.verify(raw)
    initial = selected.bootstrap and base.signed.format == 1
    if initial:
        check(
            checked.signed.revision == 1
            and checked.signer.generation >= base.signer.generation
            and (
                checked.signer.generation > base.signer.generation
                or checked.signer.public == base.signer.public
            ),
            "首次签发的授权不符合要求",
        )
    else:
        checked.successor(base)
    check(
        result.current(int(time.time())) and baseline(selected.id) == base,
        "请刷新审核文件",
    )
    if selected.id == targets.SHARED and base.signed.revision == 1:
        original = md.EMBEDDED.with_name("legacy.json")
        if original.exists():
            check(
                md.verify(
                    original.read_bytes(), bytes.fromhex(md.PUBLIC.read_text().strip())
                )
                == base,
                "最初签名清单不一致",
            )
        else:
            replace(original, md.EMBEDDED.read_bytes())
    if initial:
        replace(selected.first, raw)
    replace(selected.path, raw)
    print("本地签名清单已生成。修订号", signed.revision)
