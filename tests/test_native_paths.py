"""What Hancom is asked to do and what is left on disk when it fails, against a stand-in for its automation object. Hancom is never started here."""

from contextlib import contextmanager, nullcontext
from hashlib import sha256
from importlib.util import find_spec
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

from korea_rnd_mcp import documents, native_worker
from korea_rnd_mcp.pdf_output import printed_text
from tests.test_delete_blocks import paragraph, texts, write_hwpx
from tests.test_documents import _application
from tests.test_pdf_output import smaller, text as pdf_text, write_text_pdf
from tests.test_structure import SECTION


class Picture:
    """An inserted picture. Properties hands out a copy, and a change counts only once it is assigned back, as in Hancom."""

    def __init__(self, name):
        self.name, self.items = name, {}

    @property
    def Properties(self):
        items = dict(self.items)
        return SimpleNamespace(items=items, SetItem=items.__setitem__)

    @Properties.setter
    def Properties(self, changed):
        self.items = changed.items

    def __str__(self):
        return f"<{self.name} {self.items.get('Width')}x{self.items.get('Height')}{' inline' if self.items.get('TreatAsChar') is True else ''}>"


class FakeHancom:
    """Holds the text of one file, finds, deletes and places pictures in it, and saves what it holds.

    Its .hwp and .pdf are plain UTF-8 text. A saved picture reads <name width x height> in HWPUNIT.
    refuses names the call that fails the way Hancom does it: a false answer, no exception."""

    def __init__(self, refuses=""):
        self.refuses, self.text, self.at, self.selected, self.pictures, self.open = refuses, "", 0, "", [], False
        self.HAction, self.HParameterSet = self, SimpleNamespace(HFindReplace=SimpleNamespace(HSet=object()))
        self.XHwpWindows, self.Quit = SimpleNamespace(Item=lambda index: SimpleNamespace()), Mock()
        self.RegisterModule = lambda kind, name: refuses != "RegisterModule"
        self.SetMessageBoxMode = self.GetDefault = lambda *arguments: None

    def Open(self, path, kind, options):
        self.text = "\n".join(texts(path)) if kind == "HWPX" else Path(path).read_text(encoding="utf-8")
        self.open = True
        return self.refuses != "Open"

    def GetTextFile(self, kind, options):
        return self.text

    def Run(self, command):
        if command == "MoveDocBegin":
            self.at, self.selected = 0, ""
        elif command == "Delete":
            self.text, self.selected = self.text[:self.at] + self.text[self.at + len(self.selected):], ""

    def Execute(self, action, values):
        wanted = self.HParameterSet.HFindReplace.FindString
        found = -1 if self.refuses == action else self.text.find(wanted, self.at)
        if found >= 0:
            self.at, self.selected = found, wanted
        return found >= 0

    def InsertPicture(self, path, embedded, size_option, reverse, watermark, effect, width, height):
        if self.refuses == "InsertPicture":
            return None
        self.pictures.append(Picture(Path(path).name if embedded else "link to " + str(path)))
        self.text = self.text[:self.at] + chr(0xE000 + len(self.pictures) - 1) + self.text[self.at:]
        return self.pictures[-1]

    def MiliToHwpUnit(self, millimetres):
        return round(millimetres * 7200 / 25.4)

    def SaveAs(self, path, kind, options):
        text = self.text
        for number, picture in enumerate(self.pictures):
            text = text.replace(chr(0xE000 + number), str(picture))
        if kind == "HWPX":
            write_hwpx(path, *map(paragraph, text.split("\n")))
        else:
            Path(path).write_text(text, encoding="utf-8")
        return self.refuses != "SaveAs"  # A save that fails can still leave a part of the file behind.

    def Clear(self, option):
        self.open = False


class SidewaysHancom(FakeHancom):
    """Prints a real PDF whose second page is sideways. Like the real program it leaves out that page's right-hand column, except at a smaller zoom, and crashes when one program has to print twice."""

    def __init__(self, method=0, zoom=100, second="Goals of the project"):
        super().__init__()
        self.second, self.opened, self.prints = second, [], 0
        self.settings = {"PrintMethod": method, "ZoomX": zoom, "ZoomY": zoom}

    def with_settings(self, path):
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("settings.xml", "<settings>" + "".join(f'<config-item name="{name}" type="short">{value}</config-item>' for name, value in self.settings.items() if value is not None) + "</settings>")

    def Open(self, path, kind, options):
        self.opened.append(Path(path).name)
        if kind == "HWPX":
            with zipfile.ZipFile(path) as archive:
                self.zoom = int(re.search(rb'"ZoomX" type="short">(\d+)<|$', archive.read("settings.xml"))[1] or 100)
        else:
            self.zoom = 100
        return super().Open(path, kind, options)

    def SaveAs(self, path, kind, options):
        if kind == "HWPX":
            saved = super().SaveAs(path, kind, options)
            self.with_settings(path)
            return saved
        self.prints += 1
        if self.prints > 1:
            raise ClosingHancom("서버에서 예외 오류가 발생했습니다.")
        words, frame, right = pdf_text(30, 520, "Goals of the project"), b"0 0 0 RG 20 100 500 400 re S ", b"520 100 290 400 re S " + pdf_text(700, 450, "Basis of the goal")
        sideways = words + frame if self.zoom == 100 else smaller(pdf_text(30, 520, self.second) + frame + right)
        write_text_pdf(Path(path), [pdf_text(60, 700, "Upright page"), sideways], {1: (842, 595)})
        return True


class VanishingHancom:
    """Another stand-in whose program ends once it has opened so many files. From then on pywin32 finds none of its names any more."""

    def __init__(self, hancom, opens):
        self.hancom, self.opens = hancom, opens

    def __getattr__(self, name):
        if not self.opens:
            raise AttributeError(f"HWPFrame.HwpObject.{name}")
        self.opens -= name == "Open"
        return getattr(self.hancom, name)


def com_modules(hancom):
    """sys.modules entries that put a stand-in where pywin32 would start the real program."""
    client = SimpleNamespace(DispatchEx=Mock(return_value=hancom))
    event = SimpleNamespace(CreateMutex=Mock(return_value="mutex"), WaitForSingleObject=Mock(return_value=0), ReleaseMutex=Mock(), WAIT_TIMEOUT=258)
    return {"pythoncom": SimpleNamespace(CoInitialize=Mock(), CoUninitialize=Mock()), "win32com": SimpleNamespace(client=client), "win32com.client": client, "win32event": event}


def worker_in_process(hancom=None):
    """Run the worker's own main() for call_native in this process, over streams in the code page a Korean Windows gives a pipe."""
    def run(command, *, input, encoding, **options):
        stdin, stdout, code = io.TextIOWrapper(io.BytesIO(input.encode(encoding)), encoding="cp949"), io.TextIOWrapper(io.BytesIO(), encoding="cp949"), 0
        with patch.object(sys, "stdin", stdin), patch.object(sys, "stdout", stdout), (patch.object(documents, "_hancom", lambda: _application(hancom)) if hancom else nullcontext()):
            try:
                native_worker.main()
            except SystemExit as stop:
                code = stop.code
        stdout.flush()
        return subprocess.CompletedProcess(command, code, stdout.buffer.getvalue().decode(encoding))
    return patch.object(native_worker.subprocess, "run", run)


