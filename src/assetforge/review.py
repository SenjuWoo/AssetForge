"""`assetforge review`: record what a look or a listen found.

Tools measure what can be measured; whether a result looks or sounds right is a
judgement, so a run leaves those checks NOT_TESTED. Whoever can judge, a person
or a model that opened the pictures, answers them here. The answer names who
judged, what they saw and the exact files they judged (SHA-256), and it lapses
by itself: when a judged file changes, the check is open again.

A review never touches a measured PASS, WARNING or FAIL. Judging a check as
failed blocks export, like any other failed check.
"""

from __future__ import annotations

from . import look
from .store import Asset, Project, StoreError
from .util import now_iso, sha256_file

LOOKS = ("-VISUAL", "-LISTEN")
EVIDENCE = ("mesh", "texture", "image", "audio", "video", "page", "bundle", "final", "data")
VERDICTS = {"pass": "PASS", "fail": "FAIL"}


class ReviewError(ValueError):
    pass


def _key(check: dict) -> tuple[str, str]:
    return str(check.get("id") or ""), str(check.get("artifact") or "")


def _original(check: dict) -> dict:
    """The check as its run recorded it, before any review was laid over it."""
    before = check.get("before_review")
    if not isinstance(before, dict):
        return dict(check)
    restored = {key: value for key, value in check.items() if key not in ("review", "before_review")}
    restored.update(before)
    return restored


def _judged_files(asset: Asset, check: dict) -> dict[str, str]:
    """path -> SHA-256 of what a verdict on this check is about: the file it names and every deliverable that has
    no check of the same kind of its own. A step names its main file, but whoever judged saw all of them."""
    records = [item for item in asset.manifest.get("artifacts") or [] if item.get("path")]

    def is_named(item: dict, name: str) -> bool:
        return bool(name) and name in (item["path"], item["path"].rsplit("/", 1)[-1])

    named = str(check.get("artifact") or "")
    others = {str(other.get("artifact") or "") for other in asset.manifest.get("validation") or []
              if other.get("id") == check.get("id")} - {named}
    chosen = [item for item in records if is_named(item, named)
              or item.get("role") in EVIDENCE and not any(is_named(item, other) for other in others)]
    if not chosen:
        chosen = [item for item in records if item.get("role") != "report"]
    found = {}
    for item in chosen:
        try:
            found[item["path"]] = sha256_file(asset.resolve_artifact(item["path"]))
        except (StoreError, OSError):
            found[item["path"]] = "missing"
    return found


def is_look(check: dict) -> bool:
    return str(check.get("id") or "").endswith(LOOKS)


def apply(asset: Asset, checks: list[dict]) -> list[dict]:
    """Lay the recorded reviews over the open checks. Only a check whose own result is NOT_TESTED can be
    answered; one whose judged files changed since is open again and says so."""
    latest = {}
    for item in asset.manifest.get("reviews") or []:
        if isinstance(item, dict):
            latest[_key(item)] = item
    result = []
    hashes: dict[str, str] = {}

    def current(path: str) -> str:
        if path not in hashes:
            try:
                hashes[path] = sha256_file(asset.resolve_artifact(path))
            except (StoreError, OSError):
                hashes[path] = "missing"
        return hashes[path]

    for check in checks:
        check = _original(check)
        review = latest.get(_key(check))
        if review is None or check.get("status") != "NOT_TESTED":
            result.append(check)
            continue
        before = {"status": check["status"], "detail": check.get("detail", "")}
        changed = [path for path, digest in (review.get("files") or {}).items() if current(path) != digest]
        if changed:
            detail = (f"open again: {review.get('by')} judged it {review.get('verdict')} on {review.get('at')}, "
                      f"but {changed[0]}{f' and {len(changed) - 1} more' if len(changed) > 1 else ''} changed since; {before['detail']}")
            result.append({**check, "detail": detail, "before_review": before})
            continue
        result.append({**check, "status": VERDICTS[review["verdict"]], "before_review": before,
                       "detail": f"{review['verdict']} by {review.get('by')}: {review.get('note')}",
                       "review": {key: review.get(key) for key in ("by", "at", "verdict")}})
    return result


