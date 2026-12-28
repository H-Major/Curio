"""Upload a verified release set to a draft and optionally publish it."""

import argparse
import http.client
import json
import os
import re
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from release_tools import NOTES, SUMS, check_version, package_names, verify_directory
from runtime_assets import BuildError, digest, regular


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not forward the Actions token or an upload to a redirect target.
        return None


class GitHub:
    def __init__(self, repo, token):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo, re.ASCII) or not token:
            raise BuildError("需要 GitHub 仓库名和发布令牌。")
        self.repo = repo
        self.client = build_opener(NoRedirects())
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def request(self, method, path, fields=None, *, optional=False, file=None):
        host = "api.github.com" if file is None else "uploads.github.com"
        url = f"https://{host}/repos/{self.repo}/{path}"
        headers = dict(self.headers)
        data = None
        if fields is not None:
            data = json.dumps(fields).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if file is not None:
            headers["Content-Type"] = "application/octet-stream"
            headers["Content-Length"] = str(regular(file).st_size)
            url += "?" + urlencode({"name": file.name})
        try:
            if file is None:
                response = self.client.open(Request(url, data, headers, method=method), timeout=120)
            else:
                with file.open("rb") as stream:
                    response = self.client.open(Request(url, stream, headers, method=method), timeout=120)
            with response:
                return json.load(response) if response.status != 204 else None
        except HTTPError as exc:
            if optional and exc.code == 404:
                return None
            raise BuildError(f"GitHub API {method} {path} 失败（HTTP {exc.code}）。") from None

    def list(self, path):
        page = 1
        while True:
            rows = self.request("GET", f"{path}?per_page=100&page={page}")
            yield from rows
            if len(rows) < 100:
                break
            page += 1

    def tag_commit(self, tag):
        ref = self.request("GET", f"git/ref/tags/{tag}", optional=True)
        if ref is None:
            return None
        obj = ref["object"]
        while obj["type"] == "tag":
            obj = self.request("GET", f"git/tags/{obj['sha']}")["object"]
        if obj["type"] != "commit":
            raise BuildError(f"{tag} 未指向提交。")
        return obj["sha"]


def require_draft(api, release_id, tag, commit, previous_target):
    release = api.request("GET", f"releases/{release_id}")
    if not release["draft"] or release["tag_name"] != tag:
        raise BuildError(f"{tag} 的 Release 已公开或标签已变更。")
    tagged_commit = api.tag_commit(tag)
    if tagged_commit is not None and tagged_commit != commit:
        raise BuildError(f"{tag} 指向另一提交。")
    if release["target_commitish"] != previous_target:
        raise BuildError(f"{tag} 的草稿目标在上传期间发生变更。")
    return tagged_commit


def matches_asset(asset, path, checksum):
    return (asset["state"] == "uploaded" and asset["size"] == regular(path).st_size
            and asset.get("digest") == f"sha256:{checksum}")


def release_tag(version, commit):
    tag = "v" + check_version(version)
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise BuildError("发布目标须为完整 Git 提交 SHA。")
    return tag


def preflight(api, version, commit):
    """Read-only check before native builds. Only the publisher can enumerate drafts."""
    tag = release_tag(version, commit)
    published = api.request("GET", f"releases/tags/{tag}", optional=True)
    if published is not None and not published["draft"]:
        raise BuildError(f"{tag} 已公开发布。如需验证构建，请选择 dry_run。")
    if api.tag_commit(tag) not in (None, commit):
        raise BuildError(f"{tag} 指向另一提交。")


def upload_release(api, version, commit, source, *, draft, prerelease):
    tag = release_tag(version, commit)
    names = tuple(name for platform in package_names(version) for name in platform)
    notes_path = source / NOTES
    if not regular(notes_path).st_size:
        raise BuildError(f"{NOTES} 为空。")
    sums = verify_directory(source, names, extras=(NOTES,))
    sums[SUMS] = digest(source / SUMS)
    fields = {
        "tag_name": tag, "target_commitish": commit, "name": f"Curio {tag}",
        "body": notes_path.read_bytes().decode("utf-8"), "draft": True, "prerelease": prerelease,
    }

    releases = [release for release in api.list("releases") if release["tag_name"] == tag]
    if any(not release["draft"] for release in releases):
        raise BuildError(f"{tag} 已公开发布。")
    if len(releases) > 1:
        raise BuildError(f"{tag} 有多个 Release 草稿。")
    tagged_commit = api.tag_commit(tag)
    if tagged_commit is not None and tagged_commit != commit:
        raise BuildError(f"{tag} 指向另一提交。")
    release = releases[0] if releases else api.request("POST", "releases", fields)
    release_id = release["id"]
    previous_target = release["target_commitish"]
    require_draft(api, release_id, tag, commit, previous_target)
    path = f"releases/{release_id}/assets"
    assets = {asset["name"]: asset for asset in api.list(path)}
    if assets.keys() - sums.keys():
        raise BuildError(f"{tag} 的草稿含有清单之外的附件。")

    for name, checksum in sums.items():
        asset = assets.get(name)
        file = source / name
        if asset and matches_asset(asset, file, checksum):
            continue
        require_draft(api, release_id, tag, commit, previous_target)
        if asset:
            api.request("DELETE", f"releases/assets/{asset['id']}")
        uploaded = api.request("POST", path, file=file)
        if uploaded["name"] != name or not matches_asset(uploaded, file, checksum):
            raise BuildError(f"GitHub 上的附件未通过上传校验：{name}")

    assets = {asset["name"]: asset for asset in api.list(path)}
    if assets.keys() != sums.keys() or any(
        not matches_asset(assets[name], source / name, checksum) for name, checksum in sums.items()
    ):
        raise BuildError(f"{tag} 的 GitHub 附件与发布清单不一致。")
    require_draft(api, release_id, tag, commit, previous_target)
    release = api.request("PATCH", f"releases/{release_id}", fields)
    target = release["target_commitish"]
    if require_draft(api, release_id, tag, commit, target) is None and target != commit:
        raise BuildError(f"{tag} 的草稿未指向发布提交。")
    if draft:
        return release
    published = api.request("PATCH", f"releases/{release_id}", {"draft": False})
    if (published["draft"] or published["tag_name"] != tag
            or published["prerelease"] != prerelease or api.tag_commit(tag) != commit):
        raise BuildError(f"{tag} 已请求公开，但发布状态或标签提交未通过复核。请检查 GitHub Release。")
    return published


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", type=Path)
    mode.add_argument("--check-only", action="store_true", help="仅检查已公开版本和远端标签")
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--prerelease", action="store_true")
    args = parser.parse_args()
    try:
        api = GitHub(os.getenv("GITHUB_REPOSITORY", ""), os.getenv("GH_TOKEN", ""))
        if args.check_only:
            if args.publish or args.prerelease:
                parser.error("--check-only 不能与发布参数一起使用。")
            preflight(api, args.version, args.commit)
            return 0
        release = upload_release(api, args.version, args.commit, args.source,
                                 draft=not args.publish, prerelease=args.prerelease)
        print(release["html_url"])
    except (BuildError, OSError, ValueError, KeyError, http.client.HTTPException) as exc:
        print(f"GitHub Release 失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
