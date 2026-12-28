"""The server's own limits: overlapping calls, file names, half-failed calls and hostile files. No model or Hancom calls."""
import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from unicodedata import normalize
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image
import pypdfium2 as pdfium

from korea_rnd_mcp import audits, documents, native_worker, pdf_output, server
from korea_rnd_mcp.__main__ import configuration
from korea_rnd_mcp.server import create_server
from korea_rnd_mcp.workspace import Workspace


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.workspace = Workspace(self.root)

    def call(self, tool, **arguments):
        return asyncio.run(create_server(self.root).call_tool(tool, arguments))

    def blank_pdf(self, name, width=595, height=842):
        document = pdfium.PdfDocument.new()
        document.new_page(595, 842).close()
        document.new_page(width, height).close()
        document.save(self.root / name)
        document.close()

    def test_pdf_tools_never_use_pdfium_at_the_same_time(self):
        self.blank_pdf("a.pdf")
        real, inside, most, guard = pdfium.PdfDocument, [0], [0], threading.Lock()

        class Watched(real):
            def __enter__(self):
                with guard:
                    inside[0] += 1
                    most[0] = max(most[0], inside[0])
                time.sleep(0.02)
                return super().__enter__()

            def __exit__(self, *details):
                with guard:
                    inside[0] -= 1
                return super().__exit__(*details)

        async def together():
            server = create_server(self.root)
            await asyncio.gather(*(server.call_tool(tool, arguments) for _ in range(3) for tool, arguments in (
                ("proposal_inspect_document", {"path": "a.pdf"}), ("proposal_audit_layout", {"path": "a.pdf"}))),
                *(asyncio.to_thread(pdf_output.printed_text, self.root / "a.pdf") for _ in range(3)),
                server.call_tool("proposal_render_pdf", {"path": "a.pdf", "output_dir": "pages", "start_page": 1, "count": 1}))

        with patch.object(pdfium, "PdfDocument", Watched):
            asyncio.run(together())
        self.assertEqual(most[0], 1)

    def test_an_hwp_read_by_several_calls_at_once_is_converted_once(self):
        (self.root / "양식.hwp").write_bytes(b"hwp")
        document = {"source": "양식.hwp", "source_sha256": "", "format": "hwp", "backend": "hancom", "header": {}, "sections": [{"section": 0, "paragraphs": [], "tables": []}]}
        conversions = []

        def convert(operation, **arguments):
            conversions.append(operation)
            time.sleep(0.05)
            return document

        async def together():
            kit = create_server(self.root)
            await asyncio.gather(*(kit.call_tool("proposal_inspect_document", {"path": "양식.hwp", "start": start}) for start in (1, 2, 3, 4)))

        with patch.object(server, "call_native", convert):
            asyncio.run(together())
            self.assertEqual(conversions, ["inspect"])
            (self.root / "양식.hwp").write_bytes(b"another hwp")
            asyncio.run(together())
        self.assertEqual(conversions, ["inspect", "inspect"])

    def test_a_page_too_large_to_draw_leaves_no_folder_behind(self):
        self.blank_pdf("도면.pdf", 14400, 14400)
        for _ in range(2):
            with self.assertRaisesRegex(Exception, "Page 2 would be 36000 pixels"):
                self.call("proposal_render_pdf", path="도면.pdf", output_dir="pages", count=2, dpi=180)
        self.assertFalse((self.root / "pages").exists())

    def test_a_colon_in_a_name_is_refused_instead_of_writing_a_hidden_stream(self):
        for name in ("2-2: 연구개발 내용.md", "output/2-2: 내용.md", "a?.md"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "cannot contain"):
                self.workspace.write(name, "본문")
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(os.name == "nt", "UNC paths exist only on Windows")
    def test_a_foreign_share_is_refused_before_windows_connects_to_it(self):
        resolved, real = [], Path.resolve

        def watch(path, *arguments, **options):
            resolved.append(str(path))
            return real(path, *arguments, **options)

        with patch.object(Path, "resolve", watch):
            for value in ("\\\\host.invalid\\share\\a.md", "//host.invalid/share/a.md", "\\\\?\\UNC\\host.invalid\\share\\a.md"):
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "inside the configured workspace"):
                    self.workspace.path(value)
        self.assertFalse([path for path in resolved if "host.invalid" in path])

    def test_a_failed_copy_leaves_nothing_behind_and_can_be_repeated(self):
        for name in ("공고문.pdf", "양식.hwp"):
            (self.root / name).write_bytes(name.encode())
        real = Path.open

        def locked(path, *arguments, **options):
            if path == self.root / "양식.hwp" and threading.current_thread().name == "locked":
                raise PermissionError("the file is open elsewhere")
            return real(path, *arguments, **options)

        def fails(action):
            caught = []

            def run():
                try:
                    action()
                except OSError as error:
                    caught.append(error)
            with patch.object(Path, "open", locked):
                thread = threading.Thread(target=run, name="locked")
                thread.start()
                thread.join()
            self.assertEqual([type(error) for error in caught], [PermissionError])

        files = ["공고문.pdf", "양식.hwp"]
        fails(lambda: self.workspace.create("과제", "펌프", "real", files))
        self.assertEqual(list((self.root / "과제/sources").iterdir()), [])
        self.workspace.create("과제", "펌프", "real", [])
        fails(lambda: self.workspace.add_sources("과제", files))
        self.assertEqual(list((self.root / "과제/sources").iterdir()), [])
        self.assertEqual([item["file"] for item in self.workspace.add_sources("과제", files)["added"]], ["sources/공고문.pdf", "sources/양식.hwp"])

    def test_a_project_left_half_made_is_finished_by_the_same_call(self):
        self.workspace.create("과제", "펌프", "real", [])
        state_path = self.root / "과제/PROJECT_STATE.json"
        seeds = json.loads(state_path.read_text(encoding="utf-8"))["seed_sha256"]
        state_path.unlink()
        (self.root / "과제/PLAN.md").unlink()
        (self.root / "과제/HANDOFF.md").write_text("내가 쓴 인계", encoding="utf-8")
        self.workspace.create("과제", "펌프", "real", [])
        self.assertEqual(json.loads(state_path.read_text(encoding="utf-8"))["seed_sha256"], seeds)
        self.assertTrue((self.root / "과제/PLAN.md").is_file())
        self.assertEqual((self.root / "과제/HANDOFF.md").read_text(encoding="utf-8"), "내가 쓴 인계")
        self.assertIn("work_file_unwritten", {item["rule"] for item in audits.audit_project_cards(self.root / "과제")["blocking"]})

    def test_two_files_of_one_name_cannot_both_be_recorded(self):
        self.workspace.create("과제", "펌프", "real", [])
        for folder in "ab":
            (self.root / folder).mkdir()
            (self.root / folder / "견적.csv").write_text(folder * 100_000, encoding="utf-8")

        async def together():
            server = create_server(self.root)
            return await asyncio.gather(*(server.call_tool("proposal_add_sources", {"project": "과제", "source_paths": [f"{folder}/견적.csv"]}) for folder in "ab"), return_exceptions=True)

        self.assertEqual(sum(isinstance(result, Exception) for result in asyncio.run(together())), 1)
        state = json.loads((self.root / "과제/PROJECT_STATE.json").read_text(encoding="utf-8"))
        self.assertEqual([item["sha256"] for item in state["sources"]], [sha256((self.root / "과제/sources/견적.csv").read_bytes()).hexdigest()])

    def test_the_input_gate_cannot_be_opened_with_the_text_tool(self):
        with self.assertRaisesRegex(ValueError, "proposal_create_project makes"):
            self.workspace.write("과제/PROJECT_STATE.json", '{"mode": "real"}')
        self.workspace.create("과제", "펌프", "real", [])
        document = self.root / "과제/output/work.hwpx"
        document.write_bytes(b"x")
        for name in (audits.STAMP_FILE, audits.FINAL_FILE):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "run the audit"):
                self.workspace.write(f"과제/{name}", '{"passed": true, "sha256": {}}')
        state_path = self.root / "과제/PROJECT_STATE.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        before = sha256(state_path.read_bytes()).hexdigest()
        for change in ({"gate": 0}, {"mode": "fictional"}, {"sources": [{"file": "sources/없는 공고.pdf"}]}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "only topic and status"):
                self.workspace.write("과제/PROJECT_STATE.json", json.dumps({**state, **change}), before)
        self.workspace.write("과제/PROJECT_STATE.json", json.dumps({**state, "status": "원고 작성"}), before)
        (self.root / "과제" / audits.STAMP_FILE).write_text('{"passed": true, "sha256": {}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "was not written by proposal_audit_task_cards"):
            audits.input_gate(document, self.root, 1)

    def test_a_refused_edit_gives_the_pilot_paragraphs_back(self):
        self.workspace.create("과제", "펌프", "real", [])
        document = self.root / "과제/output/work.hwpx"
        document.write_bytes(b"not a document")
        block = {"source": "과제/output/work.hwpx", "output": "과제/output/new.hwpx", "section": 0, "para_index": 0, "pilot_reason": "시험",
                 "expected_sha256": sha256(document.read_bytes()).hexdigest(), "paragraphs": [{"text": "가", "reference_para_index": -1}] * 30}
        for _ in range(3):
            with self.assertRaises(Exception) as raised:
                self.call("proposal_replace_paragraphs", **block)
            self.assertNotIn("pilot limit", str(raised.exception))
        self.assertEqual(audits.input_gate(document, self.root, 40, "시험")["pilot_paragraphs_used"], 40)

    def test_worker_timeout_keeps_folders_the_user_made(self):
        kit = self.root / "korea-rnd-proposal-kit"
        kit.mkdir()
        (kit / "양식.hwpx").write_bytes(b"official")
        (self.root / "korea-rnd-convert-ab12cd34").mkdir()
        with patch.object(native_worker.subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd="worker", timeout=1)), patch.object(native_worker, "token_hex", return_value="ab12"):
            with self.assertRaisesRegex(RuntimeError, r"\['korea-rnd-convert-ab12cd34'\]"):
                native_worker.call_native("convert", source="a.hwp", output=str(self.root / "a.pdf"), format="pdf")
        self.assertEqual((kit / "양식.hwpx").read_bytes(), b"official")
        self.assertFalse((self.root / "korea-rnd-convert-ab12cd34").exists())

    def test_the_reason_reaches_the_model_for_values_of_the_wrong_shape(self):
        self.workspace.create("과제", "펌프", "real", [])
        (self.root / "과제" / audits.CARDS_FILE).write_text(json.dumps({"mode": "real", "years": [1], "orgs": ["주관"], "cards": [{"id": "T01", "year": [1, 2], "org": "주관"}], "kpis": []}), encoding="utf-8")
        with self.assertRaisesRegex(Exception, r"cards\[0\]\.year must be one text or number, not a list"):
            self.call("proposal_audit_task_cards", project="과제")
        # Anything the shape check does not foresee still names the kit's own line instead of an empty "Error executing tool".
        with patch.object(audits, "audit_project_cards", side_effect=TypeError("unhashable type: 'list'")), self.assertRaisesRegex(Exception, r"unhashable type.*Stopped at server\.py:\d+: .*audit_project_cards"):
            self.call("proposal_audit_task_cards", project="과제")

    def test_a_small_archive_that_unpacks_to_too_much_is_refused_by_name(self):
        with zipfile.ZipFile(self.root / "회의록.docx", "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", bytes(65 * 1024 * 1024))
        self.assertLess((self.root / "회의록.docx").stat().st_size, 200_000)
        with self.assertRaisesRegex(Exception, "word/document.xml unpacks to 65 MB"):
            self.call("proposal_inspect_document", path="회의록.docx")

    def test_oversized_print_settings_are_refused_before_they_are_unpacked(self):
        with zipfile.ZipFile(self.root / "양식.hwpx", "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("settings.xml", bytes(65 * 1024 * 1024))
            archive.writestr("Contents/section0.xml", '<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"/>')
        with self.assertRaisesRegex(Exception, "settings.xml unpacks to 65 MB"):
            self.call("proposal_inspect_document", path="양식.hwpx")

    def test_only_the_png_reader_opens_a_replacement_picture(self):
        gif = BytesIO()
        Image.new("RGB", (4, 4)).save(gif, "GIF")
        with self.assertRaises(OSError):
            documents._png_size(gif.getvalue())

    def test_a_file_nested_to_stall_the_reader_is_refused_at_once(self):
        deep = lambda name, count: f"<{name}>" * count + f"</{name}>" * count
        space = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"'
        with zipfile.ZipFile(self.root / "양식.hwpx", "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Contents/section0.xml", f"<hs:sec {space}>{deep('hp:tbl', 20_000)}</hs:sec>")
        with zipfile.ZipFile(self.root / "회의록.docx", "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{deep("w:tbl", 20_000)}</w:body></w:document>')
        for name in ("양식.hwpx", "회의록.docx"):
            started = time.perf_counter()
            with self.subTest(name=name), self.assertRaisesRegex(Exception, "more than 500 levels deep"):
                self.call("proposal_inspect_document", path=name)
            self.assertLess(time.perf_counter() - started, 5)

    def test_a_file_that_is_no_hwpx_is_named_with_what_to_do(self):
        (self.root / "잠긴 양식.hwpx").write_bytes(b"encrypted by a document security program")
        with self.assertRaisesRegex(Exception, "Not a readable .hwpx file.*save it as HWPX"):
            self.call("proposal_inspect_document", path="잠긴 양식.hwpx")
        # A password leaves the container readable and the parts inside it not; Office puts another container around the file.
        with zipfile.ZipFile(self.root / "암호 양식.hwpx", "w") as archive:
            archive.writestr("Contents/section0.xml", b"\x8a\x01 encrypted")
        with self.assertRaisesRegex(Exception, "XML inside the file cannot be read.*without a password"):
            self.call("proposal_inspect_document", path="암호 양식.hwpx")
        (self.root / "암호 인력.xlsx").write_bytes(b"\xd0\xcf\x11\xe0 encrypted")
        with self.assertRaisesRegex(Exception, "it may have a password.*without a password"):
            self.call("proposal_inspect_document", path="암호 인력.xlsx")

    def test_a_state_file_saved_by_a_windows_editor_still_takes_new_sources(self):
        self.workspace.create("과제", "펌프", "real", [])
        state = self.root / "과제/PROJECT_STATE.json"
        state.write_text(state.read_text(encoding="utf-8"), encoding="utf-8-sig")
        (self.root / "인력.csv").write_text("이름", encoding="utf-8")
        self.assertEqual(self.workspace.add_sources("과제", ["인력.csv"])["added"][0]["file"], "sources/인력.csv")

    def test_a_name_from_a_mac_is_found_in_the_usual_spelling(self):
        folder = self.root / normalize("NFD", "받은 자료")
        folder.mkdir()
        (folder / normalize("NFD", "공고문.md")).write_text("공고", encoding="utf-8")
        self.assertEqual(self.workspace.path("받은 자료/공고문.md").read_text(encoding="utf-8"), "공고")
        self.workspace.write("받은 자료/메모.md", "메모")
        self.assertEqual(len(list(self.root.iterdir())), 1)
        self.workspace.create("과제", "펌프", "real", ["받은 자료/공고문.md"])
        (self.root / "공고문.md").write_text("다른 공고", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Already in sources"):
            self.workspace.add_sources("과제", ["공고문.md"])

    def test_registration_survives_typographic_quotes_and_keeps_the_open_folder_off_the_import_path(self):
        workspace = self.root / "’26년 R&D"
        workspace.mkdir()
        with patch("sys.executable", r"C:\kit\.venv-mcp\Scripts\python.exe"), patch("sys.platform", "win32"), patch("shutil.which", return_value=None):
            for client in ("claude-code", "codex"):
                self.assertTrue(configuration(workspace, client).splitlines()[0].endswith("’’26년 R&D'"))
            arguments = json.loads(configuration(workspace, "claude-desktop"))["mcpServers"]["korea-rnd"]["args"]
        self.assertEqual(arguments[:3], ["-P", "-m", "korea_rnd_mcp"])


if __name__ == "__main__":
    unittest.main()
