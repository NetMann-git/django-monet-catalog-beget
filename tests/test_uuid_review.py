import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.core.management import call_command, CommandError
from django.test import SimpleTestCase

from apps.products.management.commands.export_coin_collection import SPECIMEN_FIELDS


class UUIDReviewTests(SimpleTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.opts = {k: self.root / k for k in ("local", "server", "output")}

    def row(self, pk, uid=None):
        return dict(id=pk, sync_uuid=uid or str(uuid4()), issue=dict(title="<coin>", year=2000),
                    values=dict.fromkeys(SPECIMEN_FIELDS), photos=[])

    def run_review(self, left, right):
        for name, rows in (("local", left), ("server", right)):
            data = dict(format="mooneta-specimen-snapshot-v1", snapshot_id=str(uuid4()), specimens=rows)
            self.opts[name].write_text(json.dumps(data))
        call_command("compare_coin_uuids", **self.opts)
        return json.loads((self.opts["output"] / "comparison.json").read_text(encoding="utf-8"))

    def test_separate_same_issue_and_number(self):
        result = self.run_review([self.row(i + 1) for i in range(16)], [self.row(1)])
        self.assertEqual(result["stats"]["total"], 17)
        self.assertEqual(result["pairs"], [])
        self.assertEqual(len(result["only_local"]), 16)
        self.assertEqual(len(result["only_server"]), 1)
        self.assertFalse((self.opts["output"] / "fields.html").exists())
        self.assertNotIn("<coin>", (self.opts["output"] / "review.html").read_text(encoding="utf-8"))
        with self.assertRaises(CommandError):
            call_command("compare_coin_uuids", **self.opts)

    def test_automatic(self):
        a, b = self.row(1), self.row(2)
        c, d = self.row(91, a["sync_uuid"]), self.row(92, b["sync_uuid"])
        c["values"]["updated_at"] = "2026"
        d["values"]["notes"] = "new"
        d["issue"]["year"] = 2001
        result = self.run_review([a, b], [d, c])
        self.assertEqual(result["stats"]["identical"], 1)
        self.assertEqual(result["stats"]["conflicts"], 1)
        self.assertEqual(result["stats"]["total"], 2)
        self.assertEqual({(p["local_id"], p["server_id"]) for p in result["pairs"]}, {(1, 91), (2, 92)})
        html = (self.opts["output"] / "fields.html").read_text(encoding="utf-8")
        self.assertEqual(html.count("<select "), 2)

    def test_bad_ids(self):
        row = self.row(1)
        for value in (None, "bad", row["sync_uuid"], "00000000-0000-0000-0000-000000000000"):
            with self.assertRaises(CommandError):
                self.run_review([], [row, dict(self.row(2), sync_uuid=value)])
        self.assertFalse(self.opts["output"].exists())

    def test_empty(self):
        self.assertEqual(self.run_review([], [])["stats"]["total"], 0)