class NativeFixture(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for target, name, value in ((native_worker, "token_hex", lambda length: "ab12cd34"[:2 * length]), (documents, "_late", threading.Event())):
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        self.root = Path(directory.name).resolve()
        self.hwp, self.hwpx = self.root / "계획서.hwp", self.root / "계획서.hwpx"
        self.hwp.write_text("가상 과제 개요\n[[그림 1]]\n<그림 1> 추진체계\n앞 [[그림 2]] 뒤", encoding="utf-8")
        write_hwpx(self.hwpx, f'<hp:p><hp:run charPrIDRef="1">{SECTION}<hp:t>가상 과제 개요</hp:t></hp:run></hp:p>',
                   *map(paragraph, ("[[그림 1]]", "<그림 1> 추진체계", "앞 [[그림 2]] 뒤")))
        for name in ("추진체계.png", "시험대.png"):
            (self.root / name).write_bytes(b"picture bytes")
        self.pictures = [{"marker": "[[그림 2]]", "path": str(self.root / "시험대.png"), "width_mm": 80, "height_mm": 40.5},
                         {"marker": "[[그림 1]]", "path": str(self.root / "추진체계.png"), "width_mm": 160, "height_mm": 90}]
        self.before = self.files()

    def files(self):
        return {path.relative_to(self.root).as_posix(): path.read_bytes() if path.is_file() else None for path in self.root.rglob("*")}

    def fails(self, error, message, action, hancom):
        """The call reports message and leaves the folder as it was: no output, no staging folder, the source unchanged."""
        with patch.object(documents, "_hancom", lambda: _application(hancom)), self.assertRaisesRegex(error, message):
            action()
        self.assertEqual(self.files(), self.before)


class PictureInsertionTests(NativeFixture):
    def test_each_marker_becomes_its_own_picture_at_the_asked_size(self):
        for source, kind in ((self.hwpx, "hwpx"), (self.hwp, "hwp")):
            output = self.root / f"그림 넣음.{kind}"
            with self.subTest(kind=kind), patch.object(documents, "_hancom", lambda: _application(FakeHancom())):
                result = documents.insert_pictures(source, output, self.pictures)
                saved = texts(output) if kind == "hwpx" else output.read_text(encoding="utf-8").split("\n")
                self.assertEqual(saved, ["가상 과제 개요", "<추진체계.png 45354x25512 inline>", "<그림 1> 추진체계", "앞 <시험대.png 22677x11480 inline> 뒤"])
                self.assertEqual((result["pictures_inserted"], result["rendered_verified"]), (2, False))
                self.assertEqual(result["output_sha256"], sha256(output.read_bytes()).hexdigest())
                self.assertEqual({name: data for name, data in self.files().items() if not name.startswith("그림 넣음")}, self.before)

    def test_whatever_hancom_refuses_leaves_no_output_and_no_working_folder(self):
        for call, message in (("Open", "could not open"), ("RepeatFind", r"could not select picture marker: \[\[그림 2\]\]"), ("InsertPicture", r"could not insert picture: \[\[그림 2\]\]"),
                              ("SaveAs", "could not save the document with embedded pictures")):
            with self.subTest(call=call):
                self.fails(RuntimeError, message, lambda: documents.insert_pictures(self.hwpx, self.root / "새.hwpx", self.pictures), FakeHancom(refuses=call))

    def test_a_marker_the_document_does_not_hold_stops_before_anything_is_replaced(self):
        hancom = FakeHancom()
        self.pictures[1]["marker"] = "[[그림 9]]"
        self.fails(ValueError, "exactly once", lambda: documents.insert_pictures(self.hwpx, self.root / "새.hwpx", self.pictures), hancom)
        self.assertEqual(hancom.pictures, [])

    def test_a_wrong_request_is_refused_before_hancom_starts(self):
        first, second = self.pictures
        for pictures, output, message in (([], "새.hwpx", "At least one picture"), ([{**first, "caption": "시험대"}], "새.hwpx", "needs marker, path, width_mm and height_mm only"),
                                          ([{**first, "marker": "[[그림\n2]]"}], "새.hwpx", "without line breaks"), ([{**first, "path": str(self.root / "없음.png")}], "새.hwpx", "does not exist"),
                                          ([{**first, "height_mm": 0}], "새.hwpx", r"\(0, 1000\]"), ([{**first, "width_mm": "80"}], "새.hwpx", r"\(0, 1000\]"),
                                          ([first, {**second, "marker": "그림 2"}], "새.hwpx", "must not contain one another"), ([first], "새.pdf", r"must be \.hwp or \.hwpx"),
                                          ([{**second, "width_mm": 171}], "새.hwpx", r"wider than the page body it sits in \(170\.0 mm\)")):
            with self.subTest(message=message), patch.object(documents, "_hancom", side_effect=AssertionError("Hancom was started")), self.assertRaisesRegex(ValueError, message):
                documents.insert_pictures(self.hwpx, self.root / output, pictures)
        self.assertEqual(self.files(), self.before)

    def test_a_finished_file_is_kept_when_hancom_does_not_quit(self):
        hancom, output = FakeHancom(), self.root / "새.hwpx"
        hancom.Quit.side_effect = RuntimeError("Quit hung")
        with patch.object(documents.sys, "platform", "win32"), patch.dict(sys.modules, com_modules(hancom)):
            result = documents.insert_pictures(self.hwpx, output, self.pictures)
        self.assertIn("Quit hung", result["warning"])
        self.assertIn("<추진체계.png 45354x25512 inline>", texts(output))


class ConversionTests(NativeFixture):
    def convert(self, source, name):
        return lambda: documents.convert_document(source, self.root / name, name.rsplit(".", 1)[1])

    def test_a_refused_or_empty_save_is_not_published(self):
        self.fails(RuntimeError, "could not open", self.convert(self.hwp, "새.pdf"), FakeHancom(refuses="Open"))
        self.fails(RuntimeError, "could not save the requested output format", self.convert(self.hwp, "새.pdf"), FakeHancom(refuses="SaveAs"))
        for save in (lambda path, kind, options: True, lambda path, kind, options: Path(path).write_bytes(b"") == 0):
            hancom = FakeHancom()
            hancom.SaveAs = save
            self.fails(RuntimeError, "did not produce a nonempty file", self.convert(self.hwp, "새.pdf"), hancom)

    def test_a_source_saved_by_someone_else_meanwhile_is_not_published(self):
        hancom, save = FakeHancom(), FakeHancom.SaveAs

        def edited_meanwhile(path, kind, options):
            self.hwp.write_text("다른 사람이 고친 개요", encoding="utf-8")
            return save(hancom, path, kind, options)

        hancom.SaveAs = edited_meanwhile
        self.before["계획서.hwp"] = "다른 사람이 고친 개요".encode("utf-8")
        self.fails(RuntimeError, "Source changed during the native operation", self.convert(self.hwp, "새.pdf"), hancom)

    def test_a_saved_file_hancom_still_holds_is_published_once_its_document_is_closed(self):
        hancom, publish = FakeHancom(), documents._publish

        def held(staged, output):
            if hancom.open:
                raise PermissionError("The process cannot access the file because it is being used by another process")
            publish(staged, output)

        with patch.object(documents, "_hancom", lambda: _application(hancom)), patch.object(documents, "_publish", held):
            self.convert(self.hwp, "새.hwpx")()
        self.assertEqual(texts(self.root / "새.hwpx")[0], "가상 과제 개요")
        self.assertEqual(set(self.files()) - set(self.before), {"새.hwpx"})

    @unittest.skipUnless(sys.platform == "win32", "Other systems remove a file that is in use.")
    def test_a_result_is_kept_and_the_working_folder_named_while_hancom_holds_a_file_in_it(self):
        hancom, save, held = FakeHancom(), FakeHancom.SaveAs, []

        def saved_and_held(path, kind, options):
            answer = save(hancom, path, kind, options)
            held.append(open(path, "rb"))
            return answer

        hancom.SaveAs = saved_and_held
        for convert, name in ((self.convert(self.hwp, "새.pdf"), "새.pdf"), (lambda: documents.insert_pictures(self.hwpx, self.root / "그림.hwpx", self.pictures), "그림.hwpx")):
            with patch.object(documents, "_hancom", lambda: _application(hancom)):
                result = convert()
            folder, = self.root.glob("korea-rnd-*")
            self.assertIn(f"The working folder {folder.name} beside the output is still in use", result["warning"])
            self.assertEqual(result["output_sha256"], sha256((self.root / name).read_bytes()).hexdigest())
            held.pop().close()
            next(folder.iterdir()).unlink()
            folder.rmdir()

    def test_the_wrong_kind_of_file_is_refused_before_or_instead_of_an_output(self):
        with patch.object(documents, "_hancom", side_effect=AssertionError("Hancom was started")), self.assertRaisesRegex(ValueError, "must agree"):
            documents.convert_document(self.hwp, self.root / "새.pdf", "hwpx")
        self.fails(ValueError, "must be an HWP or HWPX", self.convert(self.root / "시험대.png", "새.pdf"), FakeHancom())

    def test_a_two_up_form_warns_that_its_pdf_can_lose_columns(self):
        with zipfile.ZipFile(self.hwpx, "a") as archive:
            archive.writestr("settings.xml", '<settings><config-item name="PrintMethod" type="short">4</config-item></settings>')
        with patch.object(documents, "_hancom", lambda: _application(FakeHancom())):
            result = self.convert(self.hwpx, "새.pdf")()
        self.assertEqual(result["source_print_method"], 4)
        self.assertIn("print copy with method 0", result["print_method_note"])

    def test_a_document_that_only_hancom_can_open_is_reported_as_saved(self):
        # Locked by a document security program it is no ZIP file to anyone else; the others have print settings that cannot be read or are encrypted.
        locked, unread, encrypted = (self.root / f"{name} 계획서.hwpx" for name in ("잠긴", "설정이 깨진", "암호가 걸린"))
        locked.write_text("가상 과제 개요", encoding="utf-8")
        for source in (unread, encrypted):
            write_hwpx(source, paragraph("가상 과제 개요"))
            with zipfile.ZipFile(source, "a") as archive:
                archive.writestr("settings.xml", "<settings")
        data = bytearray(encrypted.read_bytes())
        data[data.rfind(b"PK\x01\x02") + 8] |= 1  # The last member, marked as encrypted.
        encrypted.write_bytes(data)
        for source in (locked, unread, encrypted):
            hancom = FakeHancom()
            hancom.Open = lambda path, kind, options, hancom=hancom, source=source: FakeHancom.Open(hancom, path, "HWP" if source is locked else kind, options)
            with self.subTest(source=source.name), patch.object(documents, "_hancom", lambda: _application(hancom)):
                result = self.convert(source, "새.pdf")()
                self.assertEqual((self.root / "새.pdf").read_text(encoding="utf-8"), "가상 과제 개요")
                self.assertEqual(result["output_sha256"], sha256((self.root / "새.pdf").read_bytes()).hexdigest())
                self.assertNotIn("source_print_method", result)
                (self.root / "새.pdf").unlink()

    def sideways(self, hancom, source=None, **patches):
        """The result of a conversion and the words on the sideways page of its PDF."""
        if source is None:
            source = self.hwpx
            hancom.with_settings(source)
        before, running, starts = self.files(), [], patches.get("starts", 2)

        @contextmanager
        def program():
            nonlocal starts
            self.assertEqual(running, [], "Windows hands out the program that is still there.")
            if not starts:
                raise RuntimeError("Hancom closed or crashed in the middle of this call") from ClosingHancom("원격 프로시저를 호출하지 못했습니다.")
            starts -= 1
            hancom.prints = 0
            running.append(hancom)
            try:
                yield hancom
            finally:
                running.clear()

        with patch.object(documents, "_hancom", program), patch.object(native_worker, "timeout_seconds", return_value=patches.get("seconds", 600)):
            result = self.convert(source, "small.pdf")()  # The name of a working file, to show that it is not overwritten.
        self.assertEqual({name: data for name, data in self.files().items() if name != "small.pdf"}, before)
        self.assertEqual(result["output_sha256"], sha256((self.root / "small.pdf").read_bytes()).hexdigest())
        words = printed_text(self.root / "small.pdf")
        (self.root / "small.pdf").unlink()
        return result, words

    def test_a_sideways_page_is_completed_from_a_second_smaller_print(self):
        for source, opened in ((self.hwp, ["계획서.hwp", "small.hwpx"]), (None, ["계획서.hwpx", "small.hwpx"])):
            with self.subTest(source=source):
                hancom = SidewaysHancom()
                result, words = self.sideways(hancom, source)
                self.assertEqual((result["restored_pages"], hancom.opened), ([2], opened))
                self.assertIn("20 cm", result["restored_note"])
                self.assertNotIn("wide_pages_note", result)
                self.assertIn("Basis of the goal", words)

    def test_a_sideways_page_that_cannot_be_completed_is_named(self):
        crashing = SidewaysHancom()
        save = crashing.SaveAs

        def crashes_in_the_second_print(path, kind, options):
            if len(crashing.opened) > 1:
                raise ClosingHancom("원격 프로시저를 호출하지 못했습니다.")
            return save(path, kind, options)

        crashing.SaveAs = crashes_in_the_second_print
        for hancom, patches, reason, again in ((SidewaysHancom(zoom=None), {}, "could not be made (Expected one existing short ZoomX setting", False), (SidewaysHancom(zoom=60), {}, "already prints at 60 x 60 %", False),
                                               (SidewaysHancom(), {"seconds": 0}, "could not be made (no time was left for it within KOREA_RND_HANCOM_TIMEOUT)", False),
                                               (SidewaysHancom(), {"starts": 1}, "could not be made, because Hancom closed or crashed (원격 프로시저를", True),
                                               (SidewaysHancom(second="Words of another page"), {}, "does not match the first one", True), (crashing, {}, "could not be made, because Hancom closed or crashed (원격 프로시저를", True),
                                               (VanishingHancom(SidewaysHancom(), 2), {}, "could not be made, because Hancom closed or crashed (HWPFrame.HwpObject.SaveAs", True)):
            with self.subTest(reason=reason):
                write_hwpx(self.hwpx, paragraph("가상 과제 개요"))
                result, words = self.sideways(hancom, **patches)
                self.assertNotIn("restored_pages", result)
                self.assertTrue(result["wide_pages_note"].startswith("Page 2 of this PDF is sideways"), result["wide_pages_note"])
                self.assertIn(reason, result["wide_pages_note"])
                self.assertEqual("Convert the document once more" in result["wide_pages_note"], again)
                self.assertIn("Goals of the project", words)
        self.assertTrue(documents._wide_pages_note(list(range(3, 17)), "was not made").startswith("Pages 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14 … of this PDF are sideways"))

    def test_the_time_spent_waiting_counts_when_there_is_to_be_a_second_print(self):
        # The turn comes after 100 s and a print takes 200 s, so the second one ends after 600 s at the latest. Without the wait it would be 500 s: then another try can help.
        for seconds, printed_again, another_try in ((601, True, False), (600, False, True), (501, False, True), (500, False, False)):
            now, hancom = [0], SidewaysHancom()
            save = hancom.SaveAs

            @contextmanager
            def turn():
                now[0] += 100
                yield

            def slowly(path, kind, options):
                now[0] += 200 if kind == "PDF" else 0
                return save(path, kind, options)

            hancom.SaveAs = slowly
            with self.subTest(seconds=seconds), patch.object(documents, "_one_at_a_time", turn), patch.object(documents.time, "monotonic", lambda: now[0]):
                result, _ = self.sideways(hancom, self.hwp, seconds=seconds)
                self.assertEqual(("restored_pages" in result, "Convert the document once more" in result.get("wide_pages_note", "")), (printed_again, another_try))

    def test_a_second_print_that_cannot_be_published_is_not_spoken_of(self):
        publish = documents._publish

        def held(staged, output):
            if staged.name == "whole.pdf":
                raise PermissionError(13, "used by another process")
            publish(staged, output)

        with patch.object(documents, "_publish", held):
            result, words = self.sideways(SidewaysHancom())
        self.assertEqual([name for name in result if name.startswith(("restored", "wide"))], ["wide_pages_note"])
        self.assertIn("used by another process", result["wide_pages_note"])
        self.assertNotIn("Basis of the goal", words)

    def test_a_print_that_another_program_holds_is_named_when_there_is_no_second_hancom(self):
        with patch.object(documents, "_publish", side_effect=PermissionError("used by another process")), self.assertRaisesRegex(PermissionError, "used by another process"):
            self.sideways(SidewaysHancom(), starts=1)

    def test_a_source_saved_by_someone_else_during_the_second_print_is_not_published(self):
        hancom, edited = SidewaysHancom(), "다른 사람이 고친 개요".encode("utf-8")
        save = hancom.SaveAs

        def edited_meanwhile(path, kind, options):
            if hancom.opened[-1] == "small.hwpx":
                self.hwp.write_bytes(edited)
            return save(path, kind, options)

        hancom.SaveAs = edited_meanwhile
        with self.assertRaisesRegex(RuntimeError, "^Source changed during the native operation; output was not published.$"):
            self.sideways(hancom, self.hwp)
        self.assertEqual(self.files(), {**self.before, "계획서.hwp": edited})

    def test_what_is_known_of_the_sideways_pages_is_in_the_working_folder_before_hancom_closes(self):
        kept, publish = {}, documents._publish_while_open

        def look(*arguments):
            folder, = self.root.glob("korea-rnd-convert-*")
            kept.update(json.loads((folder / "notes.json").read_text(encoding="utf-8")))
            publish(*arguments)

        with patch.object(documents, "_publish_while_open", look):
            for hancom, names in ((SidewaysHancom(), {"restored_pages", "restored_note"}), (SidewaysHancom(second="Words of another page"), {"wide_pages_note"}), (SidewaysHancom(method=4), {"print_method_note"})):
                kept.clear()
                result, _ = self.sideways(hancom, self.hwp)
                self.assertEqual(kept, {name: result[name] for name in names})

    def test_a_document_printed_two_up_is_not_printed_again(self):
        for source in (self.hwp, None):
            hancom = SidewaysHancom(method=4)
            result, _ = self.sideways(hancom, source)
            self.assertIn("print copy with method 0", result["print_method_note"])
            self.assertEqual((len(hancom.opened), result.keys() & {"restored_pages", "wide_pages_note"}), (1, set()))

    def test_an_hwp_is_read_through_a_converted_copy_and_reported_as_itself(self):
        temporary = self.root / "temp"
        temporary.mkdir()
        with patch.object(documents, "_hancom", lambda: _application(FakeHancom())), patch.object(tempfile, "tempdir", str(temporary)):
            result = documents.inspect_document(self.hwp)
        self.assertEqual([item["text"] for item in result["sections"][0]["paragraphs"]], ["가상 과제 개요", "[[그림 1]]", "<그림 1> 추진체계", "앞 [[그림 2]] 뒤"])
        self.assertEqual((result["source"], result["format"], result["backend"]), (str(self.hwp), "hwp", "hancom_to_hwpx"))
        self.assertEqual(result["source_sha256"], sha256(self.hwp.read_bytes()).hexdigest())
        self.assertEqual(self.files(), {**self.before, "temp": None})

    def test_reading_a_missing_file_or_another_format_says_so(self):
        for name, message in (("없음.hwp", "does not exist"), ("시험대.png", "HWPX and HWP")):
            with self.assertRaisesRegex(ValueError, message):
                documents.inspect_document(self.root / name)


class LongPathTests(NativeFixture):
    def test_an_output_path_too_long_for_the_working_folder_is_refused_before_hancom_starts(self):
        folder = self.root / ("a" * max(1, 180 - len(str(self.root))))
        folder.mkdir()
        self.before = self.files()
        named = lambda length, kind: folder / ("b" * (length - len(str(folder)) - 2 - len(kind)) + "." + kind)
        with patch.object(documents.sys, "platform", "win32"):
            for action in (lambda: documents.convert_document(self.hwp, named(229, "pdf"), "pdf"), lambda: documents.insert_pictures(self.hwpx, named(229, "hwpx"), self.pictures)):
                with patch.object(documents, "_hancom", side_effect=AssertionError("Hancom was started")), self.assertRaisesRegex(ValueError, "229 characters long and Hancom needs one of at most 228"):
                    action()
            self.assertEqual(self.files(), self.before)
            with patch.object(documents, "_hancom", lambda: _application(FakeHancom())):
                self.assertTrue(Path(documents.convert_document(self.hwp, named(228, "pdf"), "pdf", "ab12")["output"]).is_file())


class HancomStartTests(NativeFixture):
    """What is missing is named, and nothing is left behind, when Hancom cannot be used at all."""

    def refused(self, message, platform, modules):
        with patch.object(documents.sys, "platform", platform), patch.dict(sys.modules, modules), patch.dict(documents.os.environ, {"KOREA_RND_HANCOM_MODULE": ""}), self.assertRaisesRegex(RuntimeError, message):
            documents.convert_document(self.hwp, self.root / "새.pdf", "pdf")
        self.assertEqual(self.files(), self.before)

    def test_another_system_is_told_that_windows_is_needed(self):
        modules = com_modules(FakeHancom())
        self.refused("require Windows, Hancom Hangul and pywin32", "linux", modules)
        modules["win32com.client"].DispatchEx.assert_not_called()

    def test_a_missing_pywin32_is_named(self):
        self.refused("Install the optional windows dependency", "win32", {"pythoncom": None, "win32com": None, "win32com.client": None})

    def test_a_pc_without_hancom_is_told_so_at_once(self):
        for code in (-2147221164, -2147221005):
            modules = com_modules(None)
            unknown = type("com_error", (Exception,), {"hresult": code})("클래스가 등록되지 않았습니다.")
            modules["win32com.client"].DispatchEx = Mock(side_effect=unknown)
            self.refused("not installed on this PC.*save it as HWPX in Hangul on another PC.*For a PDF, use proposal_convert_document of this kit on a PC with Hancom", "win32", modules)
            modules["win32com.client"].DispatchEx.assert_called_once()

    def test_an_unregistered_file_path_module_closes_hancom_again(self):
        hancom = FakeHancom(refuses="RegisterModule")
        hancom.Open = Mock()
        modules = com_modules(hancom)
        self.refused("not registered as FilePathCheckerModule or FilePathCheckerModuleExample", "win32", modules)
        hancom.Open.assert_not_called()
        hancom.Quit.assert_called_once_with()
        modules["pythoncom"].CoUninitialize.assert_called_once_with()


class ClosingHancom(Exception):
    """What pywin32 raises when the program behind an object has gone."""
    hresult = -2147023170


class ConsecutiveCallTests(NativeFixture):
    """Seen with the real program: a call right after another one was handed the Hancom that was still closing."""

    def convert(self, objects):
        modules = com_modules(None)
        modules["win32com.client"].DispatchEx = Mock(side_effect=objects)
        with patch.object(documents.sys, "platform", "win32"), patch.dict(sys.modules, modules), patch.dict(documents.os.environ, {"KOREA_RND_HANCOM_MODULE": ""}), patch.object(documents.time, "sleep") as sleep:
            try:
                return documents.convert_document(self.hwp, self.root / "새.pdf", "pdf"), sleep
            finally:
                self.starts = modules["win32com.client"].DispatchEx.call_count

    def closing(self, call="XHwpWindows"):
        hancom = FakeHancom()
        gone = Mock(side_effect=ClosingHancom("원격 프로시저를 호출하지 못했습니다."))
        setattr(hancom, call, SimpleNamespace(Item=gone) if call == "XHwpWindows" else gone)
        return hancom

    def test_a_hancom_that_is_still_closing_is_asked_for_again(self):
        for call in ("XHwpWindows", "RegisterModule", "SetMessageBoxMode"):
            with self.subTest(call=call):
                old, new = self.closing(call), FakeHancom()
                result, sleep = self.convert([old, new])
                self.assertEqual((self.starts, sleep.call_count, "warning" in result), (2, 1, False))
                old.Quit.assert_not_called()
                new.Quit.assert_called_once_with()
                (self.root / "새.pdf").unlink()

    def test_a_hancom_that_goes_while_a_name_is_looked_up_is_asked_for_again(self):
        old = FakeHancom()
        del old.XHwpWindows
        self.assertNotIn("warning", self.convert([old, FakeHancom()])[0])
        self.assertEqual(self.starts, 2)

    def test_a_hancom_that_never_answers_ends_with_its_error(self):
        with self.assertRaisesRegex(RuntimeError, "closed or crashed.*nothing was saved.*원격 프로시저.*Run the same call again"):
            self.convert([self.closing() for _ in range(4)])
        self.assertEqual(self.starts, 4)
        self.assertEqual(self.files(), self.before)

    def test_a_hancom_that_goes_in_the_middle_of_its_work_is_named(self):
        for call, code in (("Open", -2147023170), ("Open", -2147417851), ("SaveAs", -2147023174), ("SaveAs", -2147417848)):
            with self.subTest(call=call, code=code), patch.object(ClosingHancom, "hresult", code), \
                    self.assertRaisesRegex(RuntimeError, "closed or crashed in the middle of this call, and nothing was saved: 원격 프로시저"):
                self.convert([self.closing(call)])
            self.assertEqual((self.starts, self.files()), (1, self.before))

    def test_a_hancom_that_ends_right_after_opening_is_named_and_a_fault_of_the_kit_is_not_taken_for_that(self):
        with self.assertRaisesRegex(RuntimeError, "closed or crashed in the middle of this call, and nothing was saved: HWPFrame.HwpObject.SaveAs"):
            self.convert([VanishingHancom(FakeHancom(), 1)])
        self.assertEqual((self.starts, self.files()), (1, self.before))
        # An error the kit does not know counts as the end of the program only when that no longer answers.
        unknown = type("com_error", (Exception,), {"hresult": -2147023179})
        for error in (AttributeError, unknown):
            with self.subTest(error=error.__name__), patch.object(documents, "_save_as", side_effect=error("알 수 없는 인터페이스")):
                with self.assertRaisesRegex(error, "^알 수 없는 인터페이스$"):
                    self.convert([FakeHancom()])
                with self.assertRaisesRegex(RuntimeError, "closed or crashed in the middle of this call, and nothing was saved: 알 수 없는 인터페이스"):
                    self.convert([VanishingHancom(FakeHancom(), 1)])

    def test_another_failure_is_not_tried_again(self):
        hancom = FakeHancom()
        hancom.SetMessageBoxMode = Mock(side_effect=OSError("access denied"))
        with self.assertRaisesRegex(OSError, "access denied"):
            self.convert([hancom])
        hancom.Quit.assert_called_once_with()

    def test_the_second_print_is_made_by_a_program_of_its_own(self):
        for closes in (True, False):
            with self.subTest(closes=closes):
                first, second, order = SidewaysHancom(), SidewaysHancom(), []
                opens = second.Open

                def quits():
                    order.append("first quits")
                    if not closes:
                        raise ClosingHancom("원격 프로시저를 호출하지 못했습니다.")

                first.Quit = Mock(side_effect=quits)
                second.Open = lambda *arguments: order.append("second opens") or opens(*arguments)
                result, _ = self.convert([first, second])
                self.assertEqual(order, ["first quits", "second opens"])
                self.assertEqual((self.starts, first.opened, second.opened, result["restored_pages"]), (2, ["계획서.hwp"], ["small.hwpx"], [2]))
                for hancom in (first, second):
                    hancom.Quit.assert_called_once_with()
                # What is known of the first program is not lost.
                self.assertEqual("cleanup failed afterwards: 원격 프로시저" in result.get("warning", ""), not closes)
                (self.root / "새.pdf").unlink()

    def test_the_call_ends_after_the_program_has_ended(self):
        order, hancom = [], FakeHancom()
        hancom.Quit = Mock(side_effect=lambda: order.append("quit"))
        with patch.object(documents, "_program_behind", return_value=77), patch.object(documents, "_wait_for_end", side_effect=lambda program, seconds=10, since=None: order.append((program, seconds, since))), \
                patch.object(documents.time, "time", return_value=5000.0):
            self.convert([hancom])
            self.assertEqual(order, ["quit", (77, 10, 4999.0)])
            (self.root / "새.pdf").unlink()
            order.clear()
            # One that is still closing for an earlier call is only waited for.
            self.convert([self.closing("RegisterModule"), hancom])
        self.assertEqual(order, [(77, 0.5, None), "quit", (77, 10, 4999.0)])

    @unittest.skipUnless(sys.platform == "win32", "Hancom runs on Windows only.")
    def test_a_program_that_stays_after_its_quit_is_ended_when_this_call_started_it(self):
        # Seen with the real one after a crash. Here it is a program with a window that does not show and that never closes.
        def out_of_time(program, seconds, since):
            with patch.object(documents, "_at_work", [(program, since)] if since else []):
                documents.end_hancom()

        began = time.time() - 1
        code = ("import ctypes, time\ncreate = ctypes.windll.user32.CreateWindowExW\ncreate.restype = ctypes.c_void_p\n"
                "print(create(0, 'STATIC', 'hidden', 0, 0, 0, 1, 1, None, None, None, None), flush=True)\ntime.sleep(60)")
        for end in (documents._wait_for_end, out_of_time):
            with self.subTest(end=end.__name__), subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True) as program:
                try:
                    window = SimpleNamespace(WindowHandle=program.stdout.readline())
                    for since in (None, time.time()):  # The second one: some other automation had started it before.
                        end(documents._program_behind(window), 0.05, since)
                        with self.assertRaises(subprocess.TimeoutExpired):
                            program.wait(0.5)
                    end(documents._program_behind(window), 0.05, began)
                    self.assertEqual(program.wait(10), 1)
                finally:
                    program.kill()


