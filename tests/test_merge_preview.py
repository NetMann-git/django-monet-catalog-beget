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

    def check_plan(self, plan, output="check", source="local"):
        decisions = dict(format="mooneta-field-decisions-v1", local_snapshot=plan["local_snapshot"],
                         server_snapshot=plan["server_snapshot"], decisions=[])
        for pair in plan["pairs"]:
            for change in pair["changes"]:
                item = dict(uuid=pair["uuid"], field=change["field"], source=source)
                if source:
                    item["value"] = change[source]
                decisions["decisions"].append(item)
        file = self.root / "fields.json"
        file.write_text(json.dumps(decisions))
        call_command("check_coin_merge", **self.files, fields=file, plan=self.root / "out/plan.json",
                     output=self.root / output)
        return json.loads((self.root / output / "check.json").read_text(encoding="utf-8"))

    def test_partial_and_tampered(self):
        plan = self.make()
        check = self.check_plan(plan, source=None)
        self.assertEqual((check["minimum"], check["maximum"]), (6, 7))
        self.assertIsNone(check["total"])
        self.assertFalse(check["ready"])
        self.assertEqual(check["unresolved"], 1)
        plan["pairs"][0]["changes"][0]["local"] = "tampered"
        with self.assertRaises(CommandError):
            self.check_plan(plan, "invalid")
        with self.assertRaises(CommandError):
            call_command("check_coin_merge", **self.files, plan=self.root / "check/check.json",
                         output=self.root / "invalid")
        self.assertFalse((self.root / "invalid").exists())

    def test_final_counts(self):
        self.data["different_pairs"].append(dict(local_id="3", server_id="3"))
        file = self.files["server"]
        data = json.loads(file.read_text())
        data["specimens"][0]["values"].update(sold_on="2025-01-01", sale_price="12.00", sale_currency="EUR")
        data["specimens"][1]["values"]["cancelled_receipt"] = True
        data["specimens"][2]["values"]["exchanged_on"] = "2024-12-01"
        file.write_text(json.dumps(data))
        plan = self.make()
        result = self.check_plan(plan, source="server")
        self.assertTrue(result["ready"])
        self.assertEqual((result["total"], result["active"], result["inactive"]), (7, 4, 3))
        self.assertEqual(self.check_plan(plan, "other")["active"], 5)
        self.assertNotIn("<script>server", (self.root / "check/check.html").read_text(encoding="utf-8"))

    def test_inconsistent_status(self):
        file = self.files["local"]
        data = json.loads(file.read_text())
        data["specimens"][0]["values"].update(sold_on="2025-01-01", exchanged_on="2025-01-02")
        file.write_text(json.dumps(data))
        result = self.check_plan(self.make())
        self.assertEqual(len(result["errors"][0]["messages"]), 2)
        self.assertFalse(result["ready"])

    def test_shared_candidates(self):
        from apps.products.management.commands.check_coin_merge import possible_matches
        rows = [dict(local_id=1, server_ids=[1, 2]), dict(local_id=2, server_ids=[1]),
                dict(local_id=3, server_ids=[2])]
        self.assertEqual(possible_matches(rows[:2]), 2)
        self.assertEqual(possible_matches(rows), 2)
