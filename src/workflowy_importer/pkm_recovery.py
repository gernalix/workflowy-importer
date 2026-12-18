"""Offline reconciliation and isolated restore. No remote client or live database."""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sqlite3
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from .cache import connect, refresh_cache
from .mcp_client import short_id
from .pkm_backup import (
    RecoveryError, attachment_rows, digest, encode, index, private_directory,
    read_native, require, save,
)

NS = "{https://workflowy.com/ns/opml}"
LINK = re.compile(
    r"(?<![\w./-])((?:https?://)?(?:(?:beta|www|app)\.)?workflowy\.com/#/)"
    r"([a-f0-9]{12})(?![a-z0-9-])", re.I
)


def children_of(rows):
    children = collections.defaultdict(list)
    for row in rows:
        children[row["parent_id"]].append(row)
    for siblings in children.values():
        require(len(set(n["priority"] for n in siblings)) == len(siblings),
                "Ambiguous sibling order")
        siblings.sort(key=lambda r: r["priority"])
    return children


def xml_order(raw):
    require(b"<!DOCTYPE" not in raw.upper() and b"<!ENTITY" not in raw.upper(),
            "Unsafe XML declarations")
    opml = ET.fromstring(raw.decode("utf-8"))
    body = opml.find("body")
    require(opml.tag == "opml" and body is not None, "Missing OPML body")
    stack = [(None, el) for el in reversed(body)]
    while stack:
        parent, el = stack.pop()
        require(el.tag == "outline", "Unexpected OPML element")
        yield parent, el.attrib
        stack.extend((el.attrib[NS + "id"], child) for child in reversed(el))


def origin(n):
    return n["data"].get("mirror", {}).get("origin_id", n["id"])


def links(n):
    for field in ("name", "note"):
        for match in LINK.finditer(n[field] or ""):
            yield match[2].lower()


def reconcile(native, cloud, roots, opml):
    """Validate three independent views. Raw HTML is compared to REST, not lossy OPML."""
    by = index(cloud)
    require(index(native).keys() == by.keys(), "Different desktop and API identifiers")
    children = children_of(cloud)
    require(sorted(roots, key=lambda n: n["priority"]) == children.get(None),
            "Root readback mismatch")
    stats = collections.Counter()
    order = list(xml_order(opml))
    require(len(order) == len(by), "OPML count mismatch")
    expected = [(n, 0) for n in reversed(children[None])]
    origins = set()
    handles = {short_id(k) for k in by}
    for row, (parent, attrs) in zip(native, order, strict=True):
        require(bool(expected), "Disconnected API tree")
        n, depth = expected.pop()
        key = n["id"]
        meta = row["metadata"]
        require(key == row["id"] == attrs[NS + "id"] and row["depth"] == depth,
                "Preorder or depth mismatch")
        require(n["parent_id"] == parent and row["parent_id"] in
                ((None, "None") if parent is None else (parent,)), "Parent mismatch")
        expected.extend((child, depth + 1) for child in reversed(children.get(key, ())))
        require(meta.get("original_id") == attrs.get(NS + "mirror-origin-id"),
                "Desktop mirror origin mismatch")
        require(meta.get("layout_mode", "bullets") == attrs.get(NS + "layout-mode", "bullets"),
                "Desktop layout mismatch")
        require(bool(row.get("completed_at")) == (attrs.get("_complete") == "true"),
                "Desktop completion mismatch")
        require((row.get("note") or "") == (attrs.get("_note") or ""), "OPML note mismatch")
        require(bool(n["completed"]) == (n["completedAt"] is not None), "Completion mismatch")
        if meta.get("is_mirror_root"):
            require("origin_id" in n["data"].get("mirror", {}) and meta.get("original_id"),
                    "Missing mirror identity")
            require(not children.get(key), "Independent children under mirror")
            if origin(n) is None:
                require(meta["original_id"] not in by, "Hidden mirror origin")
                stats["missing_origins"] += 1
            else:
                require(origin(n) == meta["original_id"] and origin(n) in by, "Origin mismatch")
                original = by[origin(n)]
                require(origin(original) == original["id"] and all(n[k] == original[k] for k in
                        ("name", "note", "completed", "completedAt", "modifiedAt"))
                        and n["data"]["layoutMode"] == original["data"]["layoutMode"],
                        "Mirror content mismatch")
                origins.add(origin(n))
                stats["resolved_mirrors"] += 1
        else:
            require(origin(n) == key and not meta.get("original_id"), "Unexpected mirror")
            require(all((n[k] or "") == (row.get(k) or "") for k in ("name", "note")),
                    "Desktop and API text differ")
            require(meta.get("layout_mode", "bullets") == n["data"]["layoutMode"]
                    and bool(row.get("completed_at")) == n["completed"], "Node state mismatch")
            stats["opml_title_variants"] += (attrs["text"] != (row.get("name") or ""))
            stats["originals"] += 1
            for link in links(n):
                stats["links" if link in handles else "missing_links"] += 1
        stats["completed"] += bool(n["completed"])
        stats["max_depth"] = max(stats["max_depth"], depth)
    require(not expected, "Extra cloud nodes")
    stats.update({"nodes": len(by), "roots": len(roots), "origins": len(origins),
                  "sibling_groups": len(children)})
    return dict(stats)


