import unittest

from agent.llm import ground
from agent.preprocess import build_context, parse, pick_subpages
from agent.schemas import Employee, Extraction, Person, Verdict
from agent.search import ground_founders, is_confirmed, match_profile

HTML = """<html><body><nav><a href="/about">About</a></nav><h1>Acme</h1>
<p>Jane Doe, CEO <a href="https://linkedin.com/in/jane"><svg></svg></a></p>
<script>var x="bad@script.io"</script>
<footer><a href="mailto:sales@acme.io">Mail</a></footer></body></html>"""


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.page = parse("https://acme.io/", HTML)

    def test_parse(self):
        self.assertEqual(self.page.emails, {"sales@acme.io"})
        self.assertIn("linkedin.com/in/jane", self.page.markdown)
        self.assertNotIn("script.io", self.page.markdown)

    def test_subpages(self):
        self.assertEqual(pick_subpages("acme.io", self.page.links), ["https://acme.io/about"])

    def test_budget(self):
        self.assertLessEqual(len(build_context([self.page, self.page], 100)), 102)

    def test_grounding(self):
        def person(name, employer):
            return Employee(name=name, role="CEO", employer=employer,
                            linkedin_url="https://linkedin.com/in/invented")

        data = Extraction(company_overview="A. B.", target_audience="Devs",
                          contact_emails=["fake@acme.io"], confidence=5,
                          key_people=[person("Jane Doe", "Acme"), person("Ghost", "Acme")])
        out = ground(data, [self.page], "acme")
        self.assertEqual(out.contact_emails, ["sales@acme.io"])
        self.assertEqual([(p.name, p.linkedin_url) for p in out.key_people], [("Jane Doe", None)])
        data.key_people = [person("Jane Doe", "Other Corp")]
        self.assertEqual(ground(data, [self.page], "acme").key_people, [])

    def test_profile_match(self):
        results = [{"url": "https://linkedin.com/in/x", "title": "Jane Doe - Other", "content": ""}]
        self.assertIsNone(match_profile("Jane Doe", "acme", results))

    def test_founder_grounding(self):
        results = [{"url": "https://linkedin.com/in/j", "title": "Jane Doe, founder", "content": ""}]
        out = ground_founders([Person(name="Jane Doe", role="Founder", linkedin_url="https://x.com/j"),
                               Person(name="Ghost", role="Founder", linkedin_url=None)], results)
        self.assertEqual([(p.name, p.linkedin_url) for p in out], [("Jane Doe", None)])

    def test_verification_needs_cited_yes(self):
        results = [{"url": "https://a.example/x"}]
        def verdict(answer, url):
            return Verdict(works_there=answer, actual_employer="?", evidence_url=url)
        self.assertTrue(is_confirmed(verdict("yes", "https://a.example/x"), results))
        self.assertFalse(is_confirmed(verdict("yes", "https://invented"), results))
        self.assertFalse(is_confirmed(verdict("unclear", "https://a.example/x"), results))


if __name__ == "__main__":
    unittest.main()
