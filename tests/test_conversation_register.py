import sqlite3
from contextlib import closing
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from workflowy_importer.cache import connect
from workflowy_importer.conversation_register import (
    CUTOFF, Conversation, collect, project, MARKER, NAMESPACE,
)

ID = "00000000-0000-4000-8000-000000000001"
OLD = "00000000-0000-4000-8000-000000000002"


class Fake:
    def __init__(self):
        self.nodes = [{"id": "root", "parent_id": None, "name": "Calendar"}]
    def export_nodes(self):
        return [n.copy() for n in self.nodes]
    def create_node(self, parent, name, note=None):
        ident = str(len(self.nodes))
        self.nodes.append(dict(id=ident, parent_id=parent, name=name, note=note))
        return ident
    def list_nodes(self, parent):
        return [n.copy() for n in self.nodes if n.get("parent_id") == parent]
    def get_node(self, ident):
        return next(n.copy() for n in self.nodes if n["id"] == ident)
    def update_node(self, ident, name):
        next(n for n in self.nodes if n["id"] == ident)["name"] = name


class RegisterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = connect(self.root/"cache.sqlite")
        self.addCleanup(self.db.close)
        self.api = Fake()
        self.item = Conversation("chatgpt", ID, CUTOFF, "A < B")
        self.lease = patch("workflowy_importer.conversation_register.writer")
        self.lease.start()
        self.addCleanup(self.lease.stop)

    def test_projection_and_idempotence_and_rename(self):
        self.assertEqual(project(self.api,self.db,[self.item],"root")["create"],3)
        self.assertEqual(len(self.api.nodes),1)
        self.assertEqual(project(self.api,self.db,[self.item],"root",apply=True)["create"],3)
        self.assertEqual(project(self.api,self.db,[self.item],"root",apply=True)["create"],0)
        self.assertIn("&lt;",self.api.nodes[-1]["name"])
        changed = Conversation("chatgpt",ID,CUTOFF,"New title")
        self.assertEqual(project(self.api,self.db,[changed],"root",apply=True)["update"],1)
        self.assertEqual(len(self.api.nodes),4)

    def test_old_excluded_and_missing_managed_node_stops(self):
        old = Conversation("chatgpt",OLD,date(2026,12,17),"Old")
        project(self.api,self.db,[old],"root",apply=True)
        self.assertEqual(len(self.api.nodes),1)
        project(self.api,self.db,[self.item],"root",apply=True)
        self.api.nodes.pop()
        with self.assertRaises(ValueError):
            project(self.api,self.db,[self.item],"root",apply=True)

    def test_pending_create_with_normalized_html_reconciles(self):
        item = Conversation("codex",ID,CUTOFF,"An apostrophe's test")
        project(self.api,self.db,[item],"root",apply=True)
        self.api.nodes[-1]["name"] = self.api.nodes[-1]["name"].replace("&#x27;","'")
        self.db.execute("UPDATE mappings SET node_id='pending' WHERE namespace=? AND external_key=?", (NAMESPACE,item.key))
        self.db.commit()
        self.assertEqual(project(self.api,self.db,[item],"root",apply=True)["create"],0)
        self.assertEqual(len(self.api.nodes),4)
        self.assertNotEqual(self.db.execute("SELECT node_id FROM mappings WHERE namespace=? AND external_key=?", (NAMESPACE,item.key)).fetchone()[0],"pending")

    def test_embedded_url_and_pending_autolink_repair(self):
        item = Conversation("codex",ID,CUTOFF,"Review https://example.test/a")
        self.assertIn("[link]",item.label)
        project(self.api,self.db,[item],"root",apply=True)
        self.api.nodes[-1]["name"] = f'<a href="{item.url}">Review </a><a href="https://example.test/a">example.test</a>'
        old = f'<a href="{item.url}">Review https://example.test/a</a>'
        import json
        self.db.execute("UPDATE mappings SET node_id='pending',metadata_json=? WHERE namespace=? AND external_key=?", (json.dumps({"name":old}),NAMESPACE,item.key))
        self.db.commit()
        self.assertEqual(project(self.api,self.db,[item],"root",apply=True)["update"],1)
        self.assertEqual(len(self.api.nodes),4)
        self.assertEqual(self.api.nodes[-1]["name"],item.label)

    def test_pending_create_is_not_replayed(self):
        project(self.api,self.db,[self.item],"root",apply=True)
        self.api.nodes.pop()
        self.db.execute("UPDATE mappings SET node_id='pending' WHERE namespace=? AND external_key=?", (NAMESPACE,self.item.key))
        self.db.commit()
        with self.assertRaises(ValueError):
            project(self.api,self.db,[self.item],"root",apply=True)
        self.assertEqual(len(self.api.nodes),3)

    def test_collect_excludes_reopened_old_chat_and_child_threads(self):
        h = self.root/"history"; c = self.root/"state"
        with closing(sqlite3.connect(h)) as db, db:
            db.execute("CREATE TABLE prompts(source,conversation_id,created_at,title,updated_at)")
            for ident, stamp, title in [(OLD,"2026-12-17T20:00:00Z","Old"),(OLD,"2026-12-18T02:00:00Z","Reopened"),(ID,"2026-12-17T23:15:00Z","New")]:
                db.execute("INSERT INTO prompts VALUES('chatgpt',?,?,?,?)",(ident,stamp,title,stamp))
        with closing(sqlite3.connect(c)) as db, db:
            db.execute("CREATE TABLE threads(id,created_at_ms,created_at,title,name,attached_thread_parent_id)")
            db.execute("INSERT INTO threads VALUES(?,1797558000000,0,'First prompt with private path','Native title',null)",(ID,))
            db.execute("INSERT INTO threads VALUES(?,1797558000000,0,'Child prompt','Child',?)",(OLD,ID))
        items = collect(h,c)
        self.assertEqual({i.key for i in items},{"chatgpt:"+ID,"codex:"+ID})
        self.assertEqual(items[0].day,CUTOFF)
        self.assertEqual(items[1].url,"codex://threads/"+ID)
        self.assertEqual(items[1].title,"Native title")

    def test_codex_title_index_and_pending_and_named_empty_prompt(self):
        h = self.root/"history"; c = self.root/"state"
        named = "00000000-0000-4000-8000-000000000003"
        blank = "00000000-0000-4000-8000-000000000004"
        with closing(sqlite3.connect(h)) as db, db:
            db.execute("CREATE TABLE prompts(source,conversation_id,created_at,title,updated_at)")
        with closing(sqlite3.connect(c)) as db, db:
            db.execute("CREATE TABLE threads(id,created_at_ms,created_at,title,name,attached_thread_parent_id)")
            db.executemany("INSERT INTO threads VALUES(?,1797558000000,0,?,?,null)",[
                (ID, "Sensitive long pasted prompt /home/private/file", None),
                (OLD, "Private prompt with attachments", ""),
                (named, "", "Real display name"),
                (blank, "", None),
            ])
        (self.root/"session_index.jsonl").write_text('{"id":"'+ID+'","thread_name":"Indexed display title"}\n'+
            '{"id":"'+named+'","thread_name":"Stale title"}\n'+'incomplete', encoding="utf-8")
        rows = {r.id:r.title for r in collect(h,c)}
        self.assertEqual(rows,{ID:"Indexed display title", OLD:"Conversazione Codex (titolo in attesa)", named:"Real display name"})


if __name__ == "__main__":
    unittest.main()