def inventory(folder: Path) -> dict:
    entries = {}
    for path in sorted(folder.rglob("*")):
        require(not path.is_symlink(), "Indirect backup entry")
        if path.is_dir() or path == folder / "manifest.json":
            continue
        require(path.is_file(), "Unexpected backup entry")
        data = path.read_bytes()
        entries[str(path.relative_to(folder))] = {"size": len(data), "sha256": digest(data)}
    return entries


def inspect(folder: Path, *, local_pair=False):
    native = read_native(folder)
    get = lambda file: json.loads((folder / file).read_bytes())
    cloud = get("export.json")["nodes"]
    roots = get("roots.json")["nodes"]
    stats = reconcile(native, cloud, roots, (folder / "backup.opml").read_bytes())
    files = get("files.json")
    attachments = attachment_rows(native)
    require([n["id"] for n in attachments] == [f["id"] for f in files], "File manifest scope")
    verified = set()
    for rec, n in zip(files, attachments, strict=True):
        require(rec["deleted"] == bool(n["metadata"].get("s3_file_is_deleted")),
                "Incorrect deletion flag")
        if rec["state"] == "verified":
            raw = (folder / "files" / n["id"]).read_bytes()
            require(raw and len(raw) == rec["bytes"] and digest(raw) == rec["sha256"],
                    "Attachment integrity failure")
            verified.add(n["id"])
        else:
            require(rec["state"] == "unavailable" and rec["deleted"],
                    "Unverified active file")
    require(verified == {p.name for p in (folder / "files").iterdir()}, "Unexpected file scope")
    stats.update(files=len(verified), unavailable=len(files) - len(verified),
                 file_bytes=sum(f.get("bytes", 0) for f in files))
    if local_pair:
        require(not (folder / "routes.json").exists(), "Local pair has no live routing proof")
        return dict(stats, independent_routes=False)
    routes = get("routes.json")
    by = index(cloud)
    for name in ("inbox", "calendar", "today"):
        route = routes[name]
        if name == "today" and route["code"] == 404:
            continue
        require(route["code"] == 200 and len(route["parents"]) == 1, "Unproven route")
        target = route["parents"][0]
        require(target in by and sorted(route["children"]) ==
                sorted(r["id"] for r in cloud if r["parent_id"] == target),
                "Route child set mismatch")
        if name in ("calendar", "inbox"):
            require(route["native"] == [short_id(target)], "Route identity mismatch")
    return stats


def seal(folder: Path, *, local_pair=False):
    base = private_directory(folder)
    items = inventory(base)
    stats = inspect(base, local_pair=local_pair)
    require(items == inventory(base), "Backup changed during checks")
    save(base / "manifest.json", encode({"format": 2 if local_pair else 1,
                                        "inventory": items, "summary": stats}))
    return verify(base)


