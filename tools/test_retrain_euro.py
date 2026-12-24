"""Run directly on the training computer."""
import base64
import io
import json
import unittest
from zipfile import ZipFile

import numpy as np
from PIL import Image

from retrain_euro_network import WEIGHTS, fit, split


class TrainingTests(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.labels = []
        for i in range(24):
            sig = base64.b64encode(bytes([i]) * 1440).decode()
            self.rows.append(dict(country='de', title=str(i), jubilee=False, signature=sig, unit=100))
            self.labels.append(dict(country='de', title=str(i), category='1', denomination='1 евро',
                                    file=f'photos/{i}.jpg', consent='mooneta-euro-362-v1'))

    def load(self, check_only=False):
        with ZipFile(io.BytesIO(), 'w') as archive:
            archive.writestr('labels.json', json.dumps(self.labels))
            for i, name in enumerate(dict.fromkeys(l['file'] for l in self.labels)):
                data = io.BytesIO()
                Image.new('RGB', (768, 768), (i, i, i)).save(data, 'JPEG')
                archive.writestr(name, data.getvalue())
            return split(archive, self.rows, check_only)

    def test_group_and_duplicate(self):
        self.labels.append(self.labels[0])
        self.labels.append(dict(self.labels[0], file='photos/99.jpg'))
        _, train, test, dropped = self.load()
        self.assertEqual(dropped, 1)
        self.assertEqual(len(train) + len(test), 25)
        self.assertFalse(set(i for _, i in train) & set(i for _, i in test))

    def test_same_design_distinct_units(self):
        self.rows[1].update(signature=self.rows[0]['signature'], unit=2)
        self.labels[1]['denomination'] = '2 цента'
        refs, train, test, _ = self.load()
        self.assertEqual(refs[1]['unit'], 2)
        self.assertFalse({refs[i]['signature'] for _, i in train} &
                         {refs[i]['signature'] for _, i in test})

    def test_conflicting_labels(self):
        self.labels.append(dict(self.labels[1], file=self.labels[0]['file']))
        with self.assertRaisesRegex(ValueError, 'размечено'):
            self.load()

    def test_reject(self):
        for key, value in [('approved', False), ('consent', ''), ('country', 'xx'),
                           ('denomination', '2 евро'), ('file', '../1.jpg')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.labels[0][key] = value
                try:
                    self.load()
                finally:
                    self.setUp()

    def test_too_few(self):
        self.labels = self.labels[:1]
        with self.assertRaisesRegex(ValueError, 'Недостаточно'):
            self.load()

    def test_check_only(self):
        self.labels = self.labels[:1]
        _, train, test, _ = self.load(check_only=True)
        self.assertEqual(train, [])
        self.assertEqual(len(test), 1)

    def test_fit(self):
        model = json.loads(WEIGHTS.read_text().split('window.euroWeights = ')[1].strip().rstrip(';'))
        original = json.dumps(model)
        x = np.random.default_rng(363).random((3, 5, 20))
        after = fit(model, x)
        self.assertNotEqual(model['w'], after['w'])
        self.assertEqual(json.dumps(model), original)
        self.assertEqual(fit(model, x), after)


if __name__ == '__main__':
    unittest.main()
