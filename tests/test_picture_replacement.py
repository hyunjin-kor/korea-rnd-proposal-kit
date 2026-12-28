"""Existing figure replacement must not change XML, captions or table layout."""

import asyncio
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

from PIL import Image
from mcp.server.mcpserver.exceptions import ToolError
from korea_rnd_mcp import documents
from korea_rnd_mcp.server import create_server


def png(size, color):
    stream = BytesIO()
    Image.new("RGB", size, color).save(stream, "PNG")
    return stream.getvalue()


class PictureReplacementTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source.hwpx"
        self.output = self.root / "new.hwpx"
        self.image = self.root / "figure.png"
        self.old = png((240, 125), "white")
        self.image.write_bytes(png((480, 250), "navy"))
        self.make_source()

    def make_source(self, shared=False):
        pic = '<hp:pic id="20"><hc:img binaryItemIDRef="image1"/><hp:sz width="45354" height="23621"/></hp:pic>'
        xml = ('<s xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core">'
               '<hp:p><hp:run><hp:t>Body and caption</hp:t>' + pic + (pic if shared else '') + '</hp:run></hp:p></s>')
        with zipfile.ZipFile(self.source, "w") as archive:
            archive.comment = b"preserve archive comment"
            archive.writestr("Contents/section0.xml", xml)
            archive.writestr("Contents/content.hpf", '<m xmlns:o="http://www.idpf.org/2007/opf/"><o:item id="image1" href="BinData/image1.PNG" media-type="image/png" isEmbeded="1"/></m>')
            archive.writestr("Contents/header.xml", '<header/>')
            archive.writestr("BinData/image1.PNG", self.old)
        self.before = sha256(self.source.read_bytes()).hexdigest()
        self.replacements = [{"member": "BinData/image1.PNG", "path": str(self.image), "expected_asset_sha256": sha256(self.old).hexdigest()}]

    def replace(self):
        return documents.replace_picture_assets(self.source, self.output, self.replacements, self.before)

    def test_inspection_binds_picture_id_to_exact_manifest_asset(self):
        asset, = documents.inspect_document(self.source)["picture_assets"]
        self.assertEqual((asset["picture_id"], asset["member"]), ("20", "BinData/image1.PNG"))
        self.assertEqual(asset["sha256"], sha256(self.old).hexdigest())
        self.assertEqual(asset["reference_count"], 1)

    def test_replacement_preserves_all_non_image_members_byte_for_byte(self):
        result = self.replace()
        self.assertTrue(result["xml_and_frames_preserved"])
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)
        with zipfile.ZipFile(self.source) as original, zipfile.ZipFile(self.output) as edited:
            self.assertEqual(original.comment, edited.comment)
            self.assertEqual(original.namelist(), edited.namelist())
            for member in original.namelist():
                expected = self.image.read_bytes() if member == "BinData/image1.PNG" else original.read(member)
                self.assertEqual(edited.read(member), expected)

    def test_a_deleted_picture_is_named_only_when_nothing_else_shows_it(self):
        block = [{"para_index": 0, "old_text": "Body and caption", "pictures": True, "reason": "예시 그림 삭제"}]
        with zipfile.ZipFile(self.source) as archive:
            contents = {member: archive.read(member) for member in archive.namelist()}
        body = contents["Contents/section0.xml"]
        picture = body[body.index(b"<hp:pic"):body.index(b"</hp:pic>") + 9]
        for more, expected in ((b"<hp:p><hp:run><hp:t>next</hp:t></hp:run></hp:p>", ["BinData/image1.PNG"]), (b"<hp:p><hp:run>" + picture + b"</hp:run></hp:p>", [])):
            with zipfile.ZipFile(self.source, "w") as archive:
                for member, content in contents.items():
                    archive.writestr(member, content.replace(b"</s>", more + b"</s>") if member == "Contents/section0.xml" else content)
            digest = sha256(self.source.read_bytes()).hexdigest()
            self.assertEqual(documents.delete_blocks(self.source, self.output, 0, block, digest)["pictures_left_in_file"], expected)
            self.output.unlink()

    def test_stale_document_or_asset_hash_never_publishes(self):
        self.before = "stale"
        with self.assertRaises(ValueError):
            self.replace()
        self.before = sha256(self.source.read_bytes()).hexdigest()
        self.replacements[0]["expected_asset_sha256"] = "stale"
        with self.assertRaises(ValueError):
            self.replace()
        self.assertFalse(self.output.exists())

    def test_shared_or_duplicate_targets_never_publish(self):
        self.make_source(shared=True)
        with self.assertRaisesRegex(ValueError, "uniquely"):
            self.replace()
        self.make_source()
        self.replacements *= 2
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.replace()
        self.assertFalse(self.output.exists())

    def test_asset_shared_with_background_is_rejected_even_through_manifest_alias(self):
        for binding in ("image1", "background1"):
            with self.subTest(binding=binding):
                self.make_source()
                self.output = self.root / f"shared-{binding}.hwpx"
                with zipfile.ZipFile(self.source) as archive:
                    members = {info.filename: archive.read(info) for info in archive.infolist()}
                members["Contents/header.xml"] = (
                    '<header xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core">'
                    f'<hc:fillBrush><hc:imgBrush><hc:img binaryItemIDRef="{binding}"/>'
                    '</hc:imgBrush></hc:fillBrush></header>').encode()
                if binding != "image1":
                    members["Contents/content.hpf"] = members["Contents/content.hpf"].replace(
                        b'</m>', b'<o:item id="background1" href="BinData/image1.PNG" media-type="image/png" isEmbeded="1"/></m>')
                with zipfile.ZipFile(self.source, "w") as archive:
                    for member, data in members.items():
                        archive.writestr(member, data)
                self.before = sha256(self.source.read_bytes()).hexdigest()
                with self.assertRaisesRegex(ValueError, "uniquely"):
                    self.replace()
                self.assertFalse(self.output.exists())

    def test_exact_half_percent_ratio_boundaries_are_accepted(self):
        self.old = png((200, 200), "white")
        self.make_source()
        for width in (199, 201):
            with self.subTest(width=width):
                self.output = self.root / f"boundary-{width}.hwpx"
                self.image.write_bytes(png((width, 200), "navy"))
                self.replace()
                self.assertTrue(self.output.is_file())

    def test_later_invalid_target_does_not_publish_earlier_replacement(self):
        self.replacements.append({**self.replacements[0], "member": "BinData/missing.PNG"})
        with self.assertRaisesRegex(ValueError, "uniquely"):
            self.replace()
        self.assertFalse(self.output.exists())
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)

    def test_tool_guards_source_image_and_output_paths(self):
        server = create_server(self.root)
        arguments = {"source": self.source.name, "output": self.output.name,
                     "replacements": [{**self.replacements[0], "path": self.image.name}],
                     "expected_sha256": self.before}
        invalid = [
            {"source": "../outside.hwpx"},
            {"output": "../outside.hwpx"},
            {"output": "sources/blocked.hwpx"},
            {"output": ".hidden/blocked.hwpx"},
            {"replacements": [{**arguments["replacements"][0], "path": "../outside.png"}]},
        ]
        for changes in invalid:
            with self.subTest(changes=changes):
                with self.assertRaises(ToolError):
                    asyncio.run(server.call_tool("proposal_replace_figure_assets", {**arguments, **changes}))
                self.assertFalse(self.output.exists())
        result = asyncio.run(server.call_tool("proposal_replace_figure_assets", arguments))
        self.assertFalse(result.is_error)
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(archive.read("BinData/image1.PNG"), self.image.read_bytes())
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.before)

    def test_bad_ratio_non_png_and_existing_output_are_rejected(self):
        self.image.write_bytes(png((240, 240), "navy"))
        with self.assertRaisesRegex(ValueError, "aspect ratio"):
            self.replace()
        self.image.write_bytes(b"not an image")
        with self.assertRaisesRegex(ValueError, "Not a readable PNG file: .*figure.png"):
            self.replace()
        self.output.write_bytes(b"existing")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.replace()
        self.assertEqual(self.output.read_bytes(), b"existing")