def verify(base: Path, expected_digest: str | None = None):
    path = base / "manifest.json"
    require(not path.is_symlink(), "Indirect manifest")
    raw = path.read_bytes()
    require(not expected_digest or digest(raw) == expected_digest, "Wrong manifest")
    manifest = json.loads(raw)
    require(manifest["format"] in (1, 2) and inventory(base) == manifest["inventory"],
            "Backup checksum mismatch")
    require(inspect(base, local_pair=manifest["format"] == 2) == manifest["summary"],
            "Semantic readback failed")
    return manifest["summary"]


def _file_identity(node):
    return {name: value for name, value in node["metadata"].items()
            if name.startswith("s3_file_")}


def paired_backup(rows, desktop: Path, destination: Path, *, evidence=None, fresh=None):
    """Local generation from two already committed inputs. No cache or network writes.

    Reuse bytes only with matching verified attachment identity. Never trust a file
    because of its display name. New/changed files require fresh authenticated pulls.
    """
    out = private_directory(destination)
    require(not any(out.iterdir()), "Backup destination already used")
    desktop = desktop.expanduser().absolute()
    require(desktop == desktop.resolve() and desktop.is_dir()
            and desktop.stat().st_uid == os.getuid(), "Unexpected Desktop directory")
    for name in ("stream.jsonl", "backup.opml"):
        src = desktop / name
        require(not src.is_symlink() and src.is_file() and src.stat().st_uid == os.getuid(),
                "Unexpected Desktop backup file")
        save(out / name, src.read_bytes())
    native = read_native(out)
    roots = [n for n in rows if n["parent_id"] is None]
    reconcile(native, rows, roots, (out / "backup.opml").read_bytes())
    save(out / "export.json", encode({"nodes": rows}))
    save(out / "roots.json", encode({"nodes": roots}))
    records = []
    files = private_directory(out / "files")
    attachments = attachment_rows(native)
    if attachments and fresh:
        source, records = fresh
        require([node["id"] for node in attachments] == [r["id"] for r in records],
                "Fresh file inventory differs")
        for record in records:
            if record["state"] == "verified":
                data = (source / record["id"]).read_bytes()
                require(digest(data) == record["sha256"], "Fresh file bytes differ")
                save(files / record["id"], data)
    elif attachments:
        require(evidence and evidence[1], "Missing verified attachment source")
        source, sha = evidence
        verify(source, sha)
        original = index(read_native(source))
        existing = index(json.loads((source / "files.json").read_bytes()))
        for node in attachments:
            k = node["id"]
            require(k in existing and k in original, "New file requires a verified pull")
            require(node["metadata"].get("s3_file_object_folder") and
                    _file_identity(original[k]) == _file_identity(node), "Changed file identity")
            rec = existing[k]
            if rec["state"] == "verified":
                data = (source / "files" / k).read_bytes()
                require(digest(data) == rec["sha256"], "Attachment source changed")
                save(files / k, data)
            records.append(rec)
    save(out / "files.json", encode(records))
    for name in ("stream.jsonl", "backup.opml"):
        require((desktop / name).read_bytes() == (out / name).read_bytes(),
                "Desktop backup changed during pairing")
    seal(out, local_pair=True)
    return digest((out / "manifest.json").read_bytes())


RECOVERY_SCHEMA = """
CREATE TABLE native_nodes (
  seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL REFERENCES nodes(id),
  parent_id TEXT REFERENCES nodes(id), native_json TEXT NOT NULL
);
CREATE TABLE attachments (
  node_id TEXT PRIMARY KEY REFERENCES nodes(id), sha256 TEXT NOT NULL, content BLOB NOT NULL
);
CREATE TABLE source_files (name TEXT PRIMARY KEY, content BLOB NOT NULL);
CREATE TABLE replay (
  old_id TEXT PRIMARY KEY REFERENCES nodes(id), new_id TEXT NOT NULL UNIQUE,
  new_parent TEXT REFERENCES replay(new_id), priority INTEGER NOT NULL,
  new_origin TEXT REFERENCES replay(new_id), unavailable INTEGER NOT NULL,
  name TEXT NOT NULL, note TEXT, completed INTEGER NOT NULL, layout TEXT NOT NULL
);
CREATE INDEX replay_parent ON replay(new_parent,priority);
CREATE TABLE route_targets (key TEXT PRIMARY KEY, original_id TEXT REFERENCES nodes(id),
                            mapped TEXT REFERENCES replay(new_id));
"""


