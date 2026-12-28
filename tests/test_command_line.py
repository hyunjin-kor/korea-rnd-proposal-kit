"""The commands the documentation tells a person to type: every option must reach its function, and the answer must be printed."""

from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import pypdfium2 as pdfium

from korea_rnd_mcp import __main__, __version__, documents, pdf_output
from korea_rnd_mcp.workspace import catalog, digest
from tests.test_pdf_output import text, write_pdf, write_text_pdf


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()

    def run_command(self, module, *arguments):
        """What the command prints when a person types these arguments."""
        printed = StringIO()
        with patch("sys.argv", ["command", *map(str, arguments)]), redirect_stdout(printed):
            module.main()
        return printed.getvalue()

    def report(self, module, *arguments):
        return json.loads(self.run_command(module, *arguments))

    def test_a_print_copy_gets_the_method_of_the_command(self):
        source, output = self.root / "양식.hwpx", self.root / "단쪽.hwpx"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("settings.xml", '<settings><config-item name="PrintMethod" type="short">4</config-item></settings>')
        report = self.report(pdf_output, "prepare-print-copy", source, output, "--method", 0, "--expected-sha256", digest(source))
        self.assertEqual((report["previous_print_method"], report["output_sha256"]), (4, digest(output)))
        with zipfile.ZipFile(output) as archive:
            self.assertIn(b">0<", archive.read("settings.xml"))

    def test_page_sizes_and_rotation_are_printed(self):
        write_pdf(self.root / "검수.pdf", rotation=90)
        report = self.report(pdf_output, "inspect-pages", self.root / "검수.pdf")
        self.assertEqual([(page["page"], page["size"], page["visible_box"], page["rotation"]) for page in report["pages"]],
                         [(number, [400, 600], [0, 0, 600, 400], 90) for number in (1, 2)])

    def test_the_layout_audit_takes_its_margins_and_its_share_from_the_command(self):
        # Rows at 10, 25 and 75 percent from the top: these margins keep the middle one, exchanged ones would keep the last.
        rows = text(60, 757, "Running header") + text(60, 631, "First body line") + text(60, 210, "Last body line")
        write_text_pdf(self.root / "검수.pdf", [rows])
        report = self.report(pdf_output, "audit-layout", self.root / "검수.pdf", "--sparse-threshold", 0.3, "--top-margin", 0.2, "--bottom-margin", 0.3)
        self.assertEqual((report["pages"][0]["first_line"], report["pages"][0]["body_rows"], report["sparse_threshold"]), ("First body line", 1, 0.3))

    def test_chosen_pages_are_composed_and_the_printed_report_is_kept(self):
        write_pdf(self.root / "두쪽.pdf")
        plan = {"sources": {"두쪽": {"path": "두쪽.pdf", "sha256": digest(self.root / "두쪽.pdf"), "pages": 2}}, "expected_pages": 1,
                "pages": [{"logical_page": 1, "source": "두쪽", "page": 2, "identity": "본문", "reason": "모든 열이 보임", "expected_text": ["FULL-C"]}]}
        (self.root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        report = self.report(pdf_output, "compose", self.root / "plan.json", self.root / "본문.pdf")
        self.assertEqual(report, json.loads((self.root / "본문.pdf.json").read_text(encoding="utf-8")))
        with pdfium.PdfDocument(self.root / "본문.pdf") as composed:
            self.assertEqual((len(composed), report["output_sha256"]), (1, digest(self.root / "본문.pdf")))

    def test_the_doctor_describes_the_installation_without_starting_hancom(self):
        with patch.object(documents, "_hancom", side_effect=AssertionError("Hancom was started")):
            report = self.report(__main__, "doctor")
        self.assertEqual((report["version"], report["guides"], report["model_api"], report["documents"]), (__version__, len(catalog()), "none", documents.capabilities()))

    def test_the_setup_of_each_client_names_the_folder_the_security_module_and_the_time_limit(self):
        with patch.dict(os.environ, {"KOREA_RND_HANCOM_MODULE": "GasangModule", "KOREA_RND_HANCOM_TIMEOUT": "1800"}):
            codex, claude, desktop = (self.run_command(__main__, "config", "--workspace", self.root, "--client", client) for client in ("codex", "claude-code", "claude-desktop"))
        self.assertRegex(codex, r"\Acodex(\.cmd)? mcp add korea-rnd ")
        self.assertRegex(claude, r"\Aclaude(\.cmd)? mcp add .*--scope local korea-rnd ")
        for command in (codex, claude):
            self.assertIn("KOREA_RND_HANCOM_MODULE=GasangModule", command)
            self.assertIn("KOREA_RND_HANCOM_TIMEOUT=1800", command)
            self.assertIn(str(self.root), command)
        # Codex has to wait longer than Hancom may take.
        self.assertIn("tool_timeout_sec = 1900", codex)
        entry = json.loads(desktop)["mcpServers"]["korea-rnd"]
        self.assertEqual((entry["args"][-2:], entry["env"]["KOREA_RND_HANCOM_MODULE"], entry["env"]["KOREA_RND_HANCOM_TIMEOUT"]), (["--workspace", str(self.root)], "GasangModule", "1800"))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_the_setup_comes_through_a_pipe_with_the_code_page_of_windows(self):
        """setup-mcp.ps1 run by an assistant or in CI is such a pipe. cp1252 has no Korean for the note to Codex, cp949 no – for a folder name."""
        def piped(encoding, folder, client):
            pipe = TextIOWrapper(BytesIO(), encoding=encoding)
            with patch.dict(os.environ, clear=True), patch.object(sys, "executable", "C:/kit/python.exe"), patch.object(__main__, "Workspace", lambda path: SimpleNamespace(root=path)), \
                    patch("sys.argv", ["command", "config", "--workspace", folder, "--client", client]), redirect_stdout(pipe):
                __main__.main()
            pipe.flush()
            return pipe.buffer.getvalue().decode(encoding)

        command, note = piped("cp1252", "C:/kit/local", "codex").splitlines()
        self.assertTrue(command.endswith(f"'{Path('C:/kit/local').resolve()}'"), command)
        self.assertIn("tool_timeout_sec = 700", note)
        folder = "C:/kit/과제 – 최종"
        entry = json.loads(piped("cp949", folder, "claude-desktop"))["mcpServers"]["korea-rnd"]
        self.assertEqual(entry["args"][-1], str(Path(folder).resolve()))
        complaint = StringIO()
        with redirect_stderr(complaint), self.assertRaises(SystemExit) as ended:
            piped("cp949", folder, "codex")
        self.assertEqual(ended.exception.code, 2)
        self.assertIn("set PYTHONUTF8=1", complaint.getvalue())

    def test_a_wrong_path_ends_with_a_sentence_and_not_with_a_traceback(self):
        broken, plan = self.root / "깨짐.hwpx", self.root / "plan.json"
        broken.write_bytes(b"not a document")
        broken.with_suffix(".pdf").write_bytes(b"not a document")
        plan.write_text("{}", encoding="utf-8")
        copy = ("prepare-print-copy", broken, self.root / "새.hwpx", "--method", 0, "--expected-sha256")
        for module, arguments, message in ((__main__, ("config", "--workspace", self.root / "없음", "--client", "codex"), "Workspace must be an existing folder"),
                                           (__main__, ("audit-repetition", self.root / "없음.hwpx"), "requires an existing .hwpx input"), (__main__, ("audit-repetition", broken), "not a zip file"),
                                           (pdf_output, (*copy, "0" * 64), "Source SHA256 changed"), (pdf_output, (*copy, digest(broken)), "not a zip file"),
                                           (pdf_output, ("audit-layout", self.root / "없음.pdf"), "No such file"), (pdf_output, ("inspect-pages", broken.with_suffix(".pdf")), "Data format error"),
                                           (pdf_output, ("compose", plan, self.root / "새.pdf"), "expected_pages must match")):
            with self.subTest(arguments[0], message=message):
                complaint = StringIO()
                with redirect_stderr(complaint), self.assertRaises(SystemExit) as ended:
                    self.run_command(module, *arguments)
                self.assertEqual(ended.exception.code, 2)
                self.assertIn(message, complaint.getvalue())


if __name__ == "__main__":
    unittest.main()
