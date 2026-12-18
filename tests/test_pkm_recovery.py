from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import httpx

from workflowy_importer.api import WorkflowyAPIError, WorkflowyClient
from workflowy_importer.pkm_backup import (
    RecoveryError, digest, encode, index, private_directory, pull_attachments, save,
)
from workflowy_importer.pkm_recovery import NS, paired_backup, reconcile, restore, seal, verify


def key(i):
    return str(uuid.UUID(int=i))


def item(i, parent, priority, name, *, mirror=None, done=False):
    data = {"layoutMode": "bullets"}
    if mirror is not None:
        data["mirror"] = {"origin_id": key(mirror)}
    return {"id": key(i), "name": name, "note": None, "completed": done,
            "completedAt": 5 if done else None, "createdAt": 1, "modifiedAt": 4,
            "parent_id": key(parent) if parent else None, "priority": priority, "data": data}


def fixture():
    name = 'From <a href="https://workflowy.com/#/000000000006">right</a>'
    rows = [
        item(1, None, 1, "First"),
        item(2, 1, 1, name),
        item(3, None, 2, "Second"),
        item(4, 3, 1, "Upper", done=True),
        item(5, 3, 2, name, mirror=2),
        item(6, 3, 3, '<b>Lower</b> https://beta.workflowy.com/#/000000000002'),
    ]
    doc = ET.Element("opml")
    elements = {None: (ET.SubElement(doc, "body"), -1)}
    native = []
    for r in rows:
        meta = {}
        parent, depth = elements[r["parent_id"]]
        a = {NS + "id": r["id"], "text": r["name"]}
        if r["completed"]:
            a["_complete"] = "true"
        if r["id"] in {key(2), key(6)}:
            meta["s3_file_name"] = "same.png"
            meta["s3_file_object_folder"] = r["id"]
        if r["id"] == key(5):
            meta.update(is_mirror_root=True, original_id=key(2))
            a[NS + "mirror-origin-id"] = key(2)
            a["text"] = "Mirror"
        elements[r["id"]] = ET.SubElement(parent, "outline", a), depth + 1
        native.append({"id": r["id"], "name": r["name"], "depth": depth + 1,
                       "parent_id": r["parent_id"] or "None", "metadata": meta,
                       "completed_at": r["completedAt"]})
    return rows, native, ET.tostring(doc)


