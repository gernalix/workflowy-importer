import copy
import tempfile
import unittest
from pathlib import Path

from workflowy_importer.pkm_backup import index, RecoveryError
from workflowy_importer.pkm_live import apply, logical, rollback
from workflowy_importer.pkm_sandbox import Draft
from test_pkm_recovery import item, key


class FakeCloud:
    def __init__(self, rows):
        self.by = index(copy.deepcopy(rows))
        self.writes = 0

    def list_nodes(self, parent):
        return copy.deepcopy([n for n in self.by.values()
                              if n["parent_id"] == (None if parent == "None" else parent)])

    def export_nodes(self):
        return copy.deepcopy(list(self.by.values()))

    def mutate(self, fn):
        draft = Draft(self.export_nodes(), 200)
        result = fn(draft)
        self.by = draft.by
        self.writes += 1
        return result

    def create_node(self, parent, name, **kwargs):
        return self.mutate(lambda d: d.create(parent, name))

    def move_node(self, key, parent, position):
        def move(d):
            d.move(key, None if parent == "None" else parent)
            if isinstance(position, int):
                ids = [r["id"] for r in sorted(d.by.values(), key=lambda n: n["priority"])
                       if r["parent_id"] == d.by[key]["parent_id"] and r["id"] != key]
                ids.insert(position, key)
                for i, ident in enumerate(ids):
                    d.by[ident]["priority"] = 100 * (i + 1)
        self.mutate(move)

    def update_node(self, key, **kwargs):
        if "layout_mode" in kwargs:
            kwargs["layout"] = kwargs.pop("layout_mode")
        self.mutate(lambda d: d.edit(key, **kwargs))

    def mirror_node(self, key, parent, **kwargs):
        return self.mutate(lambda d: d.mirror(key, parent)), key

    def delete_mirror(self, key):
        def delete(d):
            origin = d.by[key]["data"]["mirror"]["origin_id"]
            d._index_view(origin, key, remove=True)
            del d.by[key]
        self.mutate(delete)

    def delete_node(self, key):
        self.mutate(lambda d: d.by.pop(key))


class LiveTests(unittest.TestCase):
    def test_roundtrip_and_conflict(self):
        rows = [item(1, None, 100, "A"), item(2, None, 200, "B"),
                item(3, 1, 100, "C"), item(4, 1, 200, "D")]
        cloud = FakeCloud(rows)
        draft = Draft(rows, 100)
        category = draft.create(key(2), "Category")
        draft.move(key(3), category)
        draft.edit(key(4), name="Changed", note="#example", layout="h2")
        draft.mirror(key(4), key(2))
        plan = draft.plan()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "transaction"
            result = apply(cloud, rows, plan, folder)
            self.assertEqual(result["writes"], 4)
            self.assertEqual(rollback(cloud, folder), 4)
            self.assertEqual(logical(cloud.by), logical(index(rows)))
            stale = copy.deepcopy(rows)
            stale[0]["name"] = "Concurrent change"
            changed = FakeCloud(stale)
            with self.assertRaises(RecoveryError):
                apply(changed, rows, plan, Path(tmp) / "blocked")
            self.assertEqual(changed.writes, 0)
