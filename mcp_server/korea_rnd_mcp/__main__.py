"""Serve over stdio, or print diagnostic/configuration data without editing clients."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import zipfile

from . import __version__, documents
from .native_worker import timeout_seconds
from .workspace import Workspace, catalog


def configuration(workspace: Path, client: str) -> str:
    # -P keeps the folder the client was opened in off the import path; a json.py lying there would run inside the server.
    args = ["-P", "-m", "korea_rnd_mcp", "serve", "--workspace", str(workspace.resolve())]
    command = os.path.abspath(sys.executable)

    def quote(value: str, cmd: bool) -> str:
        # PowerShell puts double quotes only around values with spaces, so cmd.exe would cut C:\R&D\kit at the &.
        if cmd and re.search(r"[&|<>^]", value) and " " not in value:
            value = '"' + value + '"'
        # PowerShell reads the typographic marks ‘ ’ ‚ ‛ as quotes too, and folder names such as ’26년 과제 have them.
        return "'" + re.sub("(['‘’‚‛])", r"\1\1", value) + "'"

    # GUI automation can need Windows variables omitted by a host's stdio allowlist.
    names = ("WINDIR", "ProgramFiles", "ProgramFiles(x86)", "CommonProgramFiles", "CommonProgramFiles(x86)",
             "ProgramData", "ALLUSERSPROFILE", "ComSpec", "OS", "ProgramW6432", "CommonProgramW6432",
             "TMP", "TEMP", "PUBLIC", "COMPUTERNAME", "USERDOMAIN", "SESSIONNAME",
             "NUMBER_OF_PROCESSORS", "PROCESSOR_IDENTIFIER", "PROCESSOR_LEVEL", "PROCESSOR_REVISION")
    environment = {name: os.environ[name] for name in names if sys.platform == "win32" and name in os.environ}
    environment["PYTHONUTF8"] = "1"
    environment.update({name: os.environ[name] for name in ("KOREA_RND_HANCOM_MODULE", "KOREA_RND_HANCOM_TIMEOUT") if os.environ.get(name)})
    if client in {"codex", "claude-code"}:
        # npm's .ps1 shims lose `--` in Windows PowerShell, so -m reaches the client as an option, and the default
        # Restricted policy refuses to run them at all. The .cmd shims do neither.
        name = "codex" if client == "codex" else "claude"
        cmd = sys.platform == "win32" and shutil.which(name + ".cmd") is not None
        name += ".cmd" if cmd else ""
        options = " ".join("--env " + quote(key + "=" + value, cmd) for key, value in environment.items())
        serve = " -- " + " ".join(quote(value, cmd) for value in [command, *args])
        if client == "claude-code":
            return name + " mcp add " + options + " --transport stdio --scope local korea-rnd" + serve
        # Codex waits 60 seconds for a tool and its add command cannot change that; a large form takes longer to convert.
        return (name + " mcp add korea-rnd " + options + serve
                + f"\n# 등록한 뒤 .codex\\config.toml의 [mcp_servers.korea-rnd] 바로 아래에 다음 줄을 넣는다: tool_timeout_sec = {timeout_seconds() + 100:.0f}")
    return json.dumps({"mcpServers": {"korea-rnd": {"command": command, "args": args, "env": environment}}}, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(prog="korea-rnd-mcp", description="Korea R&D Proposal Kit: local MCP server, no model API calls")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="action", required=True)
    serve = sub.add_parser("serve", help="MCP stdio server; stdout is reserved for the protocol")
    serve.add_argument("--workspace", type=Path, required=True)
    sub.add_parser("doctor", help="check installation without starting Hancom or reading credentials")
    config = sub.add_parser("config", help="print client setup; never changes existing settings")
    config.add_argument("--workspace", type=Path, required=True)
    config.add_argument("--client", choices=["codex", "claude-code", "claude-desktop"], required=True)
    audit = sub.add_parser("audit-repetition", help="read a HWPX and list copied wording across same-form tables")
    audit.add_argument("source", type=Path)
    audit.add_argument("--template", type=Path)
    audit.add_argument("--min-chars", type=int, default=25)
    audit.add_argument("--similarity", type=float, default=0.8)
    audit.add_argument("--max-items", type=int, default=15)
    args = parser.parse_args()
    if args.action == "audit-repetition":
        try:
            report = documents.audit_repetition(args.source, args.template, args.min_chars, args.similarity, args.max_items)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            parser.error(str(error))
        documents.print_json(report)
        return
    if args.action == "doctor":
        documents.print_json({"version": __version__, "python": sys.version.split()[0], "guides": len(catalog()), "documents": documents.capabilities(), "model_api": "none"})
        return
    try:
        workspace = Workspace(args.workspace)
    except ValueError as error:
        parser.error(str(error))
    if args.action == "config":
        setup = configuration(workspace.root, args.client)
        if args.client == "claude-desktop":
            documents.print_json(json.loads(setup))
            return
        # A pipe has the code page of Windows. The command must come through exactly or not at all; the note behind it may lose its Korean, the setting it names stays readable.
        command, _, note = setup.partition("\n")
        encoding = sys.stdout.encoding or "utf-8"
        try:
            print(command)
        except UnicodeEncodeError as error:
            parser.error(f"This pipe has the code page {encoding}, which lacks {error.object[error.start]!r}. Run the command in a terminal window without a pipe, or set PYTHONUTF8=1 for it.")
        if note:
            print(note.encode(encoding, "replace").decode(encoding))
    else:
        from .server import create_server
        create_server(workspace.root).run(transport="stdio")


if __name__ == "__main__":
    main()
