"""HTML fixture checks run with stdlib. PDF checks also use Chrome and optional PyMuPDF."""
from pathlib import Path
import tempfile
import unittest

import jobhunt

try:
    import pymupdf
except ImportError:
    pymupdf = None

ROOT = Path(__file__).resolve().parent
MASTER = ROOT / "templates/cv-master.html"
FIXTURES = ROOT / "tests/fixtures"


def resume_examples():
    master = MASTER.read_text(encoding="utf-8")
    head = master[master.index("<html"):master.index("<body>")]
    english_body = (FIXTURES / "resume-en-body.html").read_text(encoding="utf-8")
    russian_body = (FIXTURES / "resume-ru-body.html").read_text(encoding="utf-8")
    english = f"<!doctype html>\n{head}<body>\n{english_body}</body>\n</html>\n"
    russian_head = head.replace('lang="en"', 'lang="ru"').replace('Alex Example — CV', 'Алексей Примеров — резюме')
    russian = f"<!doctype html>\n{russian_head}<body>\n{russian_body}</body>\n</html>\n"
    earlier_experience = (FIXTURES / "resume-ru-earlier-experience.html").read_text(encoding="utf-8")
    long_cv = russian.replace("  <!-- Earlier experience for the extended fixture -->", earlier_experience.rstrip())
    return {"english": english, "russian": russian, "russian-long": long_cv}


class TestResumeLayout(unittest.TestCase):
    def test_provenance_on_profile_and_bullets(self):
        examples = {"master": MASTER.read_text(encoding="utf-8"), **resume_examples()}
        for name, html in examples.items():
            with self.subTest(name=name):
                claims = jobhunt.provenance(html)
                self.assertTrue(claims)
                self.assertTrue(all(source for source, _ in claims))
                self.assertIn('<li class="opt"', html)

    def test_english_fixture_has_typical_resume_length(self):
        body = (FIXTURES / "resume-en-body.html").read_text(encoding="utf-8")
        words = jobhunt.text(body, limit=None).split()
        word_count = sum(any(character.isalnum() for character in word) for word in words)
        self.assertGreaterEqual(word_count, 350)
        self.assertLessEqual(word_count, 450)

    @unittest.skipUnless(Path(jobhunt.CHROME).is_file() and pymupdf, "requires Chrome and PyMuPDF")
    def test_chrome_prints_extractable_a4_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            apps = Path(tmp) / "applications"
            examples = resume_examples()
            for name, html in examples.items():
                folder = apps / name
                folder.mkdir(parents=True)
                (folder / "cv.html").write_text(html, encoding="utf-8")
            done, failed = jobhunt.render(apps)
            self.assertEqual(failed, [])
            self.assertEqual(len(done), len(examples))
            self.assertEqual(jobhunt.pending_renders(apps), [])
            for name in examples:
                with self.subTest(name=name), pymupdf.open(apps / name / "cv.pdf") as pdf:
                    if name.endswith("-long"):
                        self.assertGreater(len(pdf), 1)
                    else:
                        self.assertEqual(len(pdf), 1)
                    texts = []
                    for page in pdf:
                        self.assertAlmostEqual(page.rect.width, 595, delta=2)
                        self.assertAlmostEqual(page.rect.height, 842, delta=2)
                        texts.append(page.get_text().strip())
                        self.assertTrue(texts[-1], "empty page")
                    content = " ".join(" ".join(texts).split())
                    markers = ("Alex Example", "Acme Payments", "English C1") if name == "english" else (
                        "Алексей Примеров", "распределённых систем", "Сентябрь 2021", "программная инженерия")
                    for marker in markers:
                        self.assertIn(marker.casefold(), content.casefold())
                    if name == "english":
                        self.assertLess(content.index("alex@example.com"), content.index("Backend engineer with"))
                        self.assertLess(content.index("Backend engineer with"), content.index("PROFESSIONAL EXPERIENCE"))
                        spans = (
                            span for block in pdf[0].get_text("dict")["blocks"]
                            for line in block.get("lines", []) for span in line["spans"]
                        )
                        summary = next(span for span in spans if span["text"].startswith("Backend engineer with"))
                        self.assertAlmostEqual(summary["size"], 10.5, delta=0.1)
                    else:
                        snippets = [snippet for _, snippet in jobhunt.provenance(examples[name])]
                        for snippet in snippets:
                            self.assertIn(snippet, content)
                        positions = [content.index(snippet) for snippet in snippets]
                        self.assertEqual(positions, sorted(positions))
                    if name.endswith("-long"):
                        self.assertIn("Мастерская Вебформ", " ".join(texts[-1].split()))
