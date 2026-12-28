"""Behavioral tests for explicit page selection and source-preserving print copies."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile
import unittest
import zipfile

import pypdfium2 as pdfium
from PIL import ImageChops

from korea_rnd_mcp import pdf_output
from korea_rnd_mcp.pdf_output import audit_layout, compose, prepare_print_copy


def write_text_pdf(path: Path, pages: list[bytes], sizes: dict[int, tuple[int, int]] | None = None) -> None:
    """Write pages from raw content streams using one base font. They are upright A4 unless sizes gives an index another width and height."""
    kids = " ".join(f"{3+index*2} 0 R" for index in range(len(pages)))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode()]
    font = 3 + len(pages)*2
    for index, stream in enumerate(pages):
        objects.extend([
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {' '.join(map(str, (sizes or {}).get(index, (595, 842))))}] /Resources << /Font << /F1 {font} 0 R >> >> /Contents {4+index*2} 0 R >>".encode(),
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        ])
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    data, offsets = bytearray(b"%PDF-1.4\n"), [0]
    for index, item in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{index} 0 obj\n".encode() + item + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        data.extend(f"{offset:010} 00000 n \n".encode())
    data.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(data)


def text(x: int, y: int, value: str, size: int = 12) -> bytes:
    value = re.sub(r"([\\()])", r"\\\1", value)
    return f"BT /F1 {size} Tf {x} {y} Td ({value}) Tj ET ".encode()


def smaller(content: bytes, scale: float = 0.7, height: int = 595) -> bytes:
    """The content as Hancom prints it at a smaller zoom: shrunk towards a point 5 mm above and to the left of the paper's corner."""
    return f"q {scale} 0 0 {scale} {(scale - 1) * 14.17:.2f} {(1 - scale) * (height + 14.17):.2f} cm ".encode() + content + b"Q "


def striped_picture(x: int, y: int, width: int, height: int) -> bytes:
    """A picture whose columns, 4 points wide, are dark and light in turn."""
    columns = width // 4
    return f"q {width} 0 0 {height} {x} {y} cm BI /W {columns} /H 1 /CS /G /BPC 8 ID ".encode() + bytes(255 * (n % 2) for n in range(columns)) + b" EI Q "


def write_pdf(path: Path, rotation: int = 0) -> None:
    # Two differently coloured/text-labelled slots and a separate full page.
    streams = [b"1 0 0 rg 20 20 260 360 re f 0 0 1 rg 320 20 260 360 re f "
               b"0 0 0 rg BT /F1 16 Tf 40 200 Td (LEFT-A) Tj ET "
               b"BT /F1 16 Tf 340 200 Td (RIGHT-B) Tj ET",
               b"0 0 0 rg BT /F1 16 Tf 40 100 Td (FULL-C) Tj ET"]
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>"]
    for index, stream in enumerate(streams):
        objects.extend([
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 400] /Rotate {rotation} /Resources << /Font << /F1 7 0 R >> >> /Contents {4+index*2} 0 R >>".encode(),
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        ])
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    data, offsets = bytearray(b"%PDF-1.4\n"), [0]
    for index, item in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{index} 0 obj\n".encode() + item + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        data.extend(f"{offset:010} 00000 n \n".encode())
    data.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(data)


class PdfOutputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source.pdf"
        write_pdf(self.source)
        self.source_bytes = self.source.read_bytes()
        self.plan = {
            "sources": {"paired": {"path": "source.pdf", "sha256": sha256(self.source_bytes).hexdigest(), "pages": 2}},
            "expected_pages": 3,
            "pages": [
                {"logical_page": 1, "source": "paired", "page": 1, "crop": [0, 0, 300, 400],
                 "output_size": [600, 800], "identity": "left", "reason": "left slot reviewed", "expected_text": ["LEFT-A"]},
                {"logical_page": 2, "source": "paired", "page": 1, "crop": [300, 0, 600, 400],
                 "output_size": [600, 800], "identity": "right", "reason": "right slot reviewed", "expected_text": ["RIGHT-B"]},
                {"logical_page": 3, "source": "paired", "page": 2,
                 "identity": "full", "reason": "all columns reviewed", "expected_text": ["FULL-C"]},
            ],
        }

    def run_plan(self):
        path = self.root / "plan.json"
        path.write_text(json.dumps(self.plan), encoding="utf-8")
        return compose(path, self.root / "output.pdf")

    def test_vector_slots_pixel_equivalence_and_source_preservation(self):
        report = self.run_plan()
        self.assertEqual(self.source.read_bytes(), self.source_bytes)
        self.assertEqual(report["visual_review"], "pending")
        with pdfium.PdfDocument(self.source) as source, pdfium.PdfDocument(self.root / "output.pdf") as output:
            self.assertEqual(len(output), 3)
            for index in range(2):
                with closing(source[0]) as original, closing(output[index]) as selected:
                    bitmap = original.render(scale=2)
                    expected = bitmap.to_pil().copy().crop((index*600, 0, (index+1)*600, 800))
                    bitmap.close()
                    bitmap = selected.render(scale=1)
                    actual = bitmap.to_pil().copy()
                    bitmap.close()
                    self.assertIsNone(ImageChops.difference(expected, actual).getbbox())
                    self.assertTrue(any(obj.type == pdfium.raw.FPDF_PAGEOBJ_TEXT for obj in selected.get_objects()))
                    self.assertFalse(any(obj.type == pdfium.raw.FPDF_PAGEOBJ_IMAGE for obj in selected.get_objects()))
                    with closing(selected.get_textpage()) as text:
                        visible = text.get_text_bounded()
                        self.assertIn(["LEFT-A", "RIGHT-B"][index], visible)
                        self.assertNotIn(["RIGHT-B", "LEFT-A"][index], visible)
            with closing(source[1]) as original, closing(output[2]) as selected:
                self.assertEqual(original.get_size(), selected.get_size())
                a, b = original.render(), selected.render()
                self.assertIsNone(ImageChops.difference(a.to_pil(), b.to_pil()).getbbox())
                a.close()
                b.close()

    def test_mismatch_and_invalid_mapping_refused_before_publication(self):
        mutations = [
            lambda: self.plan["sources"]["paired"].update(sha256="0"*64),
            lambda: self.plan.update(expected_pages=4),
            lambda: self.plan["pages"][1].update(logical_page=1),
            lambda: self.plan["pages"][0].update(crop=[0, 0, 601, 400]),
            lambda: self.plan["pages"][0].update(expected_text=["RIGHT-B"]),
            lambda: self.plan["pages"][0].update(output_size=[0, 800]),
        ]
        baseline = json.dumps(self.plan)
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.plan = json.loads(baseline)
                mutate()
                with self.assertRaises(ValueError):
                    self.run_plan()
                self.assertFalse((self.root / "output.pdf").exists())
                self.assertEqual(self.source.read_bytes(), self.source_bytes)

    def test_rotated_crop_refused_and_existing_output_preserved(self):
        write_pdf(self.source, rotation=90)
        self.plan["sources"]["paired"]["sha256"] = sha256(self.source.read_bytes()).hexdigest()
        self.plan["pages"][0]["expected_text"] = []
        with self.assertRaisesRegex(ValueError, "unrotated"):
            self.run_plan()
        destination = self.root / "output.pdf"
        destination.write_bytes(b"existing document")
        with self.assertRaises(ValueError):
            self.run_plan()
        self.assertEqual(destination.read_bytes(), b"existing document")

    def test_print_copy_changes_only_existing_setting(self):
        source = self.root / "source.hwpx"
        settings = b'<settings xmlns:config="urn:config"><config:config-item name="PrintMethod" type="short">4</config:config-item></settings>'
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("mimetype", b"application/hwp+zip")
            archive.writestr("settings.xml", settings)
            archive.writestr("Contents/section0.xml", b"<original-form/>")
        original = source.read_bytes()
        output = self.root / "print0.hwpx"
        report = prepare_print_copy(source, output, 0, sha256(original).hexdigest())
        self.assertEqual(report["previous_print_method"], 4)
        self.assertEqual(source.read_bytes(), original)
        with zipfile.ZipFile(source) as before, zipfile.ZipFile(output) as after:
            self.assertEqual(before.namelist(), after.namelist())
            for name in before.namelist():
                expected = settings.replace(b">4<", b">0<") if name == "settings.xml" else before.read(name)
                self.assertEqual(after.read(name), expected)
        with self.assertRaisesRegex(ValueError, "SHA256"):
            prepare_print_copy(source, self.root / "stale.hwpx", 0, "0"*64)

    def test_a_smaller_print_copy_changes_only_how_the_document_prints(self):
        source, target = self.root / "source.hwpx", self.root / "small.hwpx"

        def copy(widest=842, **values):
            settings = "<settings>" + "".join(f'<config-item name="{name}" type="short">{value}</config-item>' for name, value in {"PrintMethod": 0, "ZoomX": 100, "ZoomY": 100, **values}.items() if value is not None) + "</settings>"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("settings.xml", settings)
                archive.writestr("Contents/section0.xml", b"<original-form/>")
            method, scale = pdf_output.smaller_print_copy(source, target, widest)
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(archive.read("Contents/section0.xml"), b"<original-form/>")
                return method, round(scale, 4), re.findall(r">(\d+)<", archive.read("settings.xml").decode())

        self.assertEqual(copy(), (0, 0.7, ["0", "70", "70"]))
        self.assertEqual(copy(1191), (0, 0.49, ["0", "49", "49"]))  # Sideways A3.
        self.assertEqual(copy(PrintMethod=4), (4, 0.7, ["0", "70", "70"]))
        self.assertEqual(copy(ZoomX=95, ZoomY=95), (0, 0.7368, ["0", "70", "70"]))
        for values, message in (({"ZoomX": 70, "ZoomY": 70}, "already prints at 70 x 70 %"), ({"ZoomY": 90}, "already prints at 100 x 90 %"), ({"ZoomY": None}, "one existing short ZoomY")):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, message):
                copy(**values)

    def test_a_sideways_page_gets_back_the_columns_its_first_print_lacks(self):
        first, second, output = (self.root / name for name in ("first.pdf", "second.pdf", "whole.pdf"))
        left = text(30, 520, "Goals of the project") + text(30, 450, "Year 1") + b"0 0 0 RG 20 100 500 400 re S "
        whole = left + b"520 100 290 400 re S " + text(700, 450, "Basis of the goal")
        picture = b"0 0 1 rg 100 100 600 400 re f "
        # Upright; columns missing; complete; other words; the same words with another frame; a picture and no words.
        first_pages = [text(60, 700, "Upright page"), left, whole, left, left, picture]
        second_pages = [smaller(page) for page in (text(60, 700, "Upright page"), whole, whole, text(30, 520, "A page of another document"), text(30, 520, "Goals of the project") + b"0 0 0 RG 300 200 20 20 re S ", picture)]
        sizes = {index: (842, 595) for index in range(1, 6)}
        write_text_pdf(first, first_pages, sizes)
        write_text_pdf(second, second_pages, sizes)
        self.assertEqual(pdf_output.wide_pages(first), dict.fromkeys(range(2, 7), 842.0))
        self.assertEqual(pdf_output.restore_wide_pages(first, second, output, 0.7), ([2], [4, 5]))
        with pdf_output.open_pdf(output) as restored, pdf_output.open_pdf(first) as before:
            self.assertEqual([restored.get_page_size(index) for index in range(len(restored))], [before.get_page_size(index) for index in range(len(before))])
            with closing(restored[1]) as page, closing(before[2]) as complete, closing(page.get_textpage()) as words, closing(complete.get_textpage()) as expected:
                self.assertEqual(words.get_text_range(), expected.get_text_range())
                for index in (0, words.count_chars() - 1):
                    for value, wanted in zip(words.get_charbox(index), expected.get_charbox(index)):
                        self.assertAlmostEqual(value, wanted, delta=0.5)
                drawn, wanted = pdf_output._page_image(page), pdf_output._page_image(complete)
                self.assertEqual((pdf_output._more_dots(drawn, wanted), pdf_output._more_dots(wanted, drawn)), (0, 0))
        # A complete PDF is left as it is, and so is one whose second print has other pages.
        self.assertEqual(pdf_output.restore_wide_pages(output, second, self.root / "again.pdf", 0.7), ([], [4, 5]))
        write_text_pdf(second, second_pages[:2], sizes)
        self.assertEqual(pdf_output.restore_wide_pages(first, second, self.root / "again.pdf", 0.7), ([], [2, 3, 4, 5, 6]))
        self.assertFalse((self.root / "again.pdf").exists())

    def restored(self, first, second, size=(842, 595), scale=0.7, turn=0):
        """What becomes of one sideways page, given its contents in the first print and, at full size, in the second, and the words on it afterwards."""
        paths = [self.root / name for name in ("first.pdf", "second.pdf", "whole.pdf")]
        paths[2].unlink(missing_ok=True)
        write_text_pdf(paths[0], [first], {0: size})
        write_text_pdf(paths[1], [smaller(second, scale, size[1])], {0: size})
        if turn:
            with pdfium.PdfDocument(paths[0].read_bytes()) as document:
                document[0].set_rotation(turn)
                document.save(paths[0])
        found = pdf_output.restore_wide_pages(*paths, scale)
        self.assertEqual(paths[2].is_file(), bool(found[0]))
        return "restored" if found == ([1], []) else "left" if found == ([], [1]) else "kept", pdf_output.printed_text(paths[2] if found[0] else paths[0])

    def test_what_the_second_print_has_more_or_less_decides_about_a_page(self):
        words, frame, cell = text(30, 520, "Goals of the project"), b"0 0 0 RG 20 100 500 400 re S ", b"0 0 0 RG 520 100 290 400 re S "
        dark = b"0 0 1 rg 100 100 600 400 re f "
        for name, first, second, result in (
                ("an empty form without words", frame, frame + cell, "restored"),
                ("a small empty cell beside a dark picture", dark, dark + b"0 0 0 RG 760 300 40 12 re S ", "restored"),
                ("light grey lines", b"0.8 G 20 100 500 400 re S ", b"0.8 G 20 100 500 400 re S 520 100 290 400 re S ", "restored"),
                ("one more digit", words + frame, words + frame + text(760, 300, "1"), "restored"),
                ("one more dash, too small to count as drawn", words + frame, words + frame + text(760, 300, "-", 6), "restored"),
                ("nothing more", words + frame, words + frame, "kept"),
                ("a light grey cell less, more at the right", words + b"0.8 G 20 100 500 400 re S ", words + cell, "left"),
                ("one letter less, more at the right", words + text(400, 300, "12.5"), words + text(400, 300, "12.") + cell, "left"),
                ("one letter less beside a dark picture", dark + text(30, 520, "12.5"), dark + text(30, 520, "12.") + cell, "left"),
                ("another page number, the missing digit beside it and at the right", words + frame + text(410, 30, "- 33 -"), words + frame + cell + text(410, 30, "- 34 -") + text(700, 450, "3 years"), "left"),
                ("another number of pages", words + frame + text(410, 30, "5 / 102"), words + frame + cell + text(410, 30, "5 / 103") + text(700, 450, "2 years"), "left"),
                ("the words elsewhere", words + text(400, 300, "12.5"), words + text(400, 200, "12.5"), "left")):
            with self.subTest(name):
                self.assertEqual(self.restored(first, second)[0], result)
        # In the second print the cells that were missing follow the rating, and PDFium takes its last sign for a hyphen that divides a word.
        table = text(30, 300, "Company A") + text(480, 300, "BB-")
        beside = text(560, 314, "Rating agency") + text(560, 300, "2026.05") + text(560, 286, "valid one year")
        result, printed = self.restored(words + table + text(30, 80, "(Note) as of June") + frame, words + table + beside + text(30, 80, "(Note) as of June") + frame + cell)
        self.assertEqual((result, "valid one year" in printed), ("restored", True))
        # A turned page cannot be set back to full size, however little the first print has on it.
        dot = b"0 0 0 rg 30 520 4 4 re f "
        for first, second in ((words + frame, words + frame + cell), (text(30, 520, "A", 6), text(30, 520, "A", 6) + text(700, 450, "Basis of the goal")), (dot, dot + cell)):
            self.assertEqual(self.restored(first, second, turn=180)[0], "left")

    def test_what_a_smaller_a3_print_puts_beyond_the_edge_of_the_paper_comes_back(self):
        # At 49 % everything less than 15 pt from the left edge is drawn beside the paper.
        near = text(4, 700, "Year 1") + b"0 0 0 RG 3 100 500 600 re S "
        result, words = self.restored(near, near + text(900, 700, "Basis of the goal"), size=(1191, 842), scale=0.49)
        self.assertEqual(result, "restored")
        self.assertIn("Year 1", words)
        self.assertIn("Basis of the goal", words)

    def test_every_restored_page_goes_back_to_its_own_place(self):
        name = lambda number: text(30, 520, f"Page {number}") + b"0 0 0 RG 20 100 500 400 re S "
        sizes, paths = dict.fromkeys((1, 2, 4), (842, 595)), [self.root / name for name in ("first.pdf", "second.pdf", "whole.pdf")]
        write_text_pdf(paths[0], [name(number) for number in range(1, 7)], sizes)
        write_text_pdf(paths[1], [smaller(name(number) + text(700, 450, f"Basis {number}")) for number in range(1, 7)], sizes)
        self.assertEqual(pdf_output.restore_wide_pages(*paths, 0.7), ([2, 3, 5], []))
        self.assertEqual([whole.split() for whole, _, _ in pdf_output.printed_pages(paths[2])],
                         [["Page", str(number)] + (["Basis", str(number)] if number in (2, 3, 5) else []) for number in range(1, 7)])

    def test_a_sideways_page_is_found_again_when_the_pages_before_it_break_differently(self):
        frame, basis = b"0 0 0 RG 20 100 500 400 re S ", text(700, 450, "Basis of the goal")
        upright, goals, results = text(60, 700, "Upright page"), text(30, 520, "Goals") + frame, text(30, 520, "Results") + frame
        paths = [self.root / name for name in ("first.pdf", "second.pdf", "whole.pdf")]
        write_text_pdf(paths[0], [upright, goals, upright, results], dict.fromkeys((1, 3), (842, 595)))
        write_text_pdf(paths[1], [smaller(page) for page in (upright, upright, goals + basis, results + basis)], dict.fromkeys((2, 3), (842, 595)))
        self.assertEqual(pdf_output.restore_wide_pages(*paths, 0.7), ([2, 4], []))
        self.assertEqual([whole.split() for whole, _, _ in pdf_output.printed_pages(paths[2])],
                         [["Upright", "page"], ["Goals", "Basis", "of", "the", "goal"], ["Upright", "page"], ["Results", "Basis", "of", "the", "goal"]])
        # A sideways page more, or one of another size, and nothing says which belongs to which.
        for size in ((842, 595), (1191, 842)):
            write_text_pdf(paths[1], [smaller(page) for page in (upright, goals + basis, upright, results + basis, upright)], {1: (842, 595), 3: (842, 595), 4: (842, 595)} if size[0] == 842 else {1: (842, 595), 3: size})
            self.assertEqual(pdf_output.restore_wide_pages(paths[0], paths[1], self.root / "again.pdf", 0.7), ([], [2, 4]))
        # With printed page numbers the page that has moved is left: from the second print it would bring a number that stands on another page as well.
        number = lambda page: text(410, 30, f"- {page} -")
        write_text_pdf(paths[0], [upright, goals + number(2), upright, results + number(4)], dict.fromkeys((1, 3), (842, 595)))
        write_text_pdf(paths[1], [smaller(page) for page in (upright, upright, goals + basis + text(700, 400, "2 years") + number(3), results + basis + number(4))], dict.fromkeys((2, 3), (842, 595)))
        self.assertEqual(pdf_output.restore_wide_pages(*paths, 0.7), ([4], [2]))
        self.assertEqual([page["printed_page"] for page in pdf_output.read_pages(paths[2])], [None, "2", None, "4"])

    def test_missing_or_duplicate_print_setting_refused(self):
        for count in (0, 2):
            source = self.root / f"bad-{count}.hwpx"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("settings.xml", b"<settings>" + b'<config-item name="PrintMethod" type="short">4</config-item>'*count + b"</settings>")
            output = self.root / f"bad-{count}-out.hwpx"
            with self.assertRaises(ValueError):
                prepare_print_copy(source, output, 0, sha256(source.read_bytes()).hexdigest())
            self.assertFalse(output.exists())

    def audit_pages(self, pages):
        path = self.root / "layout.pdf"
        write_text_pdf(path, pages)
        original = path.read_bytes()
        report = audit_layout(path)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(report["visual_review"], "pending")
        self.assertEqual(report["sha256"], sha256(original).hexdigest())
        return report

    def test_audit_flags_page_end_heading_and_excludes_page_number(self):
        filled = b"0 0 0 RG 50 80 495 650 re S "
        report = self.audit_pages([
            filled + text(60, 500, "Body sentence with a period.") + text(60, 90, "1-1. Scope of work") + text(290, 40, "- 7 -"),
            filled + text(60, 700, "Evidence paragraph follows here.") + text(60, 90, "Closing sentence ends here.") + text(290, 40, "- 8 -"),
        ])
        found = [c for c in report["candidates"] if c["kind"] == "page_end_heading"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["page"], 1)
        self.assertEqual(found[0]["printed_page"], "7")
        self.assertEqual(found[0]["last_line"], "1-1. Scope of work")
        self.assertEqual(found[0]["next_first_line"], "Evidence paragraph follows here.")

    def test_a_table_drawn_to_the_very_end_of_the_paper_is_reported(self):
        light = b"q 595 0 0 842 0 0 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \xf0 EI Q "
        report = self.audit_pages([
            text(60, 700, "Long table") + b"0 0 0 RG 50 -200 495 880 re S " + text(60, 100, "Row 40") + text(60, -20, "Row 41"),
            text(60, 700, "A table that ends on the paper.") + b"0 0 0 RG 50 20 495 660 re S ",
            # A coloured cover, and a picture over the whole page with marks as thin as the lines of a table.
            b"0.1 0.2 0.5 rg 0 0 595 842 re f ",
            striped_picture(0, 0, 595, 842),
            # The lines of a table beside a picture in its last row, and the one line of a merged cell at the side.
            striped_picture(200, -100, 200, 300) + text(60, 100, "Row 9") + b"0 0 0 RG 50 -200 495 880 re S ",
            text(60, 100, "Row 7") + b"0 0 0 RG 50 -200 m 50 680 l S 50 90 495 590 re S ",
            # The line under the last printed row right at the end of the paper, and a page with a light picture behind it.
            text(60, 100, "Row 5") + b"0 0 0 RG 0.5 w 50 1.9 495 700 re S ",
            light + text(60, 100, "Row 3") + b"0 0 0 RG 50 -200 495 880 re S ",
            light + text(60, 100, "A page with a light picture behind it."),
            # A line along the end of the paper is no table, and a table that ends just above it is whole.
            text(60, 100, "A page with a line at its foot.") + b"0 0 0 RG 50 1.9 m 545 1.9 l S ",
            text(60, 100, "Row 2") + b"0 0 0 RG 50 7 495 680 re S ",
            # A page number or a line of text right above a coloured band at the foot.
            b"0.1 0.2 0.5 rg 0 0 595 4 re f 0 g " + text(290, 7, "- 18 -"),
            b"0.1 0.2 0.5 rg 0 0 595 6 re f 0 g " + text(200, 9, "Institute of Examples, 12 Road"),
            # The last line of a table in the last 4 points of the paper, and right above them.
            text(60, 100, "Row 6") + b"0 0 0 RG 0.5 w 50 2.6 495 700 re S ",
            text(60, 100, "Row 8") + b"0 0 0 RG 0.5 w 50 4.9 495 700 re S ",
        ])
        self.assertEqual([(c["page"], c["last_line"]) for c in report["candidates"] if c["kind"] == "table_cut_at_page_end"], [(1, "Row 40"), (5, "Row 9"), (6, "Row 7"), (7, "Row 5"), (8, "Row 3"), (14, "Row 6")])

    def test_how_far_to_the_right_a_page_is_drawn_on(self):
        path = self.root / "reach.pdf"
        write_text_pdf(path, [b"0 0 0 RG 40 600 200 100 re S [2 2] 0 d 300 400 m 300 500 l S [] 0 d 0.8 G 350 200 100 100 re S "])
        reach = pdf_output.printed_reach(path, 0)
        self.assertEqual(len(reach), 2 * 842)
        for low, high, right in ((610, 690, 240), (410, 490, 300), (210, 290, 450), (510, 590, 0)):
            rows = {round(end) for end in reach[2 * (842 - high):2 * (842 - low)]}
            self.assertTrue(all(abs(end - right) <= 1 for end in rows), (right, rows))

    def test_a_number_drawn_below_the_paper_is_not_the_page_number(self):
        path = self.root / "below.pdf"
        write_text_pdf(path, [text(60, 700, "Body of the page") + text(290, 40, "- 8 -") + text(60, -30, "9"), text(60, 500, "Left") + text(700, 500, "Right")], {1: (842, 595)})
        self.assertEqual(pdf_output.read_pages(path)[0]["printed_page"], "8")
        upright, sideways = pdf_output.printed_pages(path)
        self.assertEqual(("9" in upright[0], "9" in upright[1], upright[2]), (True, False, None))
        self.assertEqual((sideways[1].split(), sideways[2].split()), (["Left", "Right"], ["Right"]))
        self.assertIn("9", pdf_output.printed_text(path))
        # The lines in the bottom margin of a page, for a page number that a table runs over.
        self.assertEqual(pdf_output.text_near_the_end(path, 0, 60).split(), ["-", "8", "-"])

    def test_a_page_number_is_looked_for_as_far_from_the_edge_on_a_sideways_page_as_on_an_upright_one(self):
        path = self.root / "numbers.pdf"
        write_text_pdf(path, [text(60, 400, "Body") + text(60, 75, "7") + text(290, 60, "- 8 -"), text(60, 400, "Body") + text(60, 75, "7") + text(410, 60, "- 9 -")] + [text(60, 400, "Body") + text(60, 75, "7")] * 2, {1: (842, 595), 3: (842, 595)})
        self.assertEqual([page["printed_page"] for page in pdf_output.read_pages(path)], ["8", "9", None, None])

    def test_a_pdf_that_cannot_be_opened_says_why_and_what_to_ask_for(self):
        locked, broken = self.root / "잠긴 견적서.pdf", self.root / "깨진 견적서.pdf"
        write_text_pdf(locked, [text(60, 700, "Quotation")])
        key = b"/Encrypt << /Filter /Standard /V 1 /R 2 /P -4 /O <" + b"11" * 32 + b"> /U <" + b"22" * 32 + b"> >> /ID [<00> <00>]"
        locked.write_bytes(locked.read_bytes().replace(b"/Root 1 0 R", b"/Root 1 0 R " + key))
        broken.write_bytes(b"%PDF-1.4 cut off")
        for path, reason in ((locked, "Incorrect password"), (broken, "Data format error")):
            with self.assertRaisesRegex(ValueError, f"{path.name} cannot be opened: .*{reason}.*without one; otherwise export it again"):
                audit_layout(path)

    def test_audit_keeps_two_line_heading_and_skips_table_rows_and_contents(self):
        filled = b"0 0 0 RG 50 80 495 650 re S "
        report = self.audit_pages([
            filled + text(60, 110, "1-1. Long heading that wraps") + text(60, 92, "onto a second line"),
            filled + text(60, 700, "Next page body.") + text(60, 90, "1. Sensor unit" + " "*2) + text(400, 90, "300"),
            filled + text(60, 700, "Contents page.") + text(60, 90, "2. Budget ........ 115"),
            filled + text(60, 700, "Table notes.") + text(60, 110, "4) Ratio of the indirect cost") + text(60, 92, "* Footnote under the table"),
            filled + text(60, 700, "Last page body."),
        ])
        pages = [c["page"] for c in report["candidates"] if c["kind"] == "page_end_heading"]
        self.assertEqual(pages, [1])

    def test_a_sentence_running_onto_the_next_page_is_not_a_heading(self):
        filled = b"0 0 0 RG 50 80 495 650 re S "
        report = self.audit_pages([
            filled + text(60, 110, "1) The prototype meets the pass rate of 90 percent, the") + text(60, 92, "runout of 5 um and the cycle time of 9 minutes before"),
            filled + text(60, 700, "shipping.") + text(60, 600, "Next item.") + text(60, 90, "2) The second prototype"),
            filled + text(60, 700, "Next page body."),
        ])
        self.assertEqual([c["page"] for c in report["candidates"] if c["kind"] == "page_end_heading"], [2])

    def test_audit_flags_a_table_title_left_at_the_page_foot(self):
        filled = b"0 0 0 RG 50 80 495 650 re S "
        report = self.audit_pages([
            filled + text(60, 500, "Body sentence with a period.") + text(60, 90, "<Performance targets>"),
            filled + text(60, 700, "Indicator row of the table") + text(60, 90, "Closing sentence ends here."),
        ])
        found = [(c["page"], c["last_line"]) for c in report["candidates"] if c["kind"] == "page_end_heading"]
        self.assertEqual(found, [(1, "<Performance targets>")])
        self.assertTrue(pdf_output._HEADING_LINE.match("<연구개발성과 성능 목표>"))
        self.assertFalse(pdf_output._HEADING_LINE.match("<그림 F01> 현행 대비 목표"))

    def test_a_number_in_a_sentence_is_not_the_number_of_a_heading(self):
        for heading in ("1. 연구개발과제의 필요성", "1-2-1. 시험 방법", "3) 시제 제작", "2.1 연구목표", "2.1 AI 기반 품질 예측", "3.1.2 IoT 게이트웨이", "2.3 Digital Twin 구축", "2.2 1차년도 목표", "2.2 3D 형상 계측", "1.2학생인건비", "1.2“학생인건비 통합관리 기관”의 학생인건비", "3.2.1. 배경 및 필요성", "2.1 대상 기술", "2.3 일정", "4.1 분과별 내용", "(2) 2차년도", "2.1 LLM 기반 예측 모델", "2.2 HV 배터리 설계"):
            self.assertTrue(pdf_output._HEADING_LINE.match(heading), heading)
        for line in ("2028.12.04, 성적서가 2029.01.31로 밀려", "2026.10.23 (작성일)", "0.005 mm로 낮추고", "12.0 kW 기종에서", "2.4 GHz 대역에서", "1.5 MW급 설비에서", "1.2 NTU 이하", "3.3 VDC 전원", "2.2 30분 이상", "1.5배로 늘리고", "2.4 배 이하로", "1.5 이하로 낮추고", "3.5억원을 들여", "2.5백만원으로 산", "1.2천만원의", "3.5억을 쓰고", "(2028) 시험에서", "0.1~100ppm)로 설정하고", "62.5 HRC 이상", "1.2 MPaG 이하", "2.5 GeV 전자빔", "1.5 TOE 절감", "3.5 SCCM 유량", "12.5 RPM 이하"):
            self.assertFalse(pdf_output._HEADING_LINE.match(line), line)

    def test_a_contents_line_is_not_a_heading_left_behind(self):
        for line, heading in (("8-3. 연구개발비 세부 사용계획 ········ (페이지 표기)", False), ("8-3. 연구개발비 세부 사용계획 ········ 54", False), ("8-3. 연구개발비 세부 사용계획", True)):
            self.assertEqual(pdf_output._heading_like({"text": line, "wide_gap": False}), heading, line)

    def test_audit_sparse_uses_drawn_marks_not_only_text(self):
        table = b"0 0 0 RG 50 90 495 640 re S "
        report = self.audit_pages([
            text(60, 700, "Three short lines only."),
            table + text(60, 700, "A tall table with no text near its lower edge."),
        ])
        sparse = {c["page"]: c for c in report["candidates"] if c["kind"] == "sparse_page"}
        self.assertEqual(list(sparse), [1])
        self.assertGreater(sparse[1]["bottom_blank_ratio"], 0.8)
        self.assertEqual(sparse[1]["body_rows"], 1)

    def test_audit_flags_value_wrapped_in_narrow_cell_only(self):
        small = lambda x, y, value: text(x, y, value, 8)
        report = self.audit_pages([
            small(100, 500, "202") + small(100, 490, "8.0") + small(100, 480, "6")
            + small(200, 500, "400,00") + small(200, 490, "0")
            + small(300, 500, "60,000") + small(300, 490, "90,000")
            + small(400, 500, "2") + small(400, 490, "3") + small(400, 480, "6")
            + small(100, 300, "201") + small(100, 290, "2")
            + small(200, 300, "2028") + small(200, 290, ".") + small(200, 280, "06")
            + small(300, 300, "2027.01") + small(300, 290, "~") + small(300, 280, "2029.12")
            + small(400, 300, "2028.") + small(400, 290, "06")
            + text(60, 700, "Complete sentence on the page."),
        ])
        found = [c["value"] for c in report["candidates"] if c["kind"] == "split_number"]
        self.assertEqual(sorted(found), ["201 / 2", "202 / 8.0 / 6", "2028 / . / 06", "400,00 / 0"])

    def test_audit_flags_identifiers_cut_mid_token_only(self):
        small = lambda x, y, value: text(x, y, value, 8)
        report = self.audit_pages([
            small(100, 500, "DEMO-B-00") + small(100, 490, "1")
            + small(250, 500, "010-0000-00") + small(250, 490, "10")
            + small(400, 500, "univ@exampl") + small(400, 490, "e.org")
            + small(100, 300, "Hartman") + small(100, 290, "n")
            + small(250, 300, "Synchronous") + small(250, 290, "control")
            + small(400, 300, "2026.") + small(400, 290, "06.")
            + small(100, 200, "pi@example.org") + small(100, 190, "2026.")
            + text(60, 700, "Complete sentence on the page."),
        ])
        found = [c["value"] for c in report["candidates"] if c["kind"] == "split_token"]
        self.assertEqual(sorted(found), ["010-0000-00 / 10", "DEMO-B-00 / 1", "Hartman / n", "univ@exampl / e.org"])

    def test_audit_leaves_columns_and_wrapped_sentences_alone(self):
        def rows(*lines):
            return b"".join(text(x, 700 - 15*row, value) for row, line in enumerate(lines) for x, value in line)
        pages = [rows([(60, "Share"), (200, "20"), (330, "ok")], [(60, "Speed"), (200, "25"), (330, "ok")], [(60, "Yield"), (200, "30"), (330, "ok")]),
                 rows([(60, "Drive"), (200, "CD-4"), (330, "ok")], [(60, "Count"), (200, "60"), (330, "ok")]),
                 # One word per line in a narrow cell: the space at each line end is in the file, so no word was cut.
                 rows([(200, "machine ")], [(200, "capable ")], [(200, "of ")], [(200, "work")]),
                 # The same shapes with nothing between the two lines are cut words and numbers.
                 rows([(200, "capabl")], [(200, "e")]) + rows([(60, "")]) + b"".join([text(330, 700, "1,250,0"), text(330, 685, "00")])]
        write_text_pdf(self.root / "cells.pdf", pages)
        found = [(c["page"], c["kind"], c["value"]) for c in audit_layout(self.root / "cells.pdf")["candidates"] if c["kind"].startswith("split")]
        self.assertEqual(sorted(found), [(4, "split_number", "1,250,0 / 00"), (4, "split_token", "capabl / e")])

    def test_audit_tells_an_empty_page_from_a_sparse_one(self):
        report = self.audit_pages([
            text(60, 815, "Running header") + text(60, 40, "- 1 -"),
            text(60, 700, "One line.") + text(60, 680, "Second line.") + text(60, 660, "Third line."),
            text(60, 700, "Long enough body.") + text(60, 200, "Far lower body."),
        ])
        kinds = {c["page"]: c["kind"] for c in report["candidates"] if c["kind"] in {"blank_page", "sparse_page"}}
        self.assertEqual(kinds.get(1), "blank_page")
        self.assertEqual(kinds.get(2), "sparse_page")
        self.assertNotIn(3, kinds)

    def test_audit_flags_tiny_runs_of_words_only(self):
        report = self.audit_pages([
            b"BT /F1 4 Tf 100 500 Td (A project title set far too small) Tj ET "
            + b"BT /F1 4 Tf 100 400 Td (12) Tj ET "
            + text(60, 700, "Complete sentence on the page."),
        ])
        found = [c["value"] for c in report["candidates"] if c["kind"] == "tiny_text"]
        self.assertEqual(len(found), 1)
        self.assertIn("project", found[0])

    def test_a_pdf_of_another_version_is_told_from_its_own(self):
        from korea_rnd_mcp.audits import WAIVABLE, audit_pdf_match
        lines = [f"Paragraph {word} states how the spindle error is measured" for word in ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven")]
        pdf = self.root / "plan.pdf"
        write_text_pdf(pdf, [b"".join(text(60, 780 - 20*index, line) for index, line in enumerate(lines))])
        self.assertEqual(audit_pdf_match(lines + ["Contents of the plan and its pages ........ 12"], pdf), [])
        edited = audit_pdf_match(lines[:-1] + ["An added paragraph that the exported file never printed"], pdf)
        self.assertEqual([(f["rule"], f["severity"]) for f in edited], [("pdf_of_another_version", "check")])
        other = audit_pdf_match([line.replace("spindle", "furnace").replace("Paragraph", "Statement") for line in lines], pdf)
        self.assertEqual([f["severity"] for f in other], ["block"])
        self.assertIn("pdf_of_another_version", WAIVABLE)

    def test_audit_rejects_bad_input_without_output(self):
        path = self.root / "layout.pdf"
        write_text_pdf(path, [text(60, 700, "Body.")])
        for arguments in ({"sparse_threshold": 0}, {"top_margin": 0.5}, {"bottom_margin": -0.1}):
            with self.subTest(arguments=arguments), self.assertRaisesRegex(ValueError, "Thresholds"):
                audit_layout(path, **arguments)
        with self.assertRaisesRegex(ValueError, ".pdf"):
            audit_layout(self.root / "layout.hwpx")

    def test_print_copy_rejects_noninteger_method_before_publication(self):
        source = self.root / "typed-source.hwpx"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("settings.xml", b'<settings><config-item name="PrintMethod" type="short">4</config-item></settings>')
        original = source.read_bytes()
        for index, method in enumerate((False, 4.0)):
            with self.subTest(method=method):
                output = self.root / f"typed-{index}.hwpx"
                with self.assertRaisesRegex(ValueError, "Only automatic print"):
                    prepare_print_copy(source, output, method, sha256(original).hexdigest())
                self.assertFalse(output.exists())
                self.assertEqual(source.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
