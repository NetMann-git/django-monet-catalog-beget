import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.test import SimpleTestCase


class FieldReviewTests(SimpleTestCase):
    def test_states(self):
        plan = dict(format="mooneta-merge-preview-v1", local_snapshot="a", server_snapshot="b",
                    pairs=[], pending=[dict(local_id=1, server_ids=[2])])
        with TemporaryDirectory() as root:
            path = Path(root) / "plan.json"
            for i, marker in enumerate(("Нет подтверждённых пар", "поля совпадают", "К первому расхождению")):
                if i == 1:
                    plan.update(pairs=[dict(local_id=1, server_id=2, uuid="c", changes=[])], pending=[])
                if i == 2:
                    plan["pairs"][0]["changes"].append(dict(field="notes", label="Заметки", local="<x>", server=None))
                path.write_text(json.dumps(plan))
                output = Path(root) / f"{i}.html"
                call_command("review_coin_fields", plan=path, output=output)
                html = output.read_text(encoding="utf-8")
                self.assertIn(marker, html)
                self.assertIn("Скачать решения в JSON", html)
                self.assertIn("Загрузить решения", html)
                self.assertEqual(html.count("<select "), int(i == 2))
                self.assertNotIn("<x>", html)
