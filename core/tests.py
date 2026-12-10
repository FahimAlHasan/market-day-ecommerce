from django.test import TestCase


class HomePageTests(TestCase):
    def test_home_page_renders_storefront_foundation(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/home.html")
        self.assertContains(response, "A better kind of everyday shopping")
        self.assertContains(response, "The product collection is coming next.")