def rewrite(text, mapping):
    if text is None:
        return None
    return LINK.sub(lambda m: m[1] + mapping.get(m[2].lower(), m[2]), text)


def replay(db, rows, native, routes):
    """Materialize new locations and remap links after assigning every ID, mirrors included."""
    by = index(rows)
    new = {k: str(uuid.uuid4()) for k in by}
    handles = {short_id(k): short_id(v) for k, v in new.items()}
    require(len(set(handles.values())) == len(new) and
            not (set(handles.values()) & set(handles)), "Ambiguous replay IDs")
    # Persist ordinary nodes before mirrors. Position comes from original priorities.
    ordered = sorted((by[n["id"]] for n in native), key=lambda n: origin(n) != n["id"])
    for row in ordered:
        k = row["id"]
        orig = origin(row)
        db.execute("INSERT INTO replay VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (k, new[k], new.get(row["parent_id"]), row["priority"],
                    new[orig] if orig and orig != k else None, orig is None,
                    rewrite(row["name"], handles), rewrite(row["note"], handles),
                    row["completed"], row["data"]["layoutMode"]))
    for key, route in routes.items():
        if route["code"] == 200 and route.get("parents"):
            target, = route["parents"]
            db.execute("INSERT INTO route_targets VALUES(?,?,?)", (key, target, new[target]))


def database_checks(db):
    require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            and not db.execute("PRAGMA foreign_key_check").fetchall(), "SQLite integrity")


def check_replay(db, source, native):
    """Re-open, invert the new IDs and compare ordered rows, payloads and references."""
    db.row_factory = sqlite3.Row
    rows = {r["old_id"]: r for r in db.execute("SELECT * FROM replay")}
    pairs = {r["new_id"]: r["old_id"] for r in rows.values()}
    back = {short_id(k): short_id(v) for k, v in pairs.items()}
    by = index(source)
    require(rows.keys() == by.keys(), "Replay node mismatch")
    cloud_back = {k: json.loads(raw) for k, raw in db.execute("SELECT id,raw_json FROM nodes")}
    require(cloud_back == by, "Lossy API restore")
    desktop_back = [json.loads(r[0]) for r in db.execute(
        "SELECT native_json FROM native_nodes ORDER BY seq")]
    require(desktop_back == native, "Lossy Desktop restore")
    valid_links = broken_links = resolved = 0
    for old, r in rows.items():
        n = by[old]
        require(pairs.get(r["new_parent"]) == n["parent_id"] and n["priority"] == r["priority"],
                "Restored location changed")
        require(n["completed"] == r["completed"] and n["data"]["layoutMode"] == r["layout"],
                "Restored layout changed")
        require(origin(n) == (None if r["unavailable"] else pairs.get(r["new_origin"], old)),
                "Restored mirror mismatch")
        if r["new_origin"]:
            resolved += 1
        for field in ("name", "note"):
            require(rewrite(r[field], back) == n[field], "Restored rich text changed")
        if origin(n) == old:
            for handle in links(r):
                if handle in back:
                    valid_links += 1
                else:
                    require(handle not in back.values(), "Stale reference after remapping")
                    broken_links += 1
    for parent, items in children_of(source).items():
        target = rows[parent]["new_id"] if parent else None
        actual = [r[0] for r in db.execute(
            "SELECT old_id FROM replay WHERE new_parent IS ? ORDER BY priority", (target,))]
        require(actual == [n["id"] for n in items], "Sibling order changed")
    return {"mapped_nodes": len(rows), "mapped_mirrors": resolved,
            "mapped_links": valid_links, "preserved_broken_links": broken_links}


def verify_file_roundtrip(db, folder: Path):
    inventory_before = json.loads((folder / "manifest.json").read_bytes())["inventory"]
    observed = {}
    for key, content in db.execute("SELECT name,content FROM source_files"):
        observed[key] = {"size": len(content), "sha256": digest(content)}
    for key, sha, content in db.execute("SELECT node_id,sha256,content FROM attachments"):
        require(digest(content) == sha, "Restored attachment checksum failed")
        observed["files/" + key] = {"size": len(content), "sha256": sha}
    require(observed == inventory_before, "Recovery package incomplete")