def open_ids(checks: list[dict]) -> list[str]:
    """Ids of the look and listen checks still waiting in a finished report."""
    return sorted({str(check["id"]) for check in checks if check.get("status") == "NOT_TESTED" and is_look(check)})


def open_checks(asset: Asset) -> list[dict]:
    """The look and listen checks nobody has answered yet."""
    return [check for check in apply(asset, list(asset.manifest.get("validation") or []))
            if check.get("status") == "NOT_TESTED" and is_look(check)]


def _look_gaps(asset: Asset, files: dict[str, str]) -> list[str]:
    """What the record cannot show was looked at. Said beside the verdict, never a reason to refuse it: whoever
    judged may have opened the files another way."""
    noted = {str(item.get("file")): item for item in asset.manifest.get("looks") or [] if isinstance(item, dict)}
    # Only what `look` would draw: not a source a later step replaced, not a page or a data file.
    drawable = {record["path"] for record in look.subjects(asset)}
    never, gaps = [], []
    for path, digest in files.items():
        name, kind = path.rsplit("/", 1)[-1], look.kind_of(path)
        if kind is None or path not in drawable:
            continue
        seen = noted.get(path)
        if seen is None:
            never.append(name)
        elif seen.get("sha256") != digest:
            gaps.append(f"{name} changed since the look on {seen.get('at')}")
        elif kind == "mesh" and look.unseen(seen.get("views") or []):
            gaps.append(f"{name}: views not looked at: {', '.join(look.unseen(seen['views']))}")
    if never:
        gaps.insert(0, f"no look on record for {', '.join(never[:4])}{f' and {len(never) - 4} more' if len(never) > 4 else ''}")
    return gaps


def record(project: Project, asset: Asset, verdict: str, by: str, note: str, only: list[str] | None = None) -> dict:
    """Answer checks and re-validate. Without `only`, every open look and listen check; `only` names check ids,
    and may name any NOT_TESTED check (an engine import someone did by hand). Returns {answered, report, warnings}."""
    from . import exporters

    verdict = str(verdict or "").strip().lower()
    if verdict not in VERDICTS:
        raise ReviewError(f"--verdict is pass or fail, got {verdict!r}")
    by, note = str(by or "").strip(), str(note or "").strip()
    if not by:
        raise ReviewError("--by names who judged: a person, or the model that opened the pictures")
    if not note:
        raise ReviewError("--note says what was seen or heard; a verdict without one is no evidence")
    checks = exporters.validate_asset(project, asset, persist=False)["checks"]
    wanted = [str(item).strip().upper() for item in only or [] if str(item).strip()]
    known = {str(check.get("id")) for check in checks}
    unknown = [item for item in wanted if item not in known]
    if unknown:
        raise ReviewError(f"asset {asset.id} has no check {', '.join(unknown)}; its open checks: "
                          + (", ".join(sorted({str(c['id']) for c in checks if c.get('status') == 'NOT_TESTED'})) or "none"))
    # A new verdict on an already reviewed check replaces the old one, so its original state decides.
    chosen = [check for check in map(_original, checks) if check.get("status") == "NOT_TESTED"
              and (check.get("id") in wanted if wanted else is_look(check))]
    if not chosen:
        measured = [check for check in checks if check.get("id") in wanted]
        raise ReviewError(f"{', '.join(wanted)} was measured ({measured[0].get('status')}); a review does not overrule a measurement"
                          if measured else f"asset {asset.id} has no look or listen check to answer")
    stamp = now_iso()
    history = asset.manifest.setdefault("reviews", [])
    warnings: list[str] = []
    for check in chosen:
        files = _judged_files(asset, check)
        entry = {"id": check["id"], "artifact": check.get("artifact"), "verdict": verdict, "by": by, "note": note,
                 "at": stamp, "files": files}
        if str(check["id"]).endswith("-VISUAL"):
            entry["looked"] = {item["file"]: item.get("views") or [] for item in asset.manifest.get("looks") or []
                               if files.get(item.get("file")) == item.get("sha256")}
            entry["warnings"] = _look_gaps(asset, files)
            warnings += [gap for gap in entry["warnings"] if gap not in warnings]
        history.append(entry)
    asset.save()
    report = exporters.validate_asset(project, asset)
    return {"answered": [{"id": check["id"], "artifact": check.get("artifact")} for check in chosen], "report": report,
            "warnings": warnings}