class FakeNative:
    def __init__(self, path):
        self.cache = path

    async def _call(self, tool, args):
        assert tool == "attachments_pull"
        return {"results": [{"res": {"local_file_path": str(self.cache / r["tree_item_id"])},
                             "err": None} for r in args["requests"]]}


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.folder = private_directory(self.root / "source")
        self.cloud, self.native, self.opml = fixture()

    def prepare(self):
        cache = private_directory(self.root / "cache")
        for i in [2, 6]:
            save(cache / key(i)[-12:], bytes([i]))
        records = asyncio.run(pull_attachments(
            FakeNative(cache), self.native, self.cloud, self.folder / "files", cache))
        save(self.folder / "stream.jsonl", b"".join(encode(r) for r in self.native))
        save(self.folder / "export.json", encode({"nodes": self.cloud[::-1]}))
        save(self.folder / "backup.opml", self.opml)
        save(self.folder / "roots.json", encode({"nodes": [self.cloud[0], self.cloud[2]]}))
        save(self.folder / "files.json", encode(records))
        save(self.folder / "routes.json", encode({
            "inbox": {"code": 200, "parents": [key(1)], "children": [key(2)],
                      "native": [key(1)[-12:]]},
            "calendar": {"code": 200, "parents": [key(3)], "children": [key(i) for i in (4, 5, 6)],
                         "native": [key(3)[-12:]]},
            "today": {"code": 404}}))
        seal(self.folder)
        return digest((self.folder / "manifest.json").read_bytes())

    def test_isolated_remap_including_completed_sibling_and_filename_collision(self):
        expected = self.prepare()
        output = self.root / "result"
        report = restore(self.folder, output, expected)
        self.assertEqual(report["mapped_nodes"], 6)
        self.assertEqual(report["mapped_mirrors"], 1)
        self.assertEqual(report["mapped_links"], 2)
        self.assertEqual(report["isolated_capture_checks"], 3)
        db = sqlite3.connect(output / "restored.sqlite3")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT content FROM attachments ORDER BY node_id").fetchall(),
                         [(b"\x02",), (b"\x06",)])
        self.assertEqual(db.execute("SELECT old_id,completed FROM replay WHERE new_parent="
                         "(SELECT new_id FROM replay WHERE old_id=?) ORDER BY priority",
                         (key(3),)).fetchall(), [(key(4), 1), (key(5), 0), (key(6), 0)])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM replay WHERE old_id=new_id").fetchone()[0], 0)
        with self.assertRaises(RecoveryError):
            restore(self.folder, output, expected)

    def test_corruption_and_orphan_are_blocking(self):
        expected = self.prepare()
        with self.assertRaises(RecoveryError):
            verify(self.folder, "0" * 64)
        (self.folder / "files" / key(2)).unlink()
        with self.assertRaises(RecoveryError):
            verify(self.folder, expected)
        self.cloud[1]["parent_id"] = key(9)
        with self.assertRaises(RecoveryError):
            reconcile(self.native, self.cloud, [self.cloud[0], self.cloud[2]], self.opml)

    def test_paired_generation_restores_files_without_inventing_route_proof(self):
        source_hash = self.prepare()
        backup = self.root / "next-generation"
        sha = paired_backup(self.cloud, self.folder, backup, evidence=(self.folder, source_hash))
        receipt = restore(backup, self.root / "isolated", sha)
        self.assertEqual(receipt["mapped_nodes"], 6)
        self.assertEqual(receipt["files"], 2)
        self.assertEqual(receipt["mapped_mirrors"], 1)
        self.assertFalse(receipt["independent_routes"])
        self.assertEqual(receipt["isolated_capture_checks"], 0)
        with self.assertRaises(RecoveryError):
            paired_backup(self.cloud, self.folder, backup, evidence=(self.folder, source_hash))

    def test_paired_generation_refuses_missing_or_replaced_file(self):
        source_hash = self.prepare()
        with self.assertRaises(RecoveryError):
            paired_backup(self.cloud, self.folder, self.root / "unproven")
        for field in ("s3_file_object_folder", "s3_file_name"):
            new = private_directory(self.root / ("native-" + field))
            _, native, opml = fixture()
            native[1]["metadata"][field] = "changed"
            save(new / "stream.jsonl", b"".join(encode(r) for r in native))
            save(new / "backup.opml", opml)
            with self.assertRaises(RecoveryError):
                paired_backup(self.cloud, new, self.root / field, evidence=(self.folder, source_hash))

    def test_crossed_order_or_stale_text_detected(self):
        for changed in ("priority", "name", "completed"):
            rows, desktop, xml = fixture()
            rows[3][changed] = {"priority": 4, "name": "mutated", "completed": False}[changed]
            with self.subTest(changed=changed), self.assertRaises(RecoveryError):
                reconcile(desktop, rows, [rows[0], rows[2]], xml)

    def test_bad_path_or_id_refused(self):
        folder = self.root / "git-tree"
        (folder / ".git").mkdir(parents=True)
        with self.assertRaises(RecoveryError):
            private_directory(folder / "output")
        indirect = self.root / "alias"
        indirect.symlink_to(self.folder)
        with self.assertRaises(RecoveryError):
            private_directory(indirect)
        with self.assertRaises(RecoveryError):
            index([self.cloud[0]] * 2)
        records = asyncio.run(pull_attachments(FakeNative(folder), self.native, self.cloud,
                                                self.folder / "files", self.folder))
        self.assertTrue(all(f["state"] == "unavailable" for f in records))

    def test_move_not_replayed_when_the_remote_result_is_unknown(self):
        for response in [httpx.ReadTimeout("no readback"), httpx.Response(503)]:
            calls = []

            def handle(request):
                calls.append(json.loads(request.content))
                if isinstance(response, Exception):
                    raise response
                return response

            with WorkflowyClient("fake") as client, patch("workflowy_importer.api.time.sleep"):
                client._client.close()
                client._client = httpx.Client(base_url="https://workflowy.invalid",
                                               transport=httpx.MockTransport(handle))
                with self.assertRaises(WorkflowyAPIError):
                    client.move_node(key(5), key(3), 1)
            self.assertEqual(calls, [{"parent_id": key(3), "position": 1}])
