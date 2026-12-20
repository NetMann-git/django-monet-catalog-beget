from django.test import SimpleTestCase
from django.urls import resolve, reverse


class PeriodURLs(SimpleTestCase):
    def test_roundtrip(self):
        for key, public in [("ucoin-311", "coin-311"), ("empire", "empire")]:
            url = reverse("coin_period", args=["austria", key])
            self.assertEqual(url, f"/coins/austria/{public}/")
            self.assertEqual(resolve(url).kwargs["period_slug"], key)

    def test_redirect(self):
        query = "?year=2002&year=2003&view=table"
        response = self.client.get("/coins/austria/ucoin-311/" + query)
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response.url, "/coins/austria/coin-311/" + query)
