"""Exercise mixed scans, native table cells and rotation without loading 31B weights."""
from pathlib import Path
import shutil
import tempfile
import unittest

import pymupdf as pdf

from documents import process_document
from translation import detect_language


class LayoutTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("tesseract"), "English Tesseract OCR required")
    def test_native_and_scanned_pages_preserve_positions(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            with pdf.open() as doc:
                page = doc.new_page(width=420, height=250)
                page.draw_rect((20,20,400,130), color=None, fill=(.80,.89,.99))
                page.insert_text((35,70), "The ocean", fontsize=18)
                page.insert_text((240,70), "Blue sky", fontsize=18)
                page.insert_text((35,110), "42%", fontsize=14)
                raster = page.get_pixmap(matrix=pdf.Matrix(2,2))
                scan = doc.new_page(width=420, height=250)
                scan.insert_image(scan.rect, pixmap=raster)
                rotated = doc.new_page(width=420, height=250)
                rotated.insert_text((35,70), "The ocean", fontsize=18)
                rotated.set_rotation(90)
                doc.save(folder / "original.pdf")
            def translate(text):
                return text.replace("The ocean", "海洋").replace("Blue sky", "青空")
            process_document(folder, translate, lambda **_: None, lambda: None)
            with pdf.open(folder/"translated.pdf") as result:
                self.assertEqual(len(result), 3)
                for idx, page in enumerate(result):
                    self.assertIn("海洋", page.get_text())
                    self.assertNotIn("The ocean", page.get_text())
                    self.assertTrue((folder / f"result-{idx+1}.png").is_file())
                    if idx < 2:
                        self.assertIn("青空", page.get_text())
                        self.assertGreater(page.search_for("青空")[0].x0, 220)
                self.assertIn("42%", result[0].get_text())
                self.assertLess(result[0].search_for("海洋")[0].x1, result[0].search_for("青空")[0].x0)
                self.assertEqual(result[2].rect, pdf.Rect(0,0,250,420))
                self.assertTrue(result[0].get_drawings())
                self.assertTrue(result[1].get_images())

    def test_language_detection(self):
        for value in ("漢字", "ｶﾀｶﾅ", "PDFを比較する", "これは英語ですか？"):
            self.assertEqual(detect_language(value), "ja")
        self.assertEqual(detect_language("A paper about PDFs."), "en")


if __name__ == "__main__":
    unittest.main()