def exercise_routes(db):
    """Run real capture routing against a disposable SQLite sink, never a service."""
    from .automation import capture
    from .bridge import _capture_payload

    # The source connection remains read-only. Only the temporary table is writable.
    db.execute("CREATE TEMP TABLE markers (id TEXT PRIMARY KEY, parent TEXT, label TEXT)")

    class Sink:
        def create_node(self, parent_id, name, **kwargs):
            key = str(uuid.uuid4())
            db.execute(
                "INSERT INTO markers SELECT ?,mapped,? FROM route_targets WHERE key=?",
                (key, name, parent_id))
            return key

    routes = [(row[0], row[1]) for row in db.execute(
        "SELECT key,original_id FROM route_targets ORDER BY key")]
    checks = 0
    for target, original in routes + [("capture", dict(routes)["inbox"])]:
        label = "isolated-" + str(uuid.uuid4())
        if target == "capture":
            _capture_payload(Sink(), {"title": label}, {})
        else:
            capture(Sink(), label, destination=target)
        observed = [r[0] for r in db.execute(
            "SELECT r.old_id FROM markers m JOIN replay r ON r.new_id=m.parent WHERE m.label=?",
            (label,))]
        require(observed == [original], "Capture marker misrouted")
        checks += 1
    db.execute("DROP TABLE markers")
    return checks


def restore(folder: Path, destination: Path, expected_digest: str):
    """One new local database. No option points to an existing DB, account or API."""
    stats = verify(folder, expected_digest)
    dest = private_directory(destination)
    require(not any(dest.iterdir()) and folder.resolve() not in dest.parents,
            "Need a separate empty destination")
    path = dest / "restored.sqlite3"
    with path.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
    native = read_native(folder)
    cloud = json.loads((folder / "export.json").read_bytes())["nodes"]
    routes = ({} if stats.get("independent_routes") is False
              else json.loads((folder / "routes.json").read_bytes()))
    db = connect(path)
    try:
        db.executescript(RECOVERY_SCHEMA)
        require(refresh_cache(db, cloud) == len(cloud), "Incomplete isolated cache")
        with db:
            db.executemany("INSERT INTO native_nodes VALUES(?,?,?,?)", (
                (seq, n["id"], n["parent_id"] if n["depth"] else None, encode(n).decode())
                for seq, n in enumerate(native)))
            for key, entry in json.loads((folder / "manifest.json").read_bytes())["inventory"].items():
                data = (folder / key).read_bytes()
                if key.startswith("files/"):
                    db.execute("INSERT INTO attachments VALUES(?,?,?)",
                               (key.split("/", 1)[1], entry["sha256"], data))
                else:
                    db.execute("INSERT INTO source_files VALUES(?,?)", (key, data))
            replay(db, cloud, native, routes)
    finally:
        db.close()
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        database_checks(db)
        verify_file_roundtrip(db, folder)
        mapped = check_replay(db, cloud, native)
        mapped["isolated_capture_checks"] = exercise_routes(db) if routes else 0
        require(mapped["mapped_links"] == stats.get("links", 0)
                and mapped["mapped_mirrors"] == stats.get("resolved_mirrors", 0),
                "Incomplete remap")
    finally:
        db.close()
    receipt = dict(stats, **mapped, integrity="ok", fk_errors=0, live_restore=False,
                   database_sha256=digest(path.read_bytes()), source_sha256=expected_digest)
    save(dest / "readback.json", encode(receipt))
    return receipt


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["seal", "verify", "restore"])
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    try:
        if args.command == "seal":
            report = seal(args.source)
        elif args.command == "verify":
            report = verify(args.source, args.sha256)
        else:
            require(args.output and args.sha256, "Restore needs a destination and manifest SHA")
            report = restore(args.source, args.output, args.sha256)
        print(json.dumps({k: v for k, v in report.items() if not k.endswith("sha256")}))
    except (OSError, ValueError, KeyError, TypeError, ET.ParseError, sqlite3.Error) as exc:
        print(str(exc) if isinstance(exc, RecoveryError) else "Recovery inputs could not be verified")
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
