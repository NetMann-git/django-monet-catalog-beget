import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from django.core.management import call_command, CommandError
from django.test import SimpleTestCase

from apps.products.management.commands.export_coin_collection import SPECIMEN_FIELDS


class MergeTest(SimpleTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = {key: self.root / key for key in ("local", "server", "decisions")}
        self.data = dict(format="mooneta-reconciliation-pairs-v1",
                         pairs=[dict(local_id="1", server_id="1")],
                         different_pairs=[dict(local_id="2", server_id="2")])
        for side in ("local", "server"):
            uid = self.data[side + "_snapshot"] = str(uuid4())
            rows = [dict(id=i, issue=dict(title="coin", year=i if i < 4 else side),
                         values=dict(dict.fromkeys(SPECIMEN_FIELDS), notes="<script>" + side),
                         photos=[]) for i in range(1, 5)]
            self.files[side].write_text(json.dumps(dict(format="mooneta-specimen-snapshot-v1",
                                                        snapshot_id=uid, specimens=rows)))

    def make(self, output="out"):
        self.files["decisions"].write_text(json.dumps(self.data))
        call_command("preview_coin_merge", output=self.root / output, **self.files)
        return json.loads((self.root / output / "plan.json").read_text(encoding="utf-8"))

    def test_preview(self):
        plan = self.make()
        self.assertEqual(plan, self.make("second"))
        self.assertEqual(plan["add_to_server"], [2, 4])
        self.assertEqual(plan["add_to_local"], [2, 4])
        self.assertEqual(plan["pending"], [{"local_id": 3, "server_ids": [3]}])
        self.assertEqual(UUID(plan["pairs"][0]["uuid"]).version, 5)
        self.assertEqual(plan["pairs"][0]["changes"][0]["field"], "notes")
        html = (self.root / "out/preview.html").read_text(encoding="utf-8")
        self.assertEqual(html.count("<select "), 1)
        self.assertIn("mooneta-field-decisions-v1", html)
        self.assertNotIn("<script>local", (self.root / "out/preview.html").read_text(encoding="utf-8"))
        with self.assertRaises(CommandError):
            self.make()

    def test_invalid(self):
        for a, b in [(1, 1), (2, 2), (1, 3), (3, 1), (8, 8), (True, 4)]:
            self.data["pairs"].append(dict(local_id=a, server_id=b))
            with self.assertRaises(CommandError):
                self.make()
            self.data["pairs"].pop()
        self.data["server_snapshot"] = str(uuid4())
        with self.assertRaises(CommandError):
            self.make()
        self.assertFalse((self.root / "out").exists())
