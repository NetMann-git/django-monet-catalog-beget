import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, TestCase

from apps.products.management.commands.export_coin_collection import SPECIMEN_FIELDS
from apps.products.management.commands.preview_coin_sync import Catalog, build
from apps.products.models import CoinIssue


def issue(year=2000):
    return dict(title="Один рубль", year=year, issuer="Россия", denomination="1 рубль",
                mint="М", variety="", catalog_number="1", country="ru", period="russia",
                system="rub", denomination_slug="1", category="1", type_title="Рубль", type_number="1")


def row(pk):
    return dict(id=pk, issue=issue(), sync_uuid=str(uuid4()), values=dict.fromkeys(SPECIMEN_FIELDS), photos=[])


def snapshot(rows):
    return dict(format="mooneta-specimen-snapshot-v1", snapshot_id=str(uuid4()), specimens=rows)


class PreviewTests(SimpleTestCase):
    def test_both_ways(self):
        plan = build(snapshot([row(i) for i in range(1, 17)]), snapshot([row(1)]),
                     Catalog([dict(id=123, issue=issue())]), Catalog([dict(id=456, issue=issue())]))
        self.assertEqual([a["target_issue_id"] for a in plan["actions"]], [456] * 16 + [123])
        self.assertEqual(plan["stats"]["blocked"], 0)

    def test_problems(self):
        a = dict(id=1, issue=issue())
        for rows, reason in (([], "missing"), ([a, dict(a, id=2)], "ambiguous"),
                             ([dict(a, issue=dict(issue(), title="Другой"))], "mismatch"),
                             ([dict(a, issue=dict(issue(), mint="СП"))], "missing")):
            plan = build(snapshot([row(1)]), snapshot([]), Catalog([a]), Catalog(rows))
            self.assertEqual(plan["actions"][0]["target"]["status"], reason)
            self.assertIsNone(plan["actions"][0]["target_issue_id"])
        self.assertEqual(Catalog([a]).find(issue(None))["status"], "incomplete")
        with self.assertRaises(CommandError):
            Catalog([a, a])

    def test_shared(self):
        a = row(1)
        b = dict(a, id=4, issue=issue(2001))
        cat = Catalog([dict(id=1, issue=issue()), dict(id=2, issue=issue(2001))])
        plan = build(snapshot([a]), snapshot([b]), cat, cat)
        self.assertFalse(plan["shared"][0]["aligned"])
        self.assertEqual(plan["actions"], [])
        self.assertEqual(plan["stats"]["shared_review"], 1)


class ExportTests(TestCase):
    def test_read_only(self):
        CoinIssue.objects.create(title="Рубль", issuer="Россия", denomination="1 рубль", year=2000)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = root / "catalog.json"
            with self.assertNumQueries(1) as queries:
                call_command("export_sync_catalog", output=catalog)
            self.assertTrue(queries[0]["sql"].lstrip().upper().startswith("SELECT"))
            args = dict(server_catalog=catalog, local=root/"local", server=root/"server", output=root/"out")
            a = row(1)
            a["issue"] = json.loads(catalog.read_text(encoding="utf-8"))["issues"][0]["issue"]
            args["local"].write_text(json.dumps(snapshot([a])))
            args["server"].write_text(json.dumps(snapshot([])))
            with self.assertNumQueries(1) as queries:
                call_command("preview_coin_sync", **args)
            self.assertTrue(queries[0]["sql"].lstrip().upper().startswith("SELECT"))
            self.assertTrue((args["output"] / "preview.html").exists())
            with self.assertNumQueries(0), self.assertRaises(CommandError):
                call_command("preview_coin_sync", local_catalog=catalog, **args)
