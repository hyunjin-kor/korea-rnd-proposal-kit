"""Protocol, source protection and project workflow, with no model or Hancom calls."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import korea_rnd_mcp
from korea_rnd_mcp.workspace import Workspace, catalog, guide
from korea_rnd_mcp.__main__ import configuration
from korea_rnd_mcp.server import create_server


class WorkspaceTests(unittest.TestCase):
    def test_claude_registration_avoids_the_powershell_shim(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as directory, mock.patch("sys.platform", "win32"):
            with mock.patch("shutil.which", return_value="claude.cmd"):
                self.assertTrue(configuration(Path(directory), "claude-code").startswith("claude.cmd mcp add "))
            with mock.patch("shutil.which", return_value=None):
                self.assertTrue(configuration(Path(directory), "claude-code").startswith("claude mcp add "))

    def test_cmd_shims_get_quotes_around_an_ampersand_and_codex_avoids_its_ps1(self):
        workspace = Path("/kit/R&D")  # Not in the temporary folder, whose path has a space under some user names. PowerShell quotes such a path itself.
        with patch("sys.platform", "win32"):
            with patch("shutil.which", side_effect=lambda name: name):
                for client, start in (("codex", "codex.cmd mcp add korea-rnd "), ("claude-code", "claude.cmd mcp add ")):
                    command = configuration(workspace, client).splitlines()[0]
                    self.assertTrue(command.startswith(start))
                    self.assertTrue(command.endswith("'\"" + str(workspace.resolve()) + "\"'"), command[-80:])
            with patch("shutil.which", return_value=None):
                command = configuration(workspace, "codex").splitlines()[0]
                self.assertTrue(command.startswith("codex mcp add korea-rnd ") and command.endswith("'" + str(workspace.resolve()) + "'"))

    def test_configuration_keeps_interpreter_path_and_excludes_provider_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = str(Path(directory) / "venv" / "python")
            with patch("sys.executable", fake), patch.dict("os.environ", {"OPENAI_API_KEY": "not-forwarded", "ANTHROPIC_API_KEY": "not-forwarded"}):
                config = json.loads(configuration(Path(directory), "claude-desktop"))["mcpServers"]["korea-rnd"]
            self.assertEqual(config["command"], fake)
            self.assertNotIn("OPENAI_API_KEY", config["env"])
            self.assertNotIn("ANTHROPIC_API_KEY", config["env"])

    def test_preserved_sources_and_guarded_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "official.md"
            source.write_text("공식 양식", encoding="utf-8")
            workspace = Workspace(root)
            project = workspace.create("가상 실증", "신규 연구", "fictional", [source.name])
            self.assertEqual(project["sources"][0]["sha256"], sha256(source.read_bytes()).hexdigest())
            self.assertEqual((root / "가상 실증/sources/official.md").read_bytes(), source.read_bytes())
            with self.assertRaises(ValueError):
                workspace.write("가상 실증/sources/official.md", "변경")
            with self.assertRaises(ValueError):
                workspace.path("../escape.md")
            with self.assertRaises(ValueError):
                workspace.path(".env")
            initial = workspace.write("가상 실증/output/원고.md", "초안")
            with self.assertRaises(ValueError):
                workspace.write("가상 실증/output/원고.md", "덮기")
            updated = workspace.write("가상 실증/output/원고.md", "검토", initial["sha256"])
            self.assertNotEqual(initial["sha256"], updated["sha256"])
            with self.assertRaises(ValueError):
                workspace.write("가상 실증/output/원고.md", "오래된 수정", initial["sha256"])

    def test_a_folder_the_user_prepared_becomes_the_project(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "새과제/sources").mkdir(parents=True)
            (root / "새과제/sources/공고.txt").write_text("공고", encoding="utf-8")
            (root / "새과제/PLAN.md").write_text("미리 쓴 원고", encoding="utf-8")
            (root / "양식.txt").write_text("양식", encoding="utf-8")
            workspace = Workspace(root)
            made = workspace.create("새과제", "펌프", "real", ["새과제/sources/공고.txt", "양식.txt"])
            self.assertEqual([item["file"] for item in made["sources"]], ["sources/공고.txt", "sources/양식.txt"])
            self.assertEqual((root / "새과제/PLAN.md").read_text(encoding="utf-8"), "미리 쓴 원고")
            self.assertTrue((root / "새과제/HANDOFF.md").is_file())
            seeds = json.loads((root / "새과제/PROJECT_STATE.json").read_text(encoding="utf-8"))["seed_sha256"]
            self.assertIn("SECTION_PLAN.md", seeds)
            self.assertNotEqual(seeds["PLAN.md"], sha256((root / "새과제/PLAN.md").read_bytes()).hexdigest())
            with self.assertRaisesRegex(ValueError, "Project exists"):
                workspace.create("새과제", "펌프", "real", [])
            (root / "셋째/sources/양식").mkdir(parents=True)
            for name in ("양식/양식.txt", "견적.xls", "~$양식.docx"):
                (root / "셋째/sources" / name).write_text("자료", encoding="utf-8")
            third = workspace.create("셋째", "펌프", "real", [])
            self.assertEqual([item["file"] for item in third["sources"]], ["sources/양식/양식.txt"])
            self.assertEqual(third["not_registered"]["files"], ["sources/견적.xls"])
            (root / "다른과제/sources").mkdir(parents=True)
            (root / "다른과제/sources/양식.txt").write_text("옛 양식", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Already in sources/: 양식.txt"):
                workspace.create("다른과제", "펌프", "real", ["양식.txt"])
            self.assertFalse((root / "다른과제/PROJECT_STATE.json").exists())

    def test_a_project_may_have_any_name_a_folder_can_have(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = Workspace(root)
            for name in ("내과제(1차)", "R&D 과제", "[신규] 호빙", "’27년 호빙머신", "호빙머신·공구, 2판", "2027년_기계장비-과제.v2"):
                self.assertTrue((Path(workspace.create(name, "펌프", "real", [])["project"]) / "HANDOFF.md").is_file(), name)
            made = sorted(p.name for p in root.iterdir())
            for name in ("", " 과제", "과제 ", "과제.", ".과제", "~과제", "묶음/과제", "묶음\\과제", "..", "과제: 1차", "과제?", "과\u200b제", "가" * 81, "sources"):
                with self.assertRaises(ValueError, msg=name):
                    workspace.create(name, "펌프", "real", [])
            self.assertEqual(sorted(p.name for p in root.iterdir()), made)

    def test_a_refused_source_is_named_with_what_to_do(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "견적.xls").write_bytes(b"old excel")
            (root / "일정.csv").write_text("a,b", encoding="utf-8")
            workspace = Workspace(root)
            with self.assertRaisesRegex(ValueError, "견적.xls.*XLS as XLSX"):
                workspace.create("과제", "주제", "real", ["일정.csv", "견적.xls"])
            with self.assertRaisesRegex(ValueError, "No such file.*없음.pdf"):
                workspace.create("과제", "주제", "real", ["없음.pdf"])
            self.assertFalse((root / "과제").exists())

    def test_files_sent_later_join_the_sources_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = Workspace(root)
            workspace.create("실제", "펌프", "real", [])
            (root / "인력.csv").write_text("이름,참여율\n가상연구원,30\n", encoding="utf-8")
            (root / "견적.xlsx").write_bytes(b"PK")
            added = workspace.add_sources("실제", ["인력.csv", "견적.xlsx"])
            self.assertEqual([item["file"] for item in added["added"]], ["sources/인력.csv", "sources/견적.xlsx"])
            state = json.loads((root / "실제/PROJECT_STATE.json").read_text(encoding="utf-8"))
            self.assertEqual([item["file"] for item in state["sources"]], ["sources/인력.csv", "sources/견적.xlsx"])
            with self.assertRaises(ValueError):
                workspace.add_sources("실제", ["인력.csv"])
            (root / "run.exe").write_bytes(b"MZ")
            with self.assertRaises(ValueError):
                workspace.add_sources("실제", ["run.exe"])
            with self.assertRaises(ValueError):
                workspace.add_sources("없는과제", ["인력.csv"])
            (root / "실제/sources/양식.md").write_text("탐색기로 넣은 파일", encoding="utf-8")
            placed = workspace.add_sources("실제", ["실제/sources/양식.md"])
            self.assertEqual([item["file"] for item in placed["added"]], ["sources/양식.md"])
            with self.assertRaisesRegex(ValueError, "Already recorded"):
                workspace.add_sources("실제", ["실제/sources/양식.md"])

    def test_the_delete_tool_keeps_a_part_the_request_list_still_asks_about(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "실제/work").mkdir(parents=True)
            (root / "실제/DATA_REQUEST.md").write_text("| D03 | 결정 | 공동연구개발기관 참여 여부 | 한 줄 결정 | 2-2, 8장 | 회의록에서 미정 | 요청 |\n", encoding="utf-8")
            with zipfile.ZipFile(root / "실제/work/doc.hwpx", "w") as archive:
                archive.writestr("Contents/section0.xml", '<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"/>')
            block = {"table_index": 0, "first_text": "[공동연구개발기관 : 기관명]", "reason": "공동연구개발기관이 없는 경우 생략"}
            with self.assertRaisesRegex(Exception, "row D03 still asks whether 공동연구개발기관"):
                asyncio.run(create_server(root).call_tool("proposal_delete_blocks", {"source": "실제/work/doc.hwpx", "output": "실제/work/doc2.hwpx", "section": 0,
                                                                                    "blocks": [block], "expected_sha256": "0" * 64}))
            self.assertFalse((root / "실제/work/doc2.hwpx").exists())

    def test_an_input_the_code_cannot_read_reaches_the_client_as_a_message(self):
        from mcp.server.mcpserver.exceptions import ToolError
        from korea_rnd_mcp.server import expected_errors
        for broken in (lambda: {}[[]], lambda: None.get("a"), lambda: re.compile("1) 연구개발 내용")):
            with self.assertRaisesRegex(ToolError, "Check the shape of the arguments"):
                expected_errors(broken)()

    def test_a_long_path_a_missing_key_and_a_full_memory_are_explained(self):
        from mcp.server.mcpserver.exceptions import ToolError
        from korea_rnd_mcp.server import expected_errors
        for failing, message in ((lambda: open("C:/" + "가" * 260, "rb"), "The path is 263 characters long and Windows normally stops at 259"),
                                 (lambda: {}["tables"], "Missing or unknown key: 'tables'"), (lambda: bytearray(1 << 60), "more memory than this PC has free")):
            with self.assertRaisesRegex(ToolError, message):
                expected_errors(failing)()

    def test_a_csv_saved_by_korean_excel_is_read(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "장비.csv").write_bytes("장비명,수량\n기어측정기,1\n".encode("cp949"))
            read = json.loads(asyncio.run(create_server(root).call_tool("proposal_read_file", {"path": "장비.csv"})).content[0].text)
            self.assertEqual((read["encoding"], read["lines"][1]), ("cp949", "기어측정기,1"))

    def test_spreadsheets_and_word_files_are_read_as_text(self):
        main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        word = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with zipfile.ZipFile(root / "인력.xlsx", "w") as archive:
                archive.writestr("xl/workbook.xml", f'<workbook {main}><sheets><sheet name="인력" sheetId="1" r:id="rId1"/></sheets></workbook>')
                archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
                archive.writestr("xl/sharedStrings.xml", f"<sst {main}><si><t>이름</t></si><si><t>가상연구원</t></si></sst>")
                archive.writestr("xl/worksheets/sheet1.xml", f'<worksheet {main}><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c></row>'
                                 f'<row r="2"><c r="A2" t="s"><v>1</v></c><c r="C2"><v>0.3</v></c></row></sheetData></worksheet>')
            with zipfile.ZipFile(root / "회의록.docx", "w") as archive:
                archive.writestr("word/document.xml", f'<w:document {word}><w:body><w:p><w:r><w:t>투입률은 미정</w:t></w:r></w:p>'
                                 '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>항목</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>결정</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>')
            server = create_server(root)
            sheet = json.loads(asyncio.run(server.call_tool("proposal_inspect_document", {"path": "인력.xlsx"})).content[0].text)
            self.assertEqual([item["cells"] for item in sheet["items"]], [["이름"], ["가상연구원", "", "0.3"]])
            self.assertEqual(sheet["items"][1]["sheet"], "인력")
            minutes = json.loads(asyncio.run(server.call_tool("proposal_inspect_document", {"path": "회의록.docx"})).content[0].text)
            self.assertEqual(minutes["items"], [{"paragraph": "투입률은 미정"}, {"table": 0, "row": 0, "cells": ["항목", "결정"]}])

    def test_a_word_table_keeps_lines_columns_and_content_controls(self):
        """Two years written in one cell must not read as one number, and a name typed into a form field must not vanish."""
        space = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
        line = lambda *runs: "<w:p>" + "".join(run if run.startswith("<") else f"<w:r><w:t>{run}</w:t></w:r>" for run in runs) + "</w:p>"
        cell = lambda *lines, span="": f"<w:tc><w:tcPr>{span}</w:tcPr>{''.join(lines)}</w:tc>"
        control = lambda inside: f"<w:sdt><w:sdtPr><w:alias w:val='이름'/></w:sdtPr><w:sdtContent>{inside}</w:sdtContent></w:sdt>"
        tab, br = "<w:r><w:tab/></w:r>", "<w:r><w:br/></w:r>"
        box = lambda words: f"<w:txbxContent>{line(words)}</w:txbxContent>"
        body = "".join([
            control(line("과제명: 열변위 보정")),
            f"<w:p><w:pPr><w:tabs><w:tab w:val='left' w:pos='720'/></w:tabs></w:pPr><w:r><w:t>정부지원연구개발비</w:t></w:r>{tab}<w:r><w:t>1</w:t></w:r>{tab}<w:r><w:t>500,000천원</w:t></w:r></w:p>",
            "<w:tbl>", "<w:tr>", cell(line("구분")), cell(line("매출액"), span="<w:gridSpan w:val='2'/>"), cell(line("비고")), "</w:tr>",
            "<w:tr>", control(cell(line("김가상"))), cell(line("2024"), line("2025")), cell(line("3,120", br, "4,500")), cell(f"<w:tbl><w:tr>{cell(line('외경'))}{cell(line('120'))}</w:tr></w:tbl>", line("")), "</w:tr>", "</w:tbl>",
            line("총사업비", f"<w:r><mc:AlternateContent><mc:Choice>{box('50억원')}</mc:Choice><mc:Fallback>{box('50억원')}</mc:Fallback></mc:AlternateContent></w:r>"),
            line("<w:del><w:r><w:delText>3년</w:delText></w:r></w:del>", "<w:moveFrom><w:r><w:t>옮긴 말</w:t></w:r></w:moveFrom>", "<w:ins><w:r><w:t>2년</w:t></w:r></w:ins>", "<w:r><w:sym w:font='Wingdings' w:char='F0FE'/></w:r>", " 해당"),
            line("")])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with zipfile.ZipFile(root / "기관.docx", "w") as archive:
                archive.writestr("word/document.xml", f"<w:document {space}><w:body>{body}</w:body></w:document>")
            read = json.loads(asyncio.run(create_server(root).call_tool("proposal_inspect_document", {"path": "기관.docx"})).content[0].text)
            self.assertEqual(read["items"], [
                {"paragraph": "과제명: 열변위 보정"}, {"paragraph": "정부지원연구개발비\t1\t500,000천원"},
                {"table": 0, "row": 0, "cells": ["구분", "매출액", "", "비고"]}, {"table": 0, "row": 1, "cells": ["김가상", "2024\n2025", "3,120\n4,500", "외경 | 120"]},
                {"paragraph": "총사업비\n50억원"}, {"paragraph": "2년☑ 해당"}])
            self.assertIn("footnotes", read["note"])
            rest = json.loads(asyncio.run(create_server(root).call_tool("proposal_inspect_document", {"path": "기관.docx", "start": 3, "limit": 1})).content[0].text)
            self.assertEqual((rest["items"][0]["row"], rest["next_start"]), (1, 4))

    def test_strict_open_xml_is_named_instead_of_read_as_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with zipfile.ZipFile(root / "기관.docx", "w") as archive:
                archive.writestr("word/document.xml", '<w:document xmlns:w="http://purl.oclc.org/ooxml/wordprocessingml/main"><w:body><w:p><w:r><w:t>가</w:t></w:r></w:p></w:body></w:document>')
            with zipfile.ZipFile(root / "인력.xlsx", "w") as archive:
                archive.writestr("xl/workbook.xml", '<workbook xmlns="http://purl.oclc.org/ooxml/spreadsheetml/main"><sheets><sheet name="인력"/></sheets></workbook>')
                archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>')
            for name in ("기관.docx", "인력.xlsx"):
                with self.assertRaisesRegex(Exception, f"{name} is not in the usual"):
                    asyncio.run(create_server(root).call_tool("proposal_inspect_document", {"path": name}))

    def test_knowledge_contains_real_guides_and_no_private_documents(self):
        self.assertIn("SKILL.md", catalog())
        self.assertIn("docs/PROPOSAL_STYLE.md", catalog())
        self.assertIn("docs/FILLED_EXAMPLE.md", catalog())
        self.assertIn("SECTION_PLAN", guide("SKILL.md"))
        self.assertTrue(all("/" not in p or p.startswith(("docs/", "templates/", "prompts/", "examples/")) for p in catalog()))
        with self.assertRaises(ValueError):
            guide("../local/private.md")

    def test_text_write_read_boundary_preserves_bytes_and_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            server = create_server(root)
            content = "x\n" * 999_999
            written = asyncio.run(server.call_tool("proposal_write_file", {"path": "boundary.md", "content": content}))
            saved = json.loads(written.content[0].text)
            read = asyncio.run(server.call_tool("proposal_read_file", {"path": "boundary.md", "limit": 1}))
            inspected = json.loads(read.content[0].text)
            actual = (root / "boundary.md").read_bytes()
            self.assertEqual(actual, content.encode("utf-8"))
            self.assertEqual(saved["bytes"], len(actual))
            self.assertEqual(saved["sha256"], sha256(actual).hexdigest())
            self.assertEqual(inspected["sha256"], saved["sha256"])
            self.assertEqual(inspected["total_lines"], 999_999)
            self.assertEqual(inspected["lines"], ["x"])


class ProtocolTests(unittest.TestCase):
    def test_stdio_host_workflow(self):
        asyncio.run(self.workflow())

    def test_a_host_that_stamps_the_new_envelope_after_initialize_is_served(self):
        envelope = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}
        handshake = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}},
                     {"method": "notifications/initialized"}]
        call = {"id": 2, "method": "tools/call", "params": {"name": "proposal_guide", "arguments": {}, "_meta": envelope}}
        for opening in (handshake, []):
            with self.subTest(opening=len(opening)), tempfile.TemporaryDirectory() as directory:
                with subprocess.Popen([sys.executable, "-m", "korea_rnd_mcp", "serve", "--workspace", directory],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as server:
                    for frame in [*opening, call]:
                        server.stdin.write(json.dumps({"jsonrpc": "2.0", **frame}).encode() + b"\n")
                        server.stdin.flush()
                        if "id" in frame:
                            answer = json.loads(server.stdout.readline())
                            self.assertNotIn("error", answer)
                    server.stdin.close()
                    self.assertFalse(answer["result"].get("isError"))

    async def workflow(self):
        with tempfile.TemporaryDirectory(prefix="rnd MCP ") as directory:
            async with stdio_client(StdioServerParameters(
                command=sys.executable,
                args=["-m", "korea_rnd_mcp", "serve", "--workspace", directory],
                env={"PYTHONUTF8": "1", "PYTHONPATH": str(Path(korea_rnd_mcp.__file__).parents[1])},  # the package under test, not an installed one
            )) as (read, write):
                async with ClientSession(read, write) as session:
                    initialized = await session.initialize()
                    self.assertEqual(initialized.server_info.name, "korea-rnd-proposal-kit")
                    listing = await session.list_tools()
                    tools = {tool.name for tool in listing.tools}
                    self.assertTrue({"proposal_guide", "proposal_insert_figures", "proposal_replace_figure_assets", "proposal_edit_hwpx", "proposal_edit_table_rows", "proposal_render_pdf",
                                     "proposal_prepare_print_copy", "proposal_audit_layout", "proposal_audit_repetition"}.issubset(tools))
                    self.assertEqual(len(tools), 31)
                    self.assertTrue({"proposal_delete_blocks", "proposal_audit_task_cards", "proposal_audit_final", "proposal_replace_paragraphs_batch", "proposal_restructure_table",
                                     "proposal_clone_paragraphs", "proposal_clone_table", "proposal_format_paragraphs", "proposal_format_cells", "proposal_format_table", "proposal_set_header"}.issubset(tools))
                    row_tool = next(tool for tool in listing.tools if tool.name == "proposal_edit_table_rows")
                    self.assertIn("expected_sha256", row_tool.input_schema["required"])
                    picture_tool = next(tool for tool in listing.tools if tool.name == "proposal_replace_figure_assets")
                    self.assertIn("expected_sha256", picture_tool.input_schema["required"])
                    resources = await session.list_resources()
                    self.assertIn("proposal://kit/SKILL.md", {str(resource.uri) for resource in resources.resources})
                    content = await session.read_resource("proposal://kit/SKILL.md")
                    self.assertIn("국책", content.contents[0].text)
                    prompts = await session.list_prompts()
                    self.assertIn("start_proposal", {p.name for p in prompts.prompts})
                    prompt = await session.get_prompt("start_proposal", arguments={"topic": "산업용 방음패널", "mode": "fictional"})
                    self.assertIn("SECTION_PLAN", prompt.messages[0].content.text)
                    # Claude Code cuts "/korea-rnd:start_proposal 산업용 방음패널 개발" at the spaces and pairs the first two words with the two arguments.
                    for mode, first in (("방음패널", "주제: 산업용 방음패널 …"), ("가상", "주제: 산업용 가상 … (뒤가 잘렸을 수 있으니 주제 전체와 가상 예시를 원하는지를 먼저 확인해줘)\n작성 모드: real")):
                        prompt = await session.get_prompt("start_proposal", arguments={"topic": "산업용", "mode": mode})
                        self.assertTrue(prompt.messages[0].content.text.startswith(first), prompt.messages[0].content.text[:80])
                    result = await session.call_tool("proposal_capabilities", {})
                    self.assertFalse(result.is_error)
                    # A misspelled option would otherwise be dropped and the tool would run with its default.
                    result = await session.call_tool("proposal_create_project", {"name": "방음패널", "topic": "산업용 방음패널", "kind": "fictional"})
                    self.assertTrue(result.is_error)
                    self.assertIn("no argument named kind. It takes name, topic, mode", result.content[0].text)
                    result = await session.call_tool("proposal_create_project", {"name": "방음패널", "topic": "산업용 방음패널", "mode": "fictional"})
                    self.assertFalse(result.is_error)
                    self.assertTrue((Path(directory) / "방음패널/SECTION_PLAN.md").is_file())
                    self.assertTrue((Path(directory) / "방음패널/TASK_CARDS.json").is_file())
                    self.assertNotIn("seed_sha256", json.loads(result.content[0].text))
                    gated = await session.call_tool("proposal_audit_task_cards", {"project": "방음패널"})
                    self.assertFalse(gated.is_error)
                    self.assertFalse(json.loads(gated.content[0].text)["passed"])
                    field_map = (Path(directory) / "방음패널/FIELD_MAP.md").read_text(encoding="utf-8")
                    self.assertIn("원장ID", field_map)
                    self.assertIn("편집이력", field_map)
                    result = await session.call_tool("proposal_write_file", {"path": "방음패널/output/원고.md", "content": "가상 완성 예시"})
                    self.assertFalse(result.is_error)
                    result = await session.call_tool("proposal_write_file", {"path": "../outside.md", "content": "bad"})
                    self.assertTrue(result.is_error)
                    self.assertIn("inside the configured workspace", result.content[0].text)
                    self.assertFalse((Path(directory).parent / "outside.md").exists())
                    (Path(directory) / "견적.xls").write_bytes(b"old excel")
                    for tool, path, words in (("proposal_read_file", "없는과제/sources", "No such file or folder"),
                                              ("proposal_inspect_document", "없는파일.pdf", "No such file"),
                                              ("proposal_inspect_document", "견적.xls", "XLS as XLSX")):
                        result = await session.call_tool(tool, {"path": path})
                        self.assertTrue(result.is_error)
                        self.assertIn(words, result.content[0].text)
                    source = Path(directory) / "simple-rows.hwpx"
                    cells = "".join(
                        f'<hp:tr>' + "".join(
                            f'<hp:tc header="{1 if r == 0 else 0}"><hp:subList><hp:p id="{r * 2 + c + 2}" paraPrIDRef="2"><hp:run charPrIDRef="4"><hp:t>row{r}col{c}</hp:t></hp:run></hp:p></hp:subList><hp:cellAddr rowAddr="{r}" colAddr="{c}"/><hp:cellSpan rowSpan="1" colSpan="1"/><hp:cellSz width="1000" height="500"/></hp:tc>'
                            for c in range(2)) + '</hp:tr>' for r in range(2))
                    xml = f'<s xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"><hp:p id="1"><hp:run charPrIDRef="4"><hp:tbl id="10" rowCnt="2" colCnt="2"><hp:sz width="2000" height="1000" heightRelTo="ABSOLUTE"/><hp:pos treatAsChar="1"/>{cells}</hp:tbl></hp:run></hp:p></s>'
                    with zipfile.ZipFile(source, "w") as archive:
                        archive.writestr("Contents/section0.xml", xml.encode("utf-8"))
                        archive.writestr("settings.xml", b'<settings xmlns:config="urn:config"><config:config-item name="PrintMethod" type="short">4</config:config-item></settings>')
                    result = await session.call_tool("proposal_inspect_document", {"path": source.name})
                    inspected = json.loads(result.content[0].text)
                    self.assertEqual(inspected["print_method"], 4)
                    self.assertIn("plain_paragraph_styles", inspected["section_info"])
                    result = await session.call_tool("proposal_audit_repetition", {"path": source.name, "template": source.name})
                    self.assertFalse(result.is_error)
                    repetition = json.loads(result.content[0].text)
                    self.assertEqual((repetition["content_review"], repetition["fixed_text_excluded"], repetition["groups"]), ("pending", True, []))
                    result = await session.call_tool("proposal_audit_repetition", {"path": "../outside.hwpx"})
                    self.assertTrue(result.is_error)
                    result = await session.call_tool("proposal_prepare_print_copy", {"source": source.name, "output": "print0.hwpx", "method": 0, "expected_sha256": sha256(source.read_bytes()).hexdigest()})
                    self.assertFalse(result.is_error)
                    self.assertEqual(json.loads(result.content[0].text)["previous_print_method"], 4)
                    result = await session.call_tool("proposal_inspect_document", {"path": "print0.hwpx"})
                    self.assertEqual(json.loads(result.content[0].text)["print_method"], 0)
                    arguments = {"source": source.name, "output": "inserted.hwpx", "section": 0, "table_index": 0,
                                 "start_row": 2, "delete_count": 0, "rows": [["New entry", "42"]], "reference_row": 1,
                                 "expected_sha256": "stale"}
                    result = await session.call_tool("proposal_edit_table_rows", arguments)
                    self.assertTrue(result.is_error)
                    self.assertIn("Source changed", result.content[0].text)
                    self.assertFalse((Path(directory) / "inserted.hwpx").exists())
                    arguments["expected_sha256"] = sha256(source.read_bytes()).hexdigest()
                    result = await session.call_tool("proposal_edit_table_rows", arguments)
                    self.assertFalse(result.is_error)
                    self.assertFalse(json.loads(result.content[0].text)["rendered_verified"])
                    result = await session.call_tool("proposal_inspect_document", {"path": "inserted.hwpx", "table_index": 0, "include_styles": True})
                    inspected = json.loads(result.content[0].text)
                    self.assertEqual(inspected["selected_table"]["attributes"]["rowCnt"], "3")
                    geometry = inspected["selected_table"]["geometry"]
                    self.assertEqual(geometry["sz"]["width"], "2000")
                    self.assertEqual(geometry["pos"]["treatAsChar"], "1")
                    self.assertEqual(inspected["cells"][0]["width_mm"], 3.53)
                    result = await session.call_tool("proposal_inspect_document", {"path": "inserted.hwpx", "find": "42"})
                    (part,) = json.loads(result.content[0].text)["sections"]
                    (para_index, text, where), = part["paragraphs"]
                    self.assertEqual((text, where), ("42", "t0 r2 c1"))
                    result = await session.call_tool("proposal_edit_hwpx", {"source": "inserted.hwpx", "output": "filled.hwpx",
                        "edits": [{"section": 0, "para_index": para_index, "old_text": "42", "new_text": "43"}]})
                    self.assertFalse(result.is_error)
                    arguments["output"] = "방음패널/sources/blocked.hwpx"
                    result = await session.call_tool("proposal_edit_table_rows", arguments)
                    self.assertTrue(result.is_error)
                    self.assertIn("preserved originals", result.content[0].text)
                    self.assertFalse((Path(directory) / "방음패널/sources/blocked.hwpx").exists())
                    import pypdfium2 as pdfium
                    pdf = pdfium.PdfDocument.new()
                    page = pdf.new_page(210, 297)
                    page.gen_content()
                    page.close()
                    pdf.save(Path(directory) / "one-page.pdf")
                    pdf.close()
                    result = await session.call_tool("proposal_inspect_document", {"path": "one-page.pdf"})
                    self.assertFalse(result.is_error)
                    self.assertEqual(json.loads(result.content[0].text)["page_count"], 1)
                    result = await session.call_tool("proposal_render_pdf", {"path": "one-page.pdf", "output_dir": "rendered", "dpi": 72})
                    self.assertFalse(result.is_error)
                    self.assertTrue(any(c.type == "image" for c in result.content))
                    self.assertTrue((Path(directory) / "rendered/page-001.png").is_file())
                    result = await session.call_tool("proposal_audit_layout", {"path": "one-page.pdf"})
                    self.assertFalse(result.is_error)
                    audit = json.loads(result.content[0].text)
                    self.assertEqual((audit["page_count"], audit["visual_review"]), (1, "pending"))


if __name__ == "__main__":
    unittest.main()