class OneAtATimeTests(NativeFixture):
    """Two servers on one PC are handed the same Hancom, and the document of the second one would take the place of the first one's."""

    def convert(self, modules, call=None):
        with patch.object(documents.sys, "platform", "win32"), patch.dict(sys.modules, modules), patch.dict(documents.os.environ, {"KOREA_RND_HANCOM_MODULE": "", "KOREA_RND_HANCOM_TIMEOUT": "80"}):
            return call() if call else documents.convert_document(self.hwp, self.root / "새.pdf", "pdf")

    def test_a_call_that_does_not_get_its_turn_says_so_and_starts_nothing(self):
        modules = com_modules(FakeHancom())
        modules["win32event"].WaitForSingleObject.return_value = 258
        with self.assertRaisesRegex(RuntimeError, "^Another session on this PC is using Hancom and was not done within 40 s. Run the same call again when it has finished.$"):
            self.convert(modules)
        modules["win32event"].WaitForSingleObject.assert_called_once_with("mutex", 40_000)
        modules["win32com.client"].DispatchEx.assert_not_called()
        modules["win32event"].ReleaseMutex.assert_not_called()
        self.assertEqual(self.files(), self.before)

    def test_the_turn_is_given_back_however_the_call_ends(self):
        # 128 is the answer when the one before was stopped in the middle of its turn.
        for answer in (0, 128):
            for hancom, fails in ((FakeHancom(), False), (FakeHancom(refuses="Open"), True), (FakeHancom(refuses="RegisterModule"), True)):
                with self.subTest(answer=answer, refuses=hancom.refuses):
                    modules, order = com_modules(hancom), []
                    modules["win32event"].WaitForSingleObject.side_effect = lambda *arguments: order.append("wait") or answer
                    modules["win32com.client"].DispatchEx.side_effect = lambda name: order.append("start") or hancom
                    hancom.Quit.side_effect = lambda: order.append("quit")
                    modules["win32event"].ReleaseMutex.side_effect = order.append
                    with self.assertRaises(RuntimeError) if fails else nullcontext():
                        self.convert(modules)
                    # A conversion takes one turn for all it does. The program inside takes it a second time, which its owner may.
                    self.assertEqual(order, ["wait", "wait", "start", "quit", "mutex", "mutex"])
                    self.assertEqual((self.root / "새.pdf").exists(), not fails)
                    (self.root / "새.pdf").unlink(missing_ok=True)

    def test_both_prints_are_made_in_one_turn(self):
        modules, held, order = com_modules(None), [], []
        modules["win32event"].WaitForSingleObject.side_effect = lambda *arguments: held.append(1) or 0
        modules["win32event"].ReleaseMutex.side_effect = lambda mutex: held.pop() and not held and order.append("free")
        modules["win32com.client"].DispatchEx.side_effect = lambda name: order.append("start") or SidewaysHancom()
        self.assertEqual(self.convert(modules)["restored_pages"], [2])
        self.assertEqual(order, ["start", "start", "free"])

    def test_files_that_were_saved_while_the_call_waited_count_as_they_are_when_its_turn_comes(self):
        first, edited = self.hwp.read_bytes(), "고친 과제 개요\n[[그림 1]]\n<그림 1> 추진체계\n앞 [[그림 2]] 뒤".encode("utf-8")
        for name, call in (("convert", lambda: documents.convert_document(self.hwp, self.root / "새.hwp", "hwp")), ("insert", lambda: documents.insert_pictures(self.hwp, self.root / "그림.hwp", self.pictures)),
                           ("read", lambda: documents.inspect_document(self.hwp))):
            with self.subTest(name=name):
                self.hwp.write_bytes(first)
                modules = com_modules(FakeHancom())
                modules["win32event"].WaitForSingleObject.side_effect = lambda *arguments: self.hwp.write_bytes(edited) and 0
                result = self.convert(modules, call)
                self.assertEqual(result["source_sha256"], sha256(edited).hexdigest())
                self.assertTrue((result["sections"][0]["paragraphs"][0]["text"] if name == "read" else Path(result["output"]).read_text(encoding="utf-8")).startswith("고친 과제 개요"))

    def test_an_output_that_was_made_while_the_call_waited_is_seen_before_hancom_starts(self):
        for output, call in ((self.root / "새.pdf", None), (self.root / "그림.hwp", lambda: documents.insert_pictures(self.hwp, self.root / "그림.hwp", self.pictures))):
            with self.subTest(output=output.name):
                modules = com_modules(FakeHancom())
                modules["win32event"].WaitForSingleObject.side_effect = lambda *arguments: output.write_bytes(b"of another call") and 0
                with self.assertRaisesRegex(ValueError, "Output already exists"):
                    self.convert(modules, call)
                modules["win32com.client"].DispatchEx.assert_not_called()
                self.assertEqual(output.read_bytes(), b"of another call")

    def test_a_mutex_that_cannot_be_opened_does_not_stop_the_call(self):
        modules = com_modules(FakeHancom())
        modules["win32event"].CreateMutex.side_effect = OSError(5, "액세스가 거부되었습니다.")
        self.assertNotIn("warning", self.convert(modules))
        modules["win32event"].WaitForSingleObject.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32" and find_spec("win32event"), "The mutex is one of Windows.")
    def test_a_second_program_waits_for_the_first_one(self):
        name = f"korea-rnd-mcp-test-{os.getpid()}"
        code = (f"import sys\nfrom korea_rnd_mcp import documents, native_worker\ndocuments._MUTEX = {name!r}\nnative_worker.timeout_seconds = lambda: float(sys.argv[1])\n"
                "with documents._one_at_a_time():\n    print('its turn')\n")
        ask = lambda seconds: [sys.executable, "-c", code, str(seconds)]
        with patch.object(documents, "_MUTEX", name):
            with documents._one_at_a_time():
                with documents._one_at_a_time():
                    pass
                refused = subprocess.run(ask(0.2), capture_output=True, text=True, encoding="utf-8")
                self.assertIn("Another session on this PC is using Hancom", refused.stderr)
                waiting = subprocess.Popen(ask(60), stdout=subprocess.PIPE, text=True)
                with self.assertRaises(subprocess.TimeoutExpired):
                    waiting.wait(1)
            self.assertEqual(waiting.communicate(timeout=30)[0].strip(), "its turn")


