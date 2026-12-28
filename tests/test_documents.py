"""Portable HWPX preservation tests; native automation is never launched here."""

from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET
import zipfile

from korea_rnd_mcp import documents, results


documents._MUTEX = f"korea-rnd-mcp-test-{os.getpid()}"  # The tests do not wait for a conversion that runs on this PC at the same time.
SECTION = b'''<?xml version="1.0" encoding="UTF-8"?>
<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">
 <hp:p id="1" paraPrIDRef="2" styleIDRef="3"><hp:run charPrIDRef="4"><hp:t>Alpha ma</hp:t></hp:run><hp:run charPrIDRef="5"><hp:t>rker omega<hp:tab width="2000" leader="0"/>tail</hp:t></hp:run><hp:linesegarray><hp:lineseg textpos="0" vertpos="0"/></hp:linesegarray></hp:p>
 <hp:p id="2" paraPrIDRef="6" styleIDRef="3"><hp:run charPrIDRef="7"><hp:tbl id="10" rowCnt="1" colCnt="2"><hp:tr>
  <hp:tc name="first"><hp:subList><hp:p id="3" paraPrIDRef="6" styleIDRef="3"><hp:run charPrIDRef="7"><hp:t>Cell value</hp:t></hp:run></hp:p></hp:subList><hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>
  <hp:tc name="empty"><hp:subList><hp:p id="4" paraPrIDRef="6" styleIDRef="3"><hp:run charPrIDRef="7"><hp:t/></hp:run><hp:linesegarray><hp:lineseg textpos="0"/></hp:linesegarray></hp:p></hp:subList><hp:cellAddr colAddr="1" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>
 </hp:tr></hp:tbl></hp:run></hp:p>
 <hp:p id="5" paraPrIDRef="2"><hp:run charPrIDRef="4"><hp:t>repeat repeat</hp:t></hp:run></hp:p>
 <hp:p id="6" paraPrIDRef="2"><hp:run charPrIDRef="4"><hp:t>left</hp:t><hp:pic id="20"/><hp:t>right</hp:t></hp:run></hp:p>
 <hp:p id="7" paraPrIDRef="2" pageBreak="1"><hp:run charPrIDRef="4"><hp:t>aaa</hp:t></hp:run></hp:p>
</hs:sec>'''
HEADER = b'''<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core"><hh:refList><hh:fontfaces><hh:fontface lang="HANGUL"><hh:font id="0" face="Test Font"/></hh:fontface></hh:fontfaces><hh:charProperties><hh:charPr id="4" height="1000"><hh:fontRef hangul="0"/></hh:charPr><hh:charPr id="5" height="1100"><hh:bold/></hh:charPr></hh:charProperties><hh:paraProperties><hh:paraPr id="2"><hh:margin><hc:left value="200" unit="HWPUNIT"/></hh:margin></hh:paraPr></hh:paraProperties><hh:styles><hh:style id="3" name="Body"/></hh:styles></hh:refList></hh:head>'''


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.source = self.directory / "source.hwpx"
        self.output = self.directory / "result.hwpx"
        with zipfile.ZipFile(self.source, "w") as archive:
            archive.comment = b"keep package metadata"
            archive.writestr("mimetype", b"application/hwp+zip", compress_type=zipfile.ZIP_STORED)
            archive.writestr("Contents/header.xml", HEADER)
            archive.writestr("Contents/section0.xml", SECTION)
            archive.writestr("BinData/image1.png", b"untouched embedded picture")
        self.before = sha256(self.source.read_bytes()).hexdigest()

    def edit(self, index, old, new):
        return documents.edit_hwpx(self.source, self.output, [{"section": 0, "para_index": index, "old_text": old, "new_text": new}])

    def add_reset(self, index, count=1, shared=False):
        with zipfile.ZipFile(self.source) as archive:
            contents = {member: archive.read(member) for member in archive.namelist()}
        root = ET.fromstring(contents["Contents/section0.xml"])
        paragraph = list(root.iter(documents.HP + "p"))[index]
        run = paragraph.find(documents.HP + "run")
        for _ in range(count):
            control = ET.Element(documents.HP + "ctrl")
            ET.SubElement(control, documents.HP + "newNum", numType="PAGE", num="1")
            if shared:
                ET.SubElement(control, documents.HP + "newNum", numType="FIGURE", num="2")
            run.insert(0, control)
        contents["Contents/section0.xml"] = ET.tostring(root, encoding="utf-8")
        with zipfile.ZipFile(self.source, "w") as archive:
            for member, content in contents.items():
                archive.writestr(member, content)
        self.before = sha256(self.source.read_bytes()).hexdigest()

    def test_inspection_reports_exact_indices_cell_positions_and_style_definitions(self):
        result = documents.inspect_document(self.source)
        section = result["sections"][0]
        paragraphs = section["paragraphs"]
        self.assertEqual(paragraphs[0]["text"], "Alpha marker omega\ttail")
        self.assertEqual(paragraphs[0]["attributes"]["paraPrIDRef"], "2")
        self.assertEqual(paragraphs[0]["runs"][1]["attributes"]["charPrIDRef"], "5")
        self.assertEqual(paragraphs[1]["text"], "")  # Parent table paragraph excludes its cells.
        self.assertEqual(paragraphs[2]["text"], "Cell value")
        self.assertEqual(paragraphs[3]["cell"], {"table_index": 0, "row": 0, "col": 1, "cell_para_index": 0})
        self.assertEqual(section["tables"][0]["cells"][1]["para_indices"], [3])
        self.assertEqual(result["header"]["fonts"][0]["children"][0]["attributes"]["face"], "Test Font")
        self.assertEqual(result["header"]["paragraph_properties"][0]["children"][0]["children"][0]["attributes"]["value"], "200")

    def test_inspection_exposes_page_table_and_cell_geometry_without_writing(self):
        with zipfile.ZipFile(self.source) as archive:
            contents = {name: archive.read(name) for name in archive.namelist()}
        root = ET.fromstring(contents["Contents/section0.xml"])
        section = ET.SubElement(root.find(documents.HP + "p").find(documents.HP + "run"), documents.HP + "secPr")
        page = ET.SubElement(section, documents.HP + "pagePr", width="21000", height="29700", landscape="WIDELY")
        ET.SubElement(page, documents.HP + "margin", left="1200", right="1300")
        table = root.find(".//" + documents.HP + "tbl")
        table.set("pageBreak", "CELL")
        ET.SubElement(table, documents.HP + "sz", width="18000", height="5000")
        ET.SubElement(table, documents.HP + "pos", treatAsChar="1")
        cell = table.find(".//" + documents.HP + "tc")
        ET.SubElement(cell, documents.HP + "cellSz", width="9000", height="2500")
        ET.SubElement(cell, documents.HP + "cellMargin", left="100", right="200")
        cell.find(documents.HP + "subList").set("vertAlign", "CENTER")
        contents["Contents/section0.xml"] = ET.tostring(root)
        with zipfile.ZipFile(self.source, "w") as archive:
            for name, content in contents.items():
                archive.writestr(name, content)
        before = sha256(self.source.read_bytes()).hexdigest()
        result = documents.inspect_document(self.source)["sections"][0]
        self.assertEqual(result["section_properties"][0]["children"][0]["attributes"]["landscape"], "WIDELY")
        geometry = result["tables"][0]["geometry"]
        self.assertEqual(geometry["sz"]["width"], "18000")
        self.assertEqual(geometry["pos"]["treatAsChar"], "1")
        geometry = result["tables"][0]["cells"][0]["geometry"]
        self.assertEqual(geometry["cellSz"]["width"], "9000")
        self.assertEqual(geometry["cellMargin"]["right"], "200")
        self.assertEqual(geometry["subList"], {"vertAlign": "CENTER"})
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), before)

    def test_edit_across_styled_runs_preserves_controls_styles_and_other_members(self):
        result = self.edit(0, "marker", "REPLACED")
        self.assertTrue(result["source_preserved"])
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)
        with zipfile.ZipFile(self.source) as original, zipfile.ZipFile(self.output) as edited:
            self.assertEqual(original.namelist(), edited.namelist())
            self.assertEqual(original.comment, edited.comment)
            for member in original.namelist():
                if member != "Contents/section0.xml":
                    self.assertEqual(original.read(member), edited.read(member))
            root = ET.fromstring(edited.read("Contents/section0.xml"))
            paragraph = root.find(documents.HP + "p")
            runs = paragraph.findall(documents.HP + "run")
            self.assertEqual([r.attrib["charPrIDRef"] for r in runs], ["4", "5"])
            self.assertEqual(runs[0].find(documents.HP + "t").text, "Alpha REPLACED")
            self.assertEqual(runs[1].find(documents.HP + "t").text, " omega")
            self.assertEqual(root.find(".//" + documents.HP + "tab").attrib, {"width": "2000", "leader": "0"})
            self.assertIsNone(paragraph.find(documents.HP + "linesegarray"))
            self.assertIsNotNone(list(root.iter(documents.HP + "p"))[3].find(documents.HP + "linesegarray"))
        self.assertEqual(documents.inspect_document(self.output)["sections"][0]["paragraphs"][0]["text"], "Alpha REPLACED omega\ttail")

    def test_tabs_and_line_breaks_stay_while_the_words_between_them_change(self):
        """A line of the contents list is a title, a tab and a page; some forms leave the page out."""
        lines = {'<hp:run charPrIDRef="4"><hp:t>1. 개요</hp:t></hp:run><hp:run charPrIDRef="5"><hp:t><hp:tab width="9" leader="3" type="2"/></hp:t></hp:run>': ("1. 개요\t", "1. 개요\t12", ["1. 개요", "", "12"]),
                 '<hp:run charPrIDRef="4"><hp:t>제목<hp:tab width="9"/>쪽<hp:lineBreak/>둘째</hp:t></hp:run>': ("목\t쪽\n둘", "차\t\n세", ["제차", "", "세째"]),
                 '<hp:run charPrIDRef="4"><hp:t>가<hp:tab width="9"/><hp:tab width="9"/>나</hp:t></hp:run>': ("가\t\t", "가\t다\t", ["가", "다", "나"]),
                 '<hp:run charPrIDRef="4"><hp:t>날짜</hp:t></hp:run><hp:run charPrIDRef="5"><hp:t><hp:tab width="9"/>3일</hp:t></hp:run>': ("\t3일", ":\t5일", ["날짜:", "", "5일"])}
        for runs, (old, new, texts) in lines.items():
            with self.subTest(old=old):
                paragraph = ET.fromstring(f'<hp:p xmlns:hp="{documents.HP[1:-1]}">{runs}</hp:p>')
                tabs = [dict(node.attrib) for node in paragraph.iter() if node.tag in {documents.HP + "tab", documents.HP + "lineBreak"}]
                documents._replace(paragraph, old, new)
                self.assertEqual([piece for text in paragraph.iter(documents.HP + "t") for piece in (text.text or "", *(child.tail or "" for child in text))], texts)
                self.assertEqual([dict(node.attrib) for node in paragraph.iter() if node.tag in {documents.HP + "tab", documents.HP + "lineBreak"}], tabs)
        paragraph = ET.fromstring(f'<hp:p xmlns:hp="{documents.HP[1:-1]}"><hp:run><hp:t>가\t나\t다</hp:t></hp:run></hp:p>')
        documents._replace(paragraph, "가\t나\t다", "하나\t\t셋")
        self.assertEqual(documents._paragraph_text(paragraph)[0], "하나\t\t셋")
        for old, new in (("하나\t", "하나"), ("셋", "셋\t넷"), ("하나\t", "하나\n"), ("셋", "셋\r")):
            with self.subTest(new=new), self.assertRaisesRegex(ValueError, "neither adds nor removes"):
                documents._replace(paragraph, old, new)

    def test_table_cell_edit_and_empty_cell_fill_retain_table_structure(self):
        documents.edit_hwpx(self.source, self.output, [
            {"section": 0, "para_index": 2, "old_text": "Cell value", "new_text": "Cell updated"},
            {"section": 0, "para_index": 3, "old_text": "", "new_text": "Filled"},
        ])
        section = documents.inspect_document(self.output)["sections"][0]
        self.assertEqual([p["text"] for p in section["paragraphs"]][2:4], ["Cell updated", "Filled"])
        self.assertEqual(section["tables"][0]["attributes"]["colCnt"], "2")
        self.assertEqual(section["paragraphs"][3]["runs"][0]["attributes"]["charPrIDRef"], "7")

    def test_paragraph_blocks_inherit_explicit_reference_styles_without_controls_or_ids(self):
        documents.replace_paragraphs(self.source, self.output, 0, 4, [
            {"text": "A paragraph using the inspected cell style", "reference_para_index": 2},
            {"text": "A paragraph using the target style", "reference_para_index": -1},
            {"text": "A paragraph omitting the reference page break", "reference_para_index": 6},
        ])
        section = documents.inspect_document(self.output)["sections"][0]
        new = section["paragraphs"][4:7]
        self.assertEqual([p["attributes"]["paraPrIDRef"] for p in new], ["6", "2", "2"])
        self.assertEqual([p["runs"][0]["attributes"]["charPrIDRef"] for p in new], ["7", "4", "4"])
        self.assertEqual(new[2]["attributes"]["pageBreak"], "0")
        ids = [p["attributes"]["id"] for p in section["paragraphs"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(p["attributes"]["id"] not in {"3", "5", "7"} for p in new))
        with zipfile.ZipFile(self.source) as original, zipfile.ZipFile(self.output) as edited:
            before = ET.fromstring(original.read("Contents/section0.xml"))
            after = ET.fromstring(edited.read("Contents/section0.xml"))
            self.assertEqual(ET.tostring(before.find(".//" + documents.HP + "tbl")), ET.tostring(after.find(".//" + documents.HP + "tbl")))
            self.assertEqual(original.read("Contents/header.xml"), edited.read("Contents/header.xml"))
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)

    def test_multiple_paragraphs_stay_inside_the_selected_cell(self):
        documents.replace_paragraphs(self.source, self.output, 0, 3, [
            {"text": "First cell paragraph", "reference_para_index": -1},
            {"text": "Second cell paragraph", "reference_para_index": 2},
        ])
        section = documents.inspect_document(self.output)["sections"][0]
        cells = section["tables"][0]["cells"]
        self.assertEqual(cells[0]["para_indices"], [2])
        self.assertEqual(cells[1]["para_indices"], [3, 4])
        self.assertEqual([section["paragraphs"][i]["cell"]["cell_para_index"] for i in (3, 4)], [0, 1])
        with zipfile.ZipFile(self.output) as archive:
            root = ET.fromstring(archive.read("Contents/section0.xml"))
            self.assertFalse(any(p.find(documents.HP + "linesegarray") is not None for p in list(root.iter(documents.HP + "p"))[3:5]))

    def test_paragraph_replacement_preserves_target_breaks_only_on_first_paragraph(self):
        for flags in ({"pageBreak": "1"}, {"columnBreak": "1"}, {"pageBreak": "0", "columnBreak": "0"}, {}):
            for reference in (-1, 2, 6):
                with self.subTest(flags=flags, reference=reference):
                    root = ET.fromstring(SECTION)
                    original = list(root.iter(documents.HP + "p"))
                    original[4].attrib.update(flags)
                    original[6].attrib.update(pageBreak="1", columnBreak="1")
                    with zipfile.ZipFile(self.source, "w") as archive:
                        archive.writestr("Contents/section0.xml", ET.tostring(root))
                    before = self.source.read_bytes()
                    output = self.directory / f"breaks-{len(flags)}-{reference}-{'-'.join(flags)}.hwpx"
                    documents.replace_paragraphs(self.source, output, 0, 4, [
                        {"text": "First replacement", "reference_para_index": reference},
                        {"text": "Second replacement", "reference_para_index": reference},
                    ])
                    paragraphs = documents.inspect_document(output)["sections"][0]["paragraphs"][4:6]
                    for flag in ("pageBreak", "columnBreak"):
                        self.assertEqual(paragraphs[0]["attributes"].get(flag, "0"), flags.get(flag, "0"))
                        self.assertEqual(paragraphs[1]["attributes"].get(flag, "0"), "0")
                    self.assertEqual(self.source.read_bytes(), before)

    def test_paragraph_replacement_rejects_structural_targets_and_references(self):
        for target, reference in ((1, 2), (5, 2), (2, 1), (2, 5), (2, 0)):
            with self.subTest(target=target, reference=reference), self.assertRaises(ValueError):
                documents.replace_paragraphs(self.source, self.output, 0, target, [{"text": "plain", "reference_para_index": reference}])
            self.assertFalse(self.output.exists())

    def rewrite(self, **members):
        with zipfile.ZipFile(self.source) as archive:
            contents = {member: archive.read(member) for member in archive.namelist()}
        contents.update(members)
        with zipfile.ZipFile(self.source, "w") as archive:
            for member, content in contents.items():
                archive.writestr(member, content)
        self.before = sha256(self.source.read_bytes()).hexdigest()

    def test_paragraph_style_overrides_derive_new_header_properties_without_touching_shared_ones(self):
        header = (b'<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"><hh:refList>'
                  b'<hh:charProperties itemCnt="2"><hh:charPr id="4" height="1000"><hh:fontRef hangul="0"/><hh:bold/><hh:underline type="NONE"/></hh:charPr><hh:charPr id="7" height="1200"><hh:fontRef hangul="0"/></hh:charPr></hh:charProperties>'
                  b'<hh:paraProperties itemCnt="2"><hh:paraPr id="2"><hh:breakSetting keepWithNext="0" keepLines="0"/><hp:switch><hp:case hp:required-namespace="urn:compat"><hh:margin><hc:intent value="-600" unit="HWPUNIT"/><hc:left value="0" unit="HWPUNIT"/></hh:margin></hp:case>'
                  b'<hp:default><hh:margin><hc:intent value="-1200" unit="HWPUNIT"/><hc:left value="0" unit="HWPUNIT"/></hh:margin></hp:default></hp:switch></hh:paraPr>'
                  b'<hh:paraPr id="6"><hh:breakSetting keepWithNext="0" keepLines="0"/><hh:margin><hc:left value="0" unit="HWPUNIT"/></hh:margin></hh:paraPr></hh:paraProperties></hh:refList></hh:head>')
        self.rewrite(**{"Contents/header.xml": header})
        result = documents.replace_paragraphs(self.source, self.output, 0, 4, [
            {"text": "Normal weight hanging body", "reference_para_index": -1, "style": {"bold": False, "first_line_indent_mm": -5, "left_margin_mm": 10, "keep_with_next": True}},
            {"text": "Second body line reuses the derived properties", "reference_para_index": -1, "style": {"bold": False, "first_line_indent_mm": -5, "left_margin_mm": 10, "keep_with_next": True}},
            {"text": "Emphasised line from the cell reference", "reference_para_index": 2, "style": {"bold": True}},
            {"text": "Unchanged reference style", "reference_para_index": -1},
        ])
        self.assertEqual(result["style_properties_added"], 3)
        paragraphs = documents.inspect_document(self.output)["sections"][0]["paragraphs"][4:8]
        self.assertEqual([p["attributes"]["paraPrIDRef"] for p in paragraphs], ["7", "7", "6", "2"])
        self.assertEqual([p["runs"][0]["attributes"]["charPrIDRef"] for p in paragraphs], ["8", "8", "9", "4"])
        with zipfile.ZipFile(self.output) as edited:
            head = ET.fromstring(edited.read("Contents/header.xml"))
        chars = {node.get("id"): node for node in head.iter(documents.HH + "charPr")}
        paras = {node.get("id"): node for node in head.iter(documents.HH + "paraPr")}
        self.assertEqual([documents._local(c.tag) for c in chars["8"]], ["fontRef", "underline"])
        self.assertEqual([documents._local(c.tag) for c in chars["9"]], ["fontRef", "bold"])
        self.assertEqual([documents._local(c.tag) for c in chars["4"]], ["fontRef", "bold", "underline"])
        self.assertEqual(chars["8"].get("height"), "1000")
        indent, left = round(-5 * documents._HWPUNIT_PER_MM), round(10 * documents._HWPUNIT_PER_MM)
        margins = {documents._local(m.getparent().tag) if hasattr(m, "getparent") else None: m for m in paras["7"].iter() if documents._local(m.tag) == "margin"}
        branches = []
        for node in paras["7"].iter():
            if documents._local(node.tag) in {"case", "default"}:
                margin = next(m for m in node.iter() if documents._local(m.tag) == "margin")
                branches.append((documents._local(node.tag), {documents._local(c.tag): c.get("value") for c in margin}))
        # Measured in Hancom 13.0: a 20 mm margin prints at 20 mm when the case branch holds it and the default branch holds twice as much.
        self.assertEqual(branches, [("case", {"intent": str(indent), "left": str(left)}), ("default", {"intent": str(2 * indent), "left": str(2 * left)})])
        read = next(item for item in documents.inspect_document(self.output)["header"]["paragraph_properties"] if item["attributes"]["id"] == "7")
        self.assertEqual({key: value for key, value in results.paragraph_style(read).items() if key.endswith("_mm")}, {"first_line_indent_mm": -5.0, "left_margin_mm": 10.0})
        self.assertEqual(next(n for n in paras["7"] if documents._local(n.tag) == "breakSetting").get("keepWithNext"), "1")
        self.assertEqual(next(n for n in paras["2"] if documents._local(n.tag) == "breakSetting").get("keepWithNext"), "0")
        self.assertEqual([c.get("value") for c in paras["2"].iter() if documents._local(c.tag) == "intent"], ["-600", "-1200"])
        lists = {documents._local(n.tag): n.get("itemCnt") for n in head.iter() if n.get("itemCnt")}
        self.assertEqual(lists, {"charProperties": "4", "paraProperties": "3"})
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)
        del margins

    def test_paragraph_style_overrides_reject_bad_requests_without_output(self):
        for style in ({}, {"bold": "yes"}, {"size": 12}, {"first_line_indent_mm": 500}, {"keep_lines": 1}, {"keep_with_next": True}):
            with self.subTest(style=style), self.assertRaises(ValueError):
                documents.replace_paragraphs(self.source, self.output, 0, 4, [{"text": "plain", "reference_para_index": -1, "style": style}])
            self.assertFalse(self.output.exists())

    def test_inspection_reports_print_method_and_plain_paragraph_styles(self):
        self.assertIsNone(documents.inspect_document(self.source)["print_method"])
        self.rewrite(**{"settings.xml": b'<settings xmlns:config="urn:config"><config:config-item name="PrintMethod" type="short">4</config:config-item></settings>'})
        result = documents.inspect_document(self.source)
        self.assertEqual(result["print_method"], 4)
        self.assertIn("two-up", result["print_method_note"])
        styles = result["sections"][0]["plain_paragraph_styles"]
        self.assertEqual([(s["paraPrIDRef"], s["charPrIDRef"], s["count"], s["first_para_index"]) for s in styles], [("2", "4", 3, 0)])

    def test_move_page_reset_preserves_text_styles_tables_and_other_controls(self):
        self.add_reset(6, shared=True)
        before = documents.inspect_document(self.source)["sections"][0]
        result = documents.move_page_reset(self.source, self.output, 0, 6, 4)
        after = documents.inspect_document(self.output)["sections"][0]
        self.assertEqual([p["text"] for p in before["paragraphs"]], [p["text"] for p in after["paragraphs"]])
        self.assertEqual([p["attributes"] for p in before["paragraphs"]], [p["attributes"] for p in after["paragraphs"]])
        self.assertEqual(before["paragraphs"][6]["runs"], after["paragraphs"][6]["runs"])
        self.assertEqual(after["paragraphs"][4]["controls"][0]["children"], [{"tag": "newNum", "attributes": {"numType": "PAGE", "num": "1"}}])
        self.assertEqual(after["paragraphs"][6]["controls"][0]["children"], [{"tag": "newNum", "attributes": {"numType": "FIGURE", "num": "2"}}])
        self.assertEqual(after["tables"], before["tables"])
        self.assertFalse(result["rendered_verified"])
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)
        with zipfile.ZipFile(self.source) as original, zipfile.ZipFile(self.output) as edited:
            original_root = ET.fromstring(original.read("Contents/section0.xml"))
            edited_root = ET.fromstring(edited.read("Contents/section0.xml"))
            self.assertEqual(ET.tostring(original_root.find(".//" + documents.HP + "tbl")), ET.tostring(edited_root.find(".//" + documents.HP + "tbl")))
            self.assertEqual(original.read("Contents/header.xml"), edited.read("Contents/header.xml"))

    def test_control_summaries_do_not_expand_nested_tables_or_claim_cell_reset_ownership(self):
        self.add_reset(2)
        records = documents.inspect_document(self.source)["sections"][0]["paragraphs"]
        self.assertEqual(records[1]["controls"], [{"run_index": 0, "tag": "tbl", "attributes": {"id": "10", "rowCnt": "1", "colCnt": "2"}}])
        self.assertEqual(records[2]["controls"][0]["children"][0]["attributes"]["numType"], "PAGE")
        with self.assertRaisesRegex(ValueError, "nested"):
            documents.move_page_reset(self.source, self.output, 0, 1, 4)
        self.assertFalse(self.output.exists())

    def test_page_reset_move_invalidates_only_affected_paragraph_layout_cache(self):
        self.add_reset(0)
        documents.move_page_reset(self.source, self.output, 0, 0, 4)
        with zipfile.ZipFile(self.output) as archive:
            root = ET.fromstring(archive.read("Contents/section0.xml"))
        paragraphs = list(root.iter(documents.HP + "p"))
        self.assertIsNone(paragraphs[0].find(documents.HP + "linesegarray"))
        self.assertIsNotNone(paragraphs[3].find(documents.HP + "linesegarray"))
        self.assertIsNotNone(root.find(".//" + documents.HP + "tab"))

    def test_missing_ambiguous_existing_and_same_paragraph_page_resets_are_rejected(self):
        with self.assertRaises(ValueError):
            documents.move_page_reset(self.source, self.output, 0, 6, 4)
        self.add_reset(6, count=2)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            documents.move_page_reset(self.source, self.output, 0, 6, 4)
        with self.assertRaises(ValueError):
            documents.move_page_reset(self.source, self.output, 0, 6, 6)
        self.add_reset(4)
        with self.assertRaises(ValueError):
            documents.move_page_reset(self.source, self.output, 0, 4, 6)
        self.assertFalse(self.output.exists())
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)

    def test_ambiguous_missing_and_cross_control_edits_do_not_create_output(self):
        cases = [(0, "missing", "x"), (4, "repeat", "x"), (5, "leftright", "x"), (6, "aa", "x"), (0, "omega\ttail", "x"), (1, "", "x"), (0, "marker", "x\nnew paragraph"), (0, "marker", "\x00")]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                self.edit(*case)
            self.assertFalse(self.output.exists())
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)

    def test_tracked_changes_are_reported_and_left_to_hancom(self):
        with zipfile.ZipFile(self.source) as archive:
            contents = {member: archive.read(member) for member in archive.namelist()}
        contents["Contents/section0.xml"] = SECTION.replace(b"aaa", b'<hp:deleteBegin Id="1" TcId="1"/>old<hp:deleteEnd Id="1" TcId="1"/>new')
        with zipfile.ZipFile(self.source, "w") as archive:
            for member, content in contents.items():
                archive.writestr(member, content)
        paragraphs = documents.inspect_document(self.source)["sections"][0]["paragraphs"]
        self.assertEqual([p["para_index"] for p in paragraphs if p["tracked_changes"]], [len(paragraphs) - 1])
        with self.assertRaisesRegex(ValueError, "tracked changes"):
            self.edit(len(paragraphs) - 1, "new", "value")
        self.assertFalse(self.output.exists())

    def test_memo_note_and_caption_paragraphs_say_that_they_are_not_body_text(self):
        inner = '<hp:subList><hp:p id="9" paraPrIDRef="8"><hp:run charPrIDRef="9"><hp:t>{}</hp:t></hp:run></hp:p></hp:subList>'
        memo = f'<hp:ctrl><hp:fieldBegin id="1" type="MEMO">{inner.format("단가 협의 중")}</hp:fieldBegin></hp:ctrl>'
        note = f'<hp:ctrl><hp:footNote number="1">{inner.format("각주")}</hp:footNote></hp:ctrl>'
        with zipfile.ZipFile(self.source) as archive:
            contents = {member: archive.read(member) for member in archive.namelist()}
        contents["Contents/section0.xml"] = SECTION.replace(b"<hp:t>aaa</hp:t>", f"{memo}<hp:t>aaa</hp:t>{note}".encode())
        with zipfile.ZipFile(self.source, "w") as archive:
            for member, content in contents.items():
                archive.writestr(member, content)
        document = documents.inspect_document(self.source)
        section = document["sections"][0]
        self.assertEqual([(p["text"], p["aside"]) for p in section["paragraphs"] if p["aside"]], [("단가 협의 중", "memo"), ("각주", "footNote")])
        # Neither is offered as a reference for body text, and the rows the model reads say where they stand.
        self.assertNotIn("8", [style["paraPrIDRef"] for style in section["plain_paragraph_styles"]])
        rows = results.document_page(document, 0, 0, 1000, False, -1, "")["paragraphs"]
        self.assertEqual([row[3] for row in rows if row[1] in ("단가 협의 중", "각주")], [["in memo"], ["in footNote"]])

    def test_an_unreadable_result_is_never_published(self):
        with patch.object(documents, "_unwritable", return_value=False), self.assertRaisesRegex(ValueError, "nothing was written"):
            self.edit(0, "omega", "\x01")
        self.assertFalse(self.output.exists())

    def test_all_edits_validate_before_publication(self):
        with self.assertRaises(ValueError):
            documents.edit_hwpx(self.source, self.output, [
                {"section": 0, "para_index": 2, "old_text": "Cell value", "new_text": "Changed"},
                {"section": 0, "para_index": 99, "old_text": "value", "new_text": "Changed"},
            ])
        self.assertFalse(self.output.exists())
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)

    def test_a_refused_batch_names_every_entry_to_fix_and_shows_the_text(self):
        with self.assertRaises(ValueError) as caught:
            documents.edit_hwpx(self.source, self.output, [
                {"section": 0, "para_index": 2, "old_text": "Cell value", "new_text": "Changed"},
                {"section": 0, "para_index": 2, "old_text": "", "new_text": "Changed again"},
                {"section": 0, "para_index": 0, "old_text": "missing", "new_text": "x"},
                {"section": 0, "para_index": 4, "old_text": "repeat", "new_text": "x"},
                {"section": 0, "para_index": 5, "old_text": "leftright", "new_text": "x"},
            ])
        lines = str(caught.exception).split("\n")
        self.assertEqual([line.split(":")[0] for line in lines[1:]],
                         ["Edit 1 (section 0, para_index 2)", "Edit 2 (section 0, para_index 0)", "Edit 3 (section 0, para_index 4)", "Edit 4 (section 0, para_index 5)"])
        self.assertIn('which reads "Alpha marker omega', lines[2])
        self.assertIn("more than once", lines[3])
        self.assertIn('["left", "right"]', lines[4])
        self.assertFalse(self.output.exists())

    def test_outputs_cannot_overwrite_original_or_existing_file(self):
        self.output.write_bytes(b"existing")
        for target in (self.source, self.output):
            with self.assertRaises(ValueError):
                documents.edit_hwpx(self.source, target, [{"section": 0, "para_index": 2, "old_text": "Cell value", "new_text": "Changed"}])
        self.assertEqual(self.output.read_bytes(), b"existing")

    def test_a_full_disk_leaves_no_half_written_output_and_a_file_made_meanwhile_is_kept(self):
        def full(staged, output):
            output.write(staged.read(100))
            raise OSError(28, "No space left on device")

        with patch("shutil.copyfileobj", full), self.assertRaisesRegex(OSError, "No space left"):
            self.edit(0, "Alpha", "Beta")
        self.assertEqual([path.name for path in self.directory.iterdir()], ["source.hwpx"])

        def taken(staged, output, publish=documents._publish):
            output.write_bytes(b"saved by another program")
            publish(staged, output)

        with patch.object(documents, "_publish", taken), self.assertRaises(FileExistsError):
            self.edit(0, "Alpha", "Beta")
        self.assertEqual(self.output.read_bytes(), b"saved by another program")

    def test_xml_entities_are_rejected(self):
        hostile = self.directory / "entity.hwpx"
        with zipfile.ZipFile(hostile, "w") as archive:
            archive.writestr("Contents/section0.xml", b'<!DOCTYPE x [<!ENTITY y "text">]><x>&y;</x>')
        with self.assertRaisesRegex(ValueError, "entity"):
            documents.inspect_document(hostile)

    def test_native_conversion_is_staged_and_does_not_change_source(self):
        application = Mock()
        application.Open.return_value = True

        def save(path, format, options):
            Path(path).write_bytes(b"native pdf output")
            return True

        application.SaveAs.side_effect = save
        output = self.directory / "converted.pdf"
        with patch.object(documents, "_hancom", return_value=_application(application)):
            result = documents.convert_document(self.source, output, "pdf")
        self.assertEqual(output.read_bytes(), b"native pdf output")
        self.assertEqual(result["source_sha256"], self.before)
        self.assertNotEqual(application.SaveAs.call_args[0][0], str(output))

    def test_native_output_is_published_before_cleanup_and_a_late_cleanup_failure_is_a_warning(self):
        order = []
        application = Mock()
        application.Open.return_value = True

        def save(path, format, options):
            Path(path).write_bytes(b"native pdf output")
            order.append("save")
            return True

        application.SaveAs.side_effect = save

        @contextmanager
        def hancom():
            # Like the real manager: a cleanup failure is raised only when the body succeeded.
            try:
                yield application
            except BaseException:
                order.append("cleanup after body error")
                raise
            order.append(("cleanup", (self.directory / "converted.pdf").is_file()))
            raise RuntimeError("Quit hung")

        output = self.directory / "converted.pdf"
        with patch.object(documents, "_hancom", hancom):
            result = documents.convert_document(self.source, output, "pdf")
        self.assertEqual(output.read_bytes(), b"native pdf output")
        self.assertEqual(order, ["save", ("cleanup", True)])
        self.assertIn("cleanup failed", result["warning"])
        self.assertIsNone(result["source_print_method"])
        application.SaveAs.side_effect = None
        application.SaveAs.return_value = False
        with patch.object(documents, "_hancom", hancom), self.assertRaisesRegex(RuntimeError, "could not save"):
            documents.convert_document(self.source, self.directory / "failed.pdf", "pdf")
        self.assertFalse((self.directory / "failed.pdf").exists())
        self.assertEqual(order[-1], "cleanup after body error")

    def test_worker_timeout_keeps_a_published_output_and_removes_its_own_staging_folder(self):
        from korea_rnd_mcp import native_worker

        output = self.directory / "late.pdf"
        leftover = self.directory / "korea-rnd-convert-ab12cd34"

        def killed(*arguments, **options):
            leftover.mkdir()
            (leftover / "late.pdf").write_bytes(b"staged only")
            raise subprocess.TimeoutExpired(cmd="worker", timeout=1)

        with patch.object(native_worker.subprocess, "run", killed), patch.object(native_worker, "token_hex", return_value="ab12"):
            with self.assertRaisesRegex(RuntimeError, "no output was published"):
                native_worker.call_native("convert", source=str(self.source), output=str(output), format="pdf")
            self.assertFalse(leftover.exists())
            output.write_bytes(b"published before quit")
            result = native_worker.call_native("convert", source=str(self.source), output=str(output), format="pdf")
        self.assertIn("did not close", result["warning"])
        self.assertEqual(result["output_sha256"], sha256(b"published before quit").hexdigest())
        self.assertEqual(result["source_sha256"], self.before)
        for value, expected in (("", 600.0), ("abc", 600.0), ("45", 45.0), ("5", 30.0), ("inf", 86400.0)):
            with self.subTest(value=value), patch.dict(os.environ, {"KOREA_RND_HANCOM_TIMEOUT": value}):
                self.assertEqual(native_worker.timeout_seconds(), expected)

    def test_native_cleanup_preserves_initialization_and_body_errors(self):
        for location in ("initialization", "body"):
            primary = RuntimeError(f"First {location} error")
            application = Mock()
            application.RegisterModule.return_value = True
            if location == "initialization":
                application.RegisterModule.side_effect = primary
            application.Clear.side_effect = AttributeError("Clear unavailable")
            application.Quit.side_effect = AttributeError("Quit unavailable")
            pythoncom = SimpleNamespace(CoInitialize=Mock(), CoUninitialize=Mock(side_effect=RuntimeError("Uninitialize failed")))
            client = SimpleNamespace(DispatchEx=Mock(return_value=application))
            modules = {"pythoncom": pythoncom, "win32com": SimpleNamespace(client=client), "win32com.client": client}
            with self.subTest(location=location), patch.object(documents.sys, "platform", "win32"), patch.dict(documents.sys.modules, modules), patch.object(documents, "_native_stage") as stage:
                with self.assertRaises(RuntimeError) as caught:
                    with documents._hancom():
                        raise primary
                self.assertIs(caught.exception, primary)
                application.Clear.assert_called_once_with(1)
                application.Quit.assert_called_once_with()
                pythoncom.CoUninitialize.assert_called_once_with()
                messages = [call.args[0] for call in stage.call_args_list]
                for name in ("cleanup.clear", "cleanup.quit", "com.uninitialize"):
                    self.assertTrue(any(message.startswith(name + ".failed") for message in messages))

    def test_native_cleanup_failure_after_success_is_reported_and_all_steps_run(self):
        for first_failure in ("clear", "quit", "uninitialize"):
            application = Mock()
            application.RegisterModule.return_value = True
            pythoncom = SimpleNamespace(CoInitialize=Mock(), CoUninitialize=Mock())
            error = RuntimeError(f"First cleanup failure: {first_failure}")
            if first_failure == "clear":
                application.Clear.side_effect = error
                application.Quit.side_effect = AttributeError("Later Quit failure")
                pythoncom.CoUninitialize.side_effect = AttributeError("Later uninitialize failure")
            elif first_failure == "quit":
                application.Quit.side_effect = error
                pythoncom.CoUninitialize.side_effect = AttributeError("Later uninitialize failure")
            else:
                pythoncom.CoUninitialize.side_effect = error
            client = SimpleNamespace(DispatchEx=Mock(return_value=application))
            modules = {"pythoncom": pythoncom, "win32com": SimpleNamespace(client=client), "win32com.client": client}
            with self.subTest(first_failure=first_failure), patch.object(documents.sys, "platform", "win32"), patch.dict(documents.sys.modules, modules), patch.object(documents, "_native_stage"):
                with self.assertRaises(RuntimeError) as caught:
                    with documents._hancom() as opened:
                        self.assertIs(opened, application)
                self.assertIs(caught.exception, error)
                application.Clear.assert_called_once_with(1)
                application.Quit.assert_called_once_with()
                pythoncom.CoInitialize.assert_called_once_with()
                pythoncom.CoUninitialize.assert_called_once_with()

    def test_picture_markers_validate_before_any_document_change(self):
        application = Mock()
        application.Open.return_value = True
        application.GetTextFile.return_value = "[[FIG]] and [[FIG]]"
        picture = self.directory / "picture.png"
        picture.write_bytes(b"fixture")
        with patch.object(documents, "_hancom", return_value=_application(application)):
            with self.assertRaisesRegex(ValueError, "exactly once"):
                documents.insert_pictures(self.source, self.output, [{"marker": "[[FIG]]", "path": str(picture), "width_mm": 40, "height_mm": 20}])
        application.InsertPicture.assert_not_called()
        application.HAction.Run.assert_not_called()
        application.SaveAs.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_picture_wider_than_its_table_cell_is_refused_before_hancom(self):
        source = self.directory / "cell.hwpx"
        names = 'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
        body = (f'<hs:sec {names}><hp:p><hp:run><hp:secPr><hp:pagePr width="59528" height="84188"><hp:margin left="5669" right="5669" gutter="0"/></hp:pagePr></hp:secPr>'
                '<hp:t>[[BODY]]</hp:t></hp:run></hp:p><hp:p><hp:run><hp:tbl><hp:tr><hp:tc><hp:subList><hp:p><hp:run><hp:t>[[CELL]]</hp:t></hp:run></hp:p></hp:subList>'
                '<hp:cellAddr rowAddr="0" colAddr="0"/><hp:cellSpan rowSpan="1" colSpan="1"/><hp:cellSz width="28346" height="1000"/>'
                '<hp:cellMargin left="141" right="141" top="141" bottom="141"/></hp:tc></hp:tr></hp:tbl></hp:run></hp:p></hs:sec>')
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("Contents/section0.xml", body)
        room = documents._picture_room_mm(source, ["[[CELL]]", "[[BODY]]"])
        self.assertAlmostEqual(room["[[CELL]]"][0], (28346 - 282) * 25.4 / 7200, places=3)
        self.assertEqual(room["[[BODY]]"], ((59528 - 2 * 5669) * 25.4 / 7200, "page body"))
        # Hancom takes the margins of the table unless the cell has hasMargin="1"; 4294967295 stands for "not set".
        for stored, flag, sides in (("4294967295", "0", 1000), ("141", "0", 1000), ("300", "1", 600)):
            changed = self.directory / f"margin-{stored}-{flag}.hwpx"
            with zipfile.ZipFile(changed, "w") as archive:
                archive.writestr("Contents/section0.xml", body.replace("<hp:tbl>", '<hp:tbl><hp:inMargin left="500" right="500" top="141" bottom="141"/>').replace("<hp:tc>", f'<hp:tc hasMargin="{flag}">')
                                 .replace('left="141" right="141" top="141" bottom="141"/></hp:tc>', f'left="{stored}" right="{stored}" top="{stored}" bottom="{stored}"/></hp:tc>'))
            self.assertAlmostEqual(documents._picture_room_mm(changed, ["[[CELL]]"])["[[CELL]]"][0], (28346 - sides) * 25.4 / 7200, places=3)
        picture = self.directory / "picture.png"
        picture.write_bytes(b"fixture")
        application = Mock()
        with patch.object(documents, "_hancom", return_value=_application(application)):
            with self.assertRaisesRegex(ValueError, "wider than the table cell"):
                documents.insert_pictures(source, self.output, [{"marker": "[[CELL]]", "path": str(picture), "width_mm": 120, "height_mm": 60}])
        application.Open.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_capability_detection_never_creates_com_instance(self):
        with patch.object(documents, "sys", SimpleNamespace(platform="linux")):
            result = documents.capabilities()
        self.assertFalse(result["native_probe_performed"])
        self.assertFalse(result["native_hancom"])
        self.assertTrue(result["hwpx_text_edit"])
        self.assertTrue(result["hwpx_simple_table_rows"])
        self.assertTrue(result["native_next_step"].startswith("Hancom automation runs on Windows only. HWPX files can be"))

    def test_security_module_can_use_the_official_example_registration_name(self):
        with patch.dict(documents.os.environ, {"KOREA_RND_HANCOM_MODULE": " FilePathCheckerModuleExample "}):
            self.assertEqual(documents.capabilities()["native_security_module"], "FilePathCheckerModuleExample")
        for known, shown in (([], "FilePathCheckerModule or FilePathCheckerModuleExample"), (["filepathcheckermoduleexample"], "FilePathCheckerModuleExample"),
                             (["Other", "FilePathCheckerModule"], "FilePathCheckerModule"), (["Other"], "FilePathCheckerModule or FilePathCheckerModuleExample")):
            with patch.dict(documents.os.environ, {"KOREA_RND_HANCOM_MODULE": ""}), patch.object(documents, "_registered_modules", return_value=known):
                result = documents.capabilities()
            self.assertEqual(result["native_security_module"], shown)
            self.assertEqual(result["native_security_module_registered"], " or " not in shown)

    @unittest.skipUnless(sys.platform == "win32", "reads the Windows registry")
    def test_hancom_without_its_registered_module_is_not_reported_as_ready(self):
        with patch.dict(documents.os.environ, {"KOREA_RND_HANCOM_MODULE": ""}), patch.object(documents, "_registered_modules", return_value=["Other"]), \
                patch.object(documents, "find_spec", return_value=object()), patch("winreg.OpenKey"):
            result = documents.capabilities()
        self.assertFalse(result["native_hancom"])
        self.assertIn("Registered under this user: Other", result["native_next_step"])
        with patch.object(documents, "_registered_modules", return_value=[]), patch.object(documents, "find_spec", return_value=None), patch("winreg.OpenKey"):
            self.assertIn("-WithHancom", documents.capabilities()["native_next_step"])

    def test_both_usual_security_module_names_are_tried(self):
        for environment, known, tried in (("", "FilePathCheckerModule", ["FilePathCheckerModule"]),
                                          ("", "FilePathCheckerModuleExample", ["FilePathCheckerModule", "FilePathCheckerModuleExample"]),
                                          ("MyChecker", "FilePathCheckerModule", ["MyChecker"])):
            application = Mock()
            application.RegisterModule.side_effect = lambda kind, name, known=known: name == known
            client = SimpleNamespace(DispatchEx=Mock(return_value=application))
            modules = {"pythoncom": SimpleNamespace(CoInitialize=Mock(), CoUninitialize=Mock()), "win32com": SimpleNamespace(client=client), "win32com.client": client}
            with self.subTest(environment=environment, known=known), patch.object(documents.sys, "platform", "win32"), \
                    patch.dict(documents.sys.modules, modules), patch.dict(documents.os.environ, {"KOREA_RND_HANCOM_MODULE": environment}):
                if environment:
                    with self.assertRaisesRegex(RuntimeError, "not registered as MyChecker"):
                        with documents._hancom():
                            pass
                else:
                    with documents._hancom() as opened:
                        self.assertIs(opened, application)
                self.assertEqual([call.args for call in application.RegisterModule.call_args_list], [("FilePathCheckDLL", name) for name in tried])


class TableRowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.source, self.output = self.directory / "table.hwpx", self.directory / "edited.hwpx"
        hp = documents.HP
        self.root = ET.Element("{http://www.hancom.co.kr/hwpml/2011/section}sec")
        self.identifier = 1

        def paragraph(parent, text, column=0):
            p = ET.SubElement(parent, hp + "p", id=str(self.identifier), paraPrIDRef=str(2 + column), styleIDRef="3", pageBreak="0", columnBreak="0")
            self.identifier += 1
            ET.SubElement(ET.SubElement(p, hp + "run", charPrIDRef=str(4 + column)), hp + "t").text = text
            ET.SubElement(p, hp + "linesegarray")
            return p

        paragraph(self.root, "Before table")
        host = paragraph(self.root, "")
        self.table = ET.SubElement(host.find(hp + "run"), hp + "tbl", id="99", rowCnt="5", colCnt="3", cellSpacing="0", repeatHeader="1", pageBreak="CELL")
        ET.SubElement(self.table, hp + "sz", width="5000", height="2600", widthRelTo="ABSOLUTE", heightRelTo="ABSOLUTE", protect="0")
        ET.SubElement(self.table, hp + "pos", treatAsChar="1")
        widths = [1200, 1800, 2000]
        for row, specs in enumerate([
            [(0, 2, 1, "Fixed heading", 800), (1, 1, 2, "Merged heading", 400)],
            [(1, 1, 1, "Value", 400), (2, 1, 1, "Unit", 400)],
            [(c, 1, 1, f"Reference {c}", 500) for c in range(3)],
            [(c, 1, 1, f"Other {c}", 700) for c in range(3)],
            [(c, 1, 1, f"Fixed total {c}", 600) for c in range(3)],
        ]):
            tr = ET.SubElement(self.table, hp + "tr")
            for column, rs, cs, text, height in specs:
                cell = ET.SubElement(tr, hp + "tc", name="", header="1" if row < 2 else "0", borderFillIDRef=str(10 + column))
                sub = ET.SubElement(cell, hp + "subList", id="", vertAlign="CENTER", textWidth="40", textHeight="50")
                paragraph(sub, text, column)
                ET.SubElement(cell, hp + "cellAddr", rowAddr=str(row), colAddr=str(column))
                ET.SubElement(cell, hp + "cellSpan", rowSpan=str(rs), colSpan=str(cs))
                ET.SubElement(cell, hp + "cellSz", width=str(sum(widths[column:column + cs])), height=str(height))
                ET.SubElement(cell, hp + "cellMargin", left="80", right="90", top="50", bottom="60")
        after = paragraph(self.root, "After table")
        ET.SubElement(after.find(hp + "run"), hp + "pic", id="123")
        self.write_fixture()

    def write_fixture(self):
        with zipfile.ZipFile(self.source, "w") as archive:
            archive.comment = b"keep metadata"
            archive.writestr("mimetype", b"application/hwp+zip", compress_type=zipfile.ZIP_STORED)
            archive.writestr("Contents/header.xml", HEADER)
            archive.writestr("Contents/section0.xml", ET.tostring(self.root))
            archive.writestr("Contents/section1.xml", b'<s xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"><hp:p id="9000"><hp:run charPrIDRef="4"><hp:t>Other section</hp:t></hp:run></hp:p></s>')
            archive.writestr("BinData/image.png", b"unchanged picture")
        self.before = sha256(self.source.read_bytes()).hexdigest()

    def edit(self, **changes):
        arguments = dict(section=0, table_index=0, start_row=3, delete_count=0,
                         rows=[["New institution", "20", "units"]], reference_row=2, expected_sha256=self.before)
        arguments.update(changes)
        return documents.edit_table_rows(self.source, self.output, **arguments)

    def test_insert_and_delete_preserve_headers_other_rows_styles_widths_and_ids(self):
        hp = documents.HP
        original = self.table.findall(hp + "tr")
        result = self.edit(rows=[["A", "10", "units"], ["B", "20", "units"]])
        with zipfile.ZipFile(self.source) as before, zipfile.ZipFile(self.output) as after:
            for member in before.namelist():
                if member != "Contents/section0.xml":
                    self.assertEqual(before.read(member), after.read(member))
            self.assertEqual(before.comment, after.comment)
            self.assertEqual(after.getinfo("mimetype").compress_type, zipfile.ZIP_STORED)
            root = ET.fromstring(after.read("Contents/section0.xml"))
        table = root.find(".//" + hp + "tbl")
        rows = table.findall(hp + "tr")
        self.assertEqual(table.get("rowCnt"), "7")
        self.assertEqual(table.find(hp + "sz").attrib, {"width": "5000", "height": "3600", "widthRelTo": "ABSOLUTE", "heightRelTo": "ABSOLUTE", "protect": "0"})
        for index in (0, 1, 2):
            self.assertEqual(ET.tostring(rows[index]), ET.tostring(original[index]))
        for index in (3, 4):
            for column, cell in enumerate(rows[index]):
                reference = original[2][column]
                self.assertEqual(cell.attrib, reference.attrib)
                self.assertEqual(cell.find(hp + "cellSz").attrib, reference.find(hp + "cellSz").attrib)
                self.assertEqual(cell.find(hp + "cellMargin").attrib, reference.find(hp + "cellMargin").attrib)
                p = cell.find(hp + "subList/" + hp + "p")
                self.assertEqual(p.get("paraPrIDRef"), str(2 + column))
                self.assertEqual(p.find(hp + "run").get("charPrIDRef"), str(4 + column))
                self.assertGreater(int(p.get("id")), 9000)
                self.assertIsNone(p.find(hp + "linesegarray"))
                self.assertEqual(cell.find(hp + "subList").get("textWidth"), "0")
        for index in (5, 6):
            expected = deepcopy(original[index - 2])
            for cell in expected:
                cell.find(hp + "cellAddr").set("rowAddr", str(index))
            self.assertEqual(ET.tostring(rows[index]), ET.tostring(expected))
        self.assertEqual([[int(c.find(hp + "cellAddr").get("rowAddr")) for c in row] for row in rows], [[i] * len(row) for i, row in enumerate(rows)])
        identifiers = [p.get("id") for p in root.iter(hp + "p")]
        self.assertEqual(len(identifiers), len(set(identifiers)))
        self.assertIsNotNone(root[0].find(hp + "linesegarray"))
        self.assertIsNone(root[1].find(hp + "linesegarray"))
        self.assertIsNotNone(root[-1].find(hp + "linesegarray"))
        self.assertFalse(result["rendered_verified"])
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)
        restored = self.directory / "restored.hwpx"
        documents.edit_table_rows(self.output, restored, 0, 0, 3, 2, [], -1, result["output_sha256"])
        with zipfile.ZipFile(restored) as archive:
            table = ET.fromstring(archive.read("Contents/section0.xml")).find(".//" + hp + "tbl")
        self.assertEqual(table.find(hp + "sz").get("height"), "2600")
        for before, after in zip(original, table.findall(hp + "tr")):
            self.assertEqual(ET.tostring(before), ET.tostring(after))

    def test_contiguous_replacement_adjusts_height_and_reports_both_operations(self):
        result = self.edit(delete_count=1, rows=[["X", "1", "kg"], ["Y", "2", "kg"]])
        with zipfile.ZipFile(self.output) as archive:
            table = ET.fromstring(archive.read("Contents/section0.xml")).find(".//" + documents.HP + "tbl")
        self.assertEqual(table.get("rowCnt"), "6")
        self.assertEqual(table.find(documents.HP + "sz").get("height"), "2900")
        self.assertEqual((result["rows_inserted"], result["rows_deleted"]), (2, 1))

    def test_rows_that_make_the_table_too_high_for_its_page_are_told(self):
        page = ET.SubElement(ET.SubElement(self.root[0].find(documents.HP + "run"), documents.HP + "secPr"), documents.HP + "pagePr", landscape="WIDELY", width="6000", height="3000")
        ET.SubElement(page, documents.HP + "margin", left="0", right="0", top="0", bottom="0", header="0", footer="0", gutter="0")
        self.write_fixture()
        self.assertNotIn("page_note", self.edit(delete_count=1))
        self.output.unlink()
        self.assertRegex(self.edit()["page_note"], "treated as a character .*at least 11 mm and the page body has 11 mm")

    def test_merged_boundaries_headers_and_merged_data_are_rejected(self):
        for arguments in (dict(start_row=1), dict(reference_row=0), dict(start_row=0, delete_count=1, rows=[], reference_row=-1)):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                self.edit(**arguments)
            self.assertFalse(self.output.exists())
        row = self.table.findall(documents.HP + "tr")[2]
        row[0].find(documents.HP + "cellSpan").set("colSpan", "2")
        row[0].find(documents.HP + "cellSz").set("width", "3000")
        row.remove(row[1])
        self.write_fixture()
        with self.assertRaisesRegex(ValueError, "unmerged"):
            self.edit()
        self.assertFalse(self.output.exists())

    def test_mixed_styles_controls_names_nested_tables_and_sizing_are_rejected(self):
        hp = documents.HP
        cases = [
            lambda c: ET.SubElement(ET.SubElement(c.find(hp + "subList/" + hp + "p"), hp + "run", charPrIDRef="different"), hp + "t"),
            lambda c: ET.SubElement(c.find(hp + "subList/" + hp + "p/" + hp + "run"), hp + "ctrl"),
            lambda c: c.set("name", "NamedCell"),
            lambda c: c.set("header", "1"),
            lambda c: c.find(hp + "subList/" + hp + "p/" + hp + "run").set("id", "object-1"),
            lambda c: ET.SubElement(c.find(hp + "subList/" + hp + "p/" + hp + "run"), hp + "tbl"),
            lambda c: c.find(hp + "cellSz").set("height", "501"),
            lambda c: self.table.find(hp + "pos").set("treatAsChar", "0"),
            lambda c: self.table.find(hp + "sz").set("heightRelTo", "PARA"),
            lambda c: ET.SubElement(self.table, hp + "cellzoneList"),
        ]
        pristine = deepcopy(self.root)
        for mutation in cases:
            self.root = deepcopy(pristine)
            self.table = self.root.find(".//" + hp + "tbl")
            mutation(self.table.findall(hp + "tr")[2][0])
            self.write_fixture()
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.edit()
            self.assertFalse(self.output.exists())
            self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)

    def test_invalid_ranges_values_grids_and_stale_hash_create_no_output(self):
        for arguments in (dict(start_row=True), dict(start_row=9), dict(delete_count=8), dict(rows=[]),
                          dict(rows=[["too", "few"]]), dict(rows=[["ok", "1", "u"], ["bad\n", "2", "u"]]),
                          dict(expected_sha256="stale"), dict(reference_row=-1),
                          dict(start_row=0, delete_count=5, rows=[], reference_row=-1)):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                self.edit(**arguments)
            self.assertFalse(self.output.exists())
        self.table.findall(documents.HP + "tr")[2][1].find(documents.HP + "cellAddr").set("colAddr", "0")
        self.write_fixture()
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.edit()
        self.assertFalse(self.output.exists())

    def test_source_change_during_edit_and_output_overwrite_are_rejected(self):
        with patch.object(documents, "_hash", side_effect=[self.before, "changed while editing"]):
            with self.assertRaisesRegex(RuntimeError, "Source changed"):
                self.edit()
        self.assertFalse(self.output.exists())
        self.output.write_bytes(b"existing")
        with self.assertRaises(ValueError):
            self.edit()
        self.assertEqual(self.output.read_bytes(), b"existing")
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)

    def test_fresh_ids_do_not_reuse_existing_sentinel_or_overflow(self):
        self.root[0].set("id", "4294967295")
        self.write_fixture()
        with self.assertRaisesRegex(ValueError, "identifiers"):
            self.edit()
        self.assertFalse(self.output.exists())


@contextmanager
def _application(application):
    yield application


if __name__ == "__main__":
    unittest.main()