class PictureResizeTests(unittest.TestCase):
    """A picture cut off by its cell is shrunk through the tool, never by hand-edited XML."""

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source, self.output = self.root / "source.hwpx", self.root / "small.hwpx"
        pic = ('<hp:pic id="20"><hp:orgSz width="42520" height="26646"/><hp:curSz width="42519" height="26645"/>'
               '<hp:renderingInfo><hc:scaMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/></hp:renderingInfo>'
               '<hc:img binaryItemIDRef="image1"/><hp:sz width="42519" height="26645"/></hp:pic>')
        cell = ('<hp:tbl><hp:tr><hp:tc><hp:subList><hp:p><hp:run>' + pic + '</hp:run><hp:linesegarray><hp:lineseg vertsize="26645"/></hp:linesegarray></hp:p></hp:subList>'
                '<hp:cellAddr rowAddr="0" colAddr="0"/><hp:cellSpan rowSpan="1" colSpan="1"/><hp:cellSz width="38570" height="3046"/>'
                '<hp:cellMargin left="141" right="141" top="141" bottom="141"/></hp:tc></hp:tr></hp:tbl>')
        xml = ('<s xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core">'
               '<hp:p><hp:run>' + cell + '</hp:run></hp:p></s>')
        with zipfile.ZipFile(self.source, "w") as archive:
            archive.writestr("Contents/section0.xml", xml)
            archive.writestr("Contents/content.hpf", '<m xmlns:o="http://www.idpf.org/2007/opf/"><o:item id="image1" href="BinData/image1.PNG" media-type="image/png" isEmbeded="1"/></m>')
            archive.writestr("BinData/image1.PNG", png((240, 150), "white"))
        self.before = sha256(self.source.read_bytes()).hexdigest()

    def test_resize_keeps_ratio_and_fits_the_cell(self):
        result = documents.resize_pictures(self.source, self.output, [{"member": "BinData/image1.PNG", "width_mm": 134}], self.before)
        self.assertEqual(result["resized"][0]["room_mm"], round((38570 - 282) * 25.4 / 7200, 1))
        xml = zipfile.ZipFile(self.output).read("Contents/section0.xml").decode("utf-8")
        width = round(134 * 7200 / 25.4)
        height = round(width * 26645 / 42519)
        self.assertIn(f'<hp:sz width="{width}" height="{height}"', xml)
        self.assertIn(f'<hp:curSz width="{width}" height="{height}"', xml)
        self.assertIn(f'e1="{width / 42520:.6f}"', xml)
        self.assertNotIn("linesegarray", xml)
        self.assertEqual(zipfile.ZipFile(self.output).read("BinData/image1.PNG"), zipfile.ZipFile(self.source).read("BinData/image1.PNG"))

    def test_a_taller_composition_is_reframed_only_when_asked(self):
        taller = self.root / "taller.png"
        taller.write_bytes(png((240, 300), "navy"))
        old = zipfile.ZipFile(self.source).read("BinData/image1.PNG")
        item = {"member": "BinData/image1.PNG", "path": str(taller), "expected_asset_sha256": sha256(old).hexdigest()}
        with self.assertRaisesRegex(ValueError, "reframe true"):
            documents.replace_picture_assets(self.source, self.output, [item], self.before)
        result = documents.replace_picture_assets(self.source, self.output, [{**item, "reframe": True}], self.before)
        self.assertEqual(result["reframed"], ["BinData/image1.PNG"])
        self.assertFalse(result["xml_and_frames_preserved"])
        xml = zipfile.ZipFile(self.output).read("Contents/section0.xml").decode("utf-8")
        height, original = round(42519 * 300 / 240), round(42520 * 300 / 240)
        self.assertIn(f'<hp:sz width="42519" height="{height}"', xml)
        self.assertIn(f'<hp:orgSz width="42520" height="{original}"', xml)
        self.assertIn(f'e5="{height / original:.6f}"', xml)
        self.assertIn("<hp:pic", xml)
        self.assertNotIn("ns0:", xml)
        self.assertNotIn("linesegarray", xml)

    def test_a_width_beyond_the_cell_or_a_stale_hash_is_refused(self):
        with self.assertRaisesRegex(ValueError, "wider than the table cell"):
            documents.resize_pictures(self.source, self.output, [{"member": "BinData/image1.PNG", "width_mm": 150}], self.before)
        with self.assertRaisesRegex(ValueError, "inspect it again"):
            documents.resize_pictures(self.source, self.output, [{"member": "BinData/image1.PNG", "width_mm": 120}], "0" * 64)
        with self.assertRaisesRegex(ValueError, "member and width_mm"):
            documents.resize_pictures(self.source, self.output, [{"member": "BinData/image1.PNG", "height_mm": 40}], self.before)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