class TimeLimitTests(NativeFixture):
    """The server stops the worker at the limit, but not Hancom, which the next call would be handed. So the worker ends its Hancom itself, a little before."""

    def convert(self, *programs):
        modules = com_modules(None)
        modules["win32com.client"].DispatchEx.side_effect = programs
        with patch.object(documents.sys, "platform", "win32"), patch.dict(sys.modules, modules), worker_in_process(), \
                patch.dict(documents.os.environ, {"KOREA_RND_HANCOM_MODULE": "", "KOREA_RND_HANCOM_TIMEOUT": "80"}):
            try:
                return native_worker.call_native("convert", source=str(self.hwp), output=str(self.root / "새.pdf"), format="pdf")
            finally:
                self.starts = modules["win32com.client"].DispatchEx.call_count

    def ended_while_it_saves(self, name):
        hancom = SidewaysHancom()
        save = hancom.SaveAs

        def saves(path, kind, options):
            if Path(path).name == name:
                documents.end_hancom()
                raise ClosingHancom("원격 프로시저를 호출하지 못했습니다.")
            return save(path, kind, options)

        hancom.SaveAs = saves
        return hancom

    def test_a_call_without_a_print_says_that_its_time_ran_out(self):
        with self.assertRaisesRegex(RuntimeError, r"\AHancom operation timed out after 80 s and no output was published\. The wait for another session on this PC counts, too: .* KOREA_RND_HANCOM_TIMEOUT sets the limit\.\Z"):
            self.convert(self.ended_while_it_saves("새.pdf"))
        self.assertEqual((self.starts, self.files()), (1, self.before))

    def test_the_first_print_is_published_when_the_time_runs_out_later(self):
        closing = SidewaysHancom()
        closing.Quit = Mock(side_effect=documents.end_hancom)
        # In the second print, or before the second Hancom starts, which then does not start at all.
        for programs, starts in (((SidewaysHancom(), self.ended_while_it_saves("small.pdf")), 2), ((closing,), 1)):
            with self.subTest(starts=starts):
                documents._late.clear()
                result = self.convert(*programs)
                self.assertEqual(self.starts, starts)
                self.assertIn("the second print that has them was not finished within 80 s (KOREA_RND_HANCOM_TIMEOUT sets the limit). Compare the tables on this page", result["wide_pages_note"])
                self.assertNotIn("restored_pages", result)
                self.assertIn("Goals of the project", printed_text(self.root / "새.pdf"))
                (self.root / "새.pdf").unlink()
                self.assertEqual(self.files(), self.before)

    def test_the_hancom_at_work_is_known_until_it_has_closed(self):
        known, hancom = [], FakeHancom()
        hancom.Quit = Mock(side_effect=lambda: known.append(list(documents._at_work)))
        for program, expected in ((77, [(77, 4999.0)]), (None, [])):  # None: Windows did not say which program it is.
            with self.subTest(program=program), patch.object(documents, "_program_behind", return_value=program), patch.object(documents, "_wait_for_end"), patch.object(documents.time, "time", return_value=5000.0):
                self.convert(hancom)
            self.assertEqual((known.pop(), documents._at_work), (expected, []))
            (self.root / "새.pdf").unlink()

    def test_the_worker_process_ends_by_itself_when_no_server_ends_it(self):
        # It gets no request, so it waits as it would for a program that does not answer. Its pauses are printed instead of made.
        code = ("import runpy, time\nfrom korea_rnd_mcp import documents\ntime.sleep = lambda seconds: print(seconds, documents._late.is_set(), flush=True)\n"
                "runpy.run_module('korea_rnd_mcp.native_worker', run_name='__main__')\n")
        with subprocess.Popen([sys.executable, "-P", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={**os.environ, "KOREA_RND_HANCOM_TIMEOUT": "45"}) as program:
            self.assertEqual((program.wait(60), program.stdout.read().split()), (1, ["35.0", "False", "30", "True"]))


class WorkerTests(NativeFixture):
    def test_each_operation_reaches_the_documents_module_and_answers_in_utf8(self):
        with worker_in_process(FakeHancom()):
            inspected = native_worker.call_native("inspect", source=str(self.hwp))
        self.assertEqual(inspected["sections"][0]["paragraphs"][2]["text"], "<그림 1> 추진체계")
        folders, hancom = [], FakeHancom()
        save = hancom.SaveAs
        hancom.SaveAs = lambda path, kind, options: folders.append(Path(path).parent.name) or save(path, kind, options)
        with worker_in_process(hancom):
            converted = native_worker.call_native("convert", source=str(self.hwp), output=str(self.root / "새 ⋅ 판.hwpx"), format="HWPX")
        self.assertEqual((converted["output"], converted["format"]), (str(self.root / "새 ⋅ 판.hwpx"), "hwpx"))
        self.assertEqual(texts(converted["output"])[3], "앞 [[그림 2]] 뒤")
        with worker_in_process(hancom):
            inserted = native_worker.call_native("insert", source=str(self.hwp), output=str(self.root / "그림.hwp"), figures=self.pictures)
        # By the mark of the call its own folder is told from that of another session.
        self.assertRegex(" ".join(folders), r"\Akorea-rnd-convert-ab12\w{8} korea-rnd-picture-ab12\w{8}\Z")
        self.assertEqual(inserted["pictures_inserted"], 2)
        self.assertIn("<시험대.png 22677x11480 inline>", Path(inserted["output"]).read_text(encoding="utf-8"))

    def test_an_error_in_the_worker_comes_back_as_its_message(self):
        hancom = FakeHancom()
        hancom.Open = Mock(side_effect=OSError("한글이 응답하지 않음 ⋅ RPC"))
        with worker_in_process(hancom):
            for operation, arguments, message in (("convert", {"source": str(self.hwp), "output": str(self.root / "새.pdf"), "format": "pdf"}, "OSError: 한글이 응답하지 않음 ⋅ RPC"),
                                                  ("convert", {"source": str(self.hwp), "output": str(self.root / "없음/새.pdf"), "format": "pdf"}, "ValueError: Output directory does not exist"),
                                                  ("inspect", {"source": str(self.root / "없음.hwpx")}, "ValueError: Source file does not exist"),
                                                  ("print", {"source": str(self.hwp)}, "ValueError: Unknown internal document operation")):
                with self.subTest(operation=operation), self.assertRaisesRegex(RuntimeError, message):
                    native_worker.call_native(operation, **arguments)
        self.assertEqual(self.files(), self.before)

    def test_a_worker_that_dies_without_a_message_points_to_the_log(self):
        with patch.object(native_worker.subprocess, "run", return_value=subprocess.CompletedProcess([], 3221225477, "\n")), self.assertRaisesRegex(RuntimeError, "inspect the client's MCP log"):
            native_worker.call_native("inspect", source=str(self.hwp))

    def test_a_reading_that_runs_out_of_time_is_reported_though_it_has_no_output_folder(self):
        with patch.object(native_worker.subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 600)), self.assertRaisesRegex(RuntimeError, r"timed out after \d+ s .* End any hidden Hwp\.exe before the next call\. Removed staging folders: none"):
            native_worker.call_native("inspect", source=str(self.hwp))
        self.assertEqual(self.files(), self.before)

    def test_the_copy_an_hwp_is_read_from_goes_even_when_the_worker_is_killed(self):
        # This worker dies while Hancom saves the copy, so nothing of its own clears up, as when the time limit kills it.
        dying = ("import os\nfrom contextlib import nullcontext\nfrom pathlib import Path\nfrom types import SimpleNamespace\nfrom korea_rnd_mcp import documents, native_worker\n"
                 "def save(path, kind, options):\n    Path(path).write_text('가상 과제 개요', encoding='utf-8')\n    os._exit(9)\n"
                 f"documents._MUTEX = {documents._MUTEX!r}\n"
                 "documents._hancom = lambda: nullcontext(SimpleNamespace(Open=lambda *arguments: True, SaveAs=save))\nnative_worker.main()\n")
        temporary, run = self.root / "temp", subprocess.run
        temporary.mkdir()

        def out_of_time(command, **options):
            self.assertEqual(run([sys.executable, "-P", "-c", dying], **options).returncode, 9)
            raise subprocess.TimeoutExpired(command, options["timeout"])

        with patch.object(native_worker.subprocess, "run", out_of_time), patch.object(tempfile, "tempdir", str(temporary)), \
                patch.dict(os.environ, {name: str(temporary) for name in ("TMPDIR", "TEMP", "TMP")}), self.assertRaisesRegex(RuntimeError, "timed out"):
            native_worker.call_native("inspect", source=str(self.hwp))
        self.assertEqual(self.files(), {**self.before, "temp": None})

    def test_a_file_saved_before_the_time_ran_out_is_kept_without_its_working_copy(self):
        output = self.root / "새.pdf"

        def saved_but_still_closing(command, **options):
            folder = self.root / "korea-rnd-convert-ab12cd34"
            folder.mkdir()
            for path in (folder / "새.pdf", output):
                path.write_bytes(b"%PDF saved")
            raise subprocess.TimeoutExpired(command, options["timeout"])

        with patch.object(native_worker.subprocess, "run", saved_but_still_closing):
            result = native_worker.call_native("convert", source=str(self.hwp), output=str(output), format="pdf")
        self.assertEqual(result["output_sha256"], sha256(b"%PDF saved").hexdigest())
        self.assertEqual(self.files(), {**self.before, "새.pdf": b"%PDF saved"})

    def unfinished(self, ending, *files, meanwhile=lambda: None):
        """Convert to 새.pdf with a worker that leaves these files in its working folder and then runs out of time, dies or gives another reason."""
        def stopped(command, **options):
            for name, data in files:
                path = self.root / "korea-rnd-convert-ab12cd34" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            meanwhile()
            if ending == "time":
                raise subprocess.TimeoutExpired(command, options["timeout"])
            return subprocess.CompletedProcess(command, 3221225477, "" if ending == "dead" else ending)

        with patch.object(native_worker.subprocess, "run", stopped):
            return native_worker.call_native("convert", source=str(self.hwp), output=str(self.root / "새.pdf"), format="pdf")

    def sideways_pdf(self):
        path = self.root / "다른 이름.pdf"
        write_text_pdf(path, [pdf_text(60, 700, "Upright page"), pdf_text(30, 520, "Goals of the project")], {1: (842, 595)})
        data = path.read_bytes()
        path.unlink()
        return data

    def test_the_first_print_is_kept_when_the_second_one_does_not_come_back(self):
        first = self.sideways_pdf()
        for ending, words, again in (("time", "was not finished within 600 s", False), ("dead", "was not finished before the worker process ended without a message", True)):
            with self.subTest(ending=ending):
                result = self.unfinished(ending, ("새.pdf", first), ("wide/small.hwpx", b"a copy"), ("wide/small.pdf", b"%PDF half"))
                self.assertEqual(self.files(), {**self.before, "새.pdf": first})
                self.assertEqual((result["output_sha256"], result["source_preserved"], result["rendered_verified"]), (sha256(first).hexdigest(), True, False))
                self.assertIn("The output is the first print", result["warning"])
                self.assertIn(words, result["warning"])
                self.assertIn(words, result["wide_pages_note"])
                self.assertEqual(["Convert the document once more" in result["wide_pages_note"], "KOREA_RND_HANCOM_TIMEOUT sets the limit" in result["wide_pages_note"]], [again, not again])
                self.assertTrue(result["wide_pages_note"].startswith("Page 2 of this PDF is sideways"), result["wide_pages_note"])
                (self.root / "새.pdf").unlink()

    def test_an_unfinished_print_is_not_kept(self):
        first = self.sideways_pdf()
        for name, files in (("the first print was still being written", [("새.pdf", first[:200])]), ("nothing says that it was finished", [("새.pdf", first)]), ("no print at all", [("wide/same.hwpx", b"a copy")]), ("a print that cannot be read", [("새.pdf", first[:200]), ("wide/small.hwpx", b"a copy")])):
            with self.subTest(name), self.assertRaisesRegex(RuntimeError, r"no output was published.* Removed staging folders: \['korea-rnd-convert-ab12cd34'\]"):
                self.unfinished("time", *files)
            self.assertEqual(self.files(), self.before)

    def test_a_print_of_a_source_that_was_changed_meanwhile_is_not_kept(self):
        edited = "다른 사람이 고친 개요".encode("utf-8")
        with self.assertRaisesRegex(RuntimeError, "Hancom worker failed; inspect the client's MCP log"):
            self.unfinished("dead", ("새.pdf", self.sideways_pdf()), ("wide/small.hwpx", b"a copy"), meanwhile=lambda: self.hwp.write_bytes(edited))
        self.assertEqual(self.files(), {**self.before, "계획서.hwp": edited})

    def test_a_source_that_was_renamed_meanwhile_does_not_hide_why_there_is_no_output(self):
        for ending, words in (("time", "timed out after 600 s"), ("dead", "Hancom worker failed")):
            with self.subTest(ending=ending), self.assertRaisesRegex(RuntimeError, words + r".* Removed staging folders: \['korea-rnd-convert-ab12cd34'\]"):
                self.unfinished(ending, ("새.pdf", self.sideways_pdf()), ("wide/small.hwpx", b"a copy"), meanwhile=lambda: self.hwp.rename(self.root / "계획서 최종.hwp"))
            (self.root / "계획서 최종.hwp").rename(self.hwp)
            self.assertEqual(self.files(), self.before)

    def test_a_pdf_whose_hancom_did_not_close_still_tells_about_its_sideways_pages(self):
        data, output = self.sideways_pdf(), self.root / "새.pdf"
        for notes, told in ((b'{"restored_pages": [2]}', {"restored_pages": [2]}), (b'{"restored_pa', {}), (None, {})):
            with self.subTest(notes=notes):
                result = self.unfinished("time", ("새.pdf", data), *([("notes.json", notes)] if notes else []), meanwhile=lambda: output.write_bytes(data))
                self.assertIn("The output was published, but Hancom did not close within 600 s", result["warning"])
                self.assertEqual({name: result[name] for name in result if "pages" in name}, told)
                output.unlink()

    def test_a_working_folder_hancom_still_uses_is_named(self):
        remove = shutil.rmtree
        with patch.object(native_worker.shutil, "rmtree", lambda path, *rest, **options: None if "korea-rnd-convert-" in str(path) else remove(path, *rest, **options)):
            # The worker gave a reason of its own: nothing is removed here, for the folder may still be needed to look at.
            with self.assertRaisesRegex(RuntimeError, r"\ARuntimeError: Hancom could not save the file\. The working folder korea-rnd-convert-ab12cd34 beside the output is still in use; delete it once Hancom has closed\.\Z"):
                self.unfinished("RuntimeError: Hancom could not save the file.", ("새.pdf", b"%PDF half"))
            result = self.unfinished("time", ("새.pdf", self.sideways_pdf()), ("wide/small.hwpx", b"a copy"))
            self.assertTrue(result["warning"].endswith("Then delete the working folder korea-rnd-convert-ab12cd34 beside the output."), result["warning"])
            (self.root / "새.pdf").unlink()
            with self.assertRaisesRegex(RuntimeError, r"Removed staging folders: none\. Still in use: \['korea-rnd-convert-ab12cd34'\]"):
                self.unfinished("time", ("새.pdf", b"%PDF half"))

    def test_the_working_folder_of_another_session_is_left_alone(self):
        other = self.root / "korea-rnd-convert-cd34ab12"
        for ending, words in (("time", r"Removed staging folders: none\.\Z"), ("RuntimeError: Another session is at work.", r"\ARuntimeError: Another session is at work\.\Z")):
            with self.subTest(ending=ending), self.assertRaisesRegex(RuntimeError, words):
                self.unfinished(ending, meanwhile=lambda: other.mkdir() or (other / "다른 작업.pdf").write_bytes(b"still being written"))
            self.assertEqual((other / "다른 작업.pdf").read_bytes(), b"still being written")
            shutil.rmtree(other)

    def test_the_real_worker_process_reads_a_hwpx_and_names_a_missing_file(self):
        # Neither call needs Hancom: a HWPX is read directly, and a missing file is refused first.
        self.assertEqual(native_worker.call_native("inspect", source=str(self.hwpx)), json.loads(json.dumps(documents.inspect_document(self.hwpx))))
        with self.assertRaisesRegex(RuntimeError, "ValueError: Source file does not exist: .*없음.hwpx"):
            native_worker.call_native("inspect", source=str(self.root / "없음.hwpx"))


if __name__ == "__main__":
    unittest.main()
