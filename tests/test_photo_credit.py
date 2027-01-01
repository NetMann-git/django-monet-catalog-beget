from django.template.loader import render_to_string, get_template
from django.test import SimpleTestCase


class PhotoCreditTests(SimpleTestCase):
    def caption(self, **changes):
        photo = dict(credit="uCoin.net", source="https://i.ucoin.net/coin/78/117/78117538-2/gibraltar-1-crown-1981.jpg",
                     terms="публикация после разрешения правообладателя.",
                     terms_url="https://ru.ucoin.net/coin/gibraltar-1-crown-1981/?tid=62085")
        photo.update(changes)
        return render_to_string("coins/_photo_credit.html", {"photo": photo})

    def test_domain(self):
        html = self.caption()
        self.assertIn('href="https://ru.ucoin.net/coin/gibraltar-1-crown-1981/?tid=62085">публикация после разрешения правообладателя.</a>', html)
        self.assertIn('href="https://i.ucoin.net/coin/78/117/78117538-2/gibraltar-1-crown-1981.jpg"', html)
        self.assertIn('aria-label="Открыть оригинал фотографии"', html)
        self.assertNotIn("uCoin.net", html)
        self.assertNotIn("·", html)

    def test_author(self):
        html = self.caption(credit="A & B / example.org", terms="CC BY 2.0")
        self.assertIn(">A &amp; B</a> · ", html)
        self.assertIn(">CC BY 2.0</a>", html)
        self.assertIn(">Европейский центральный банк</a>", self.caption(credit="Европейский центральный банк"))

    def test_optional(self):
        html = self.caption(credit="https://a.example.com/a", terms="", terms_url="")
        self.assertEqual(html.count("href="), 1)
        self.assertNotIn("example.com", html)
        self.assertNotIn('href=""', self.caption(source=""))

    def test_templates(self):
        for name in "_coin_card _coin_detail_photo _coin_results euro_finder _helper_check _helper_years _guide_data".split():
            get_template("coins/" + name + ".html")
        get_template("home/coin_home.html")
