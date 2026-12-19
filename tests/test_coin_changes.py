import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.core.management import call_command, CommandError
from django.test import SimpleTestCase

from apps.products.management.commands.compare_coin_changes import SIDES, reconcile
from apps.products.management.commands.export_coin_collection import SPECIMEN_FIELDS


class ChangesTests(SimpleTestCase):
    def setUp(self):
        self.data = {}
        for k in SIDES:
            self.data[k] = dict(format="mooneta-specimen-snapshot-v1", snapshot_id=str(uuid4()),
                                created_at="2026-12-19T15:00:00Z", specimens=[])

    def add(self):
        row = dict(id=len(self.data["local"]["specimens"]) + 1, sync_uuid=str(uuid4()),
                   issue=dict(title="Рубль", year=1999), photos=[],
                   values=dict(dict.fromkeys(SPECIMEN_FIELDS), notes="", purchase_currency="RUB",
                               purchase_price="100.00", cancelled_receipt=False))
        for key in SIDES:
            entry = deepcopy(row)
            if "server" in key:
                entry["id"] += 100
            self.data[key]["specimens"].append(entry)
        return self.data["local"]["specimens"][-1], self.data["server"]["specimens"][-1]

    def test_initial_and_export(self):
        for i in range(17):
            left, right = self.add()
            left["values"]["updated_at"] = "ignored"
        with TemporaryDirectory() as root:
            opts = {k: Path(root) / k for k in (*SIDES, "output")}
            for key, data in self.data.items():
                opts[key].write_text(json.dumps(data))
            call_command("compare_coin_changes", **opts)
            result = json.loads((opts["output"] / "changes.json").read_text(encoding="utf-8"))
            self.assertEqual(result["counts"], {"unchanged": 17})
            self.assertIn("Без изменений", (opts["output"] / "review.html").read_text(encoding="utf-8"))
            with self.assertRaises(CommandError):
                call_command("compare_coin_changes", **opts)

    def test_edits(self):
        a,b = self.add()
        a["values"]["condition"] = "XF"
        a,b = self.add()
        b["values"]["notes"] = "server"
        a,b = self.add()
        a["values"]["notes"] = b["values"]["notes"] = "same"
        a,b = self.add()
        a["values"]["notes"] = "a"
        b["values"]["notes"] = "b"
        a,b = self.add()
        a["values"]["notes"] = "a"
        b["values"]["storage_location"] = "b"
        r = reconcile(self.data)
        self.assertEqual(r["counts"], dict(to_server=1, to_local=1, same=1, conflict=1, merge=1))
        merged = next(x for x in r["rows"] if x["status"] == "merge")
        self.assertEqual({c["action"] for c in merged["changes"]}, {"to_local", "to_server"})

    def test_linked(self):
        a,b = self.add()
        a["values"]["purchase_price"] = "150.00"
        b["values"]["purchase_currency"] = "EUR"
        a,b = self.add()
        a["values"]["sold_on"] = "2026-11-30"
        b["values"]["exchanged_on"] = "2026-11-30"
        a,b = self.add()
        b["photos"] = ["edge"]
        self.assertEqual(reconcile(self.data)["counts"], {"conflict": 2, "review": 1})

    def test_missing(self):
        for i in range(4):
            self.add()
        self.data["local"]["specimens"] = self.data["local"]["specimens"][:1]
        self.data["server"]["specimens"] = self.data["server"]["specimens"][1:3]
        self.data["server"]["specimens"][0]["values"]["notes"] = "changed"
        result = reconcile(self.data)
        self.assertEqual(result["counts"], dict(missing_local=1, missing_server=1, missing_both=1, delete_edit=1))
        self.assertEqual(result["conflicts"], 1)

    def test_new(self):
        for i in range(4):
            self.add()
        for side in SIDES[:2]:
            self.data[side]["specimens"] = []
        self.data["local"]["specimens"].pop(0)
        self.data["server"]["specimens"].pop(1)
        self.data["server"]["specimens"][-1]["values"]["notes"] = "changed"
        self.assertEqual(reconcile(self.data)["counts"], dict(new_local=1, new_server=1, new_both=1, new_conflict=1))

    def test_invalid(self):
        self.add()
        for key, value in (("base_server", "changed"), ("base_local", "changed")):
            item = self.data[key]["specimens"][0]["values"]
            item["notes"] = value
            with self.assertRaises(CommandError):
                reconcile(self.data)
            item["notes"] = ""
        self.data["local"]["created_at"] = "2025-01-01T10:00:00Z"
        with self.assertRaises(CommandError):
            reconcile(self.data)
        self.data["local"] = self.data["server"]
        with self.assertRaises(CommandError):
            reconcile(self.data)
