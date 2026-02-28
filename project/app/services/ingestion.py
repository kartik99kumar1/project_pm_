"""
Ingestion agents: clone GitHub repos, extract ZIPs, parse snippets, handle single files.
All agents produce a standard manifest with SHA-256 hashes.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlparse

from app.core.logging import get_logger

logger = get_logger(__name__)

# Allowlist of GitHub hosts (prevent SSRF)
_ALLOWED_HOSTS = {"github.com", "gitlab.com", "bitbucket.org"}

MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB per file
MAX_TOTAL_SIZE_BYTES = 200 * 1024 * 1024  # 200 MB total


@dataclass
class FileManifestEntry:
    path: str
    sha256: str
    size_bytes: int


@dataclass
class IngestionResult:
    solution_id: str
    workspace_path: str
    manifest: List[FileManifestEntry] = field(default_factory=list)
    language_hints: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    success: bool = True


def _sha256(filepath: Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _build_manifest(workspace: Path) -> tuple[list[FileManifestEntry], list[str]]:
    manifest: list[FileManifestEntry] = []
    hints: set[str] = set()
    ext_lang = {
        ".py": "python", ".js": "javascript", ".ts": "typescript",
        ".java": "java", ".go": "go", ".rs": "rust", ".rb": "ruby",
        ".cpp": "cpp", ".c": "c", ".cs": "csharp",
    }
    total_size = 0
    for fpath in workspace.rglob("*"):
        if fpath.is_file():
            size = fpath.stat().st_size
            if size > MAX_FILE_SIZE_BYTES:
                continue  # skip oversized files
            total_size += size
            if total_size > MAX_TOTAL_SIZE_BYTES:
                break
            rel = str(fpath.relative_to(workspace))
            manifest.append(FileManifestEntry(
                path=rel, sha256=_sha256(fpath), size_bytes=size
            ))
            ext = fpath.suffix.lower()
            if ext in ext_lang:
                hints.add(ext_lang[ext])
    return manifest, list(hints)


class GitHubCloneAgent:
    """Clones a GitHub repository with SSRF-protection and shallow clone."""

    @staticmethod
    def run(solution_id: str, github_url: str, workspace: Path) -> IngestionResult:
        result = IngestionResult(solution_id=solution_id, workspace_path=str(workspace))
        # Validate URL
        parsed = urlparse(github_url)
        if parsed.hostname not in _ALLOWED_HOSTS:
            result.success = False
            result.errors.append(f"Host '{parsed.hostname}' not in allowlist: {_ALLOWED_HOSTS}")
            return result
        if parsed.scheme not in ("https", "http"):
            result.success = False
            result.errors.append("Only HTTP(S) URLs are allowed")
            return result

        try:
            subprocess.run(
                ["git", "clone", "--depth", "1", github_url, str(workspace)],
                capture_output=True, text=True, timeout=120, check=True,
            )
        except subprocess.CalledProcessError as e:
            result.success = False
            result.errors.append(f"git clone failed: {e.stderr[:500]}")
            return result
        except subprocess.TimeoutExpired:
            result.success = False
            result.errors.append("git clone timed out (120s)")
            return result

        manifest, hints = _build_manifest(workspace)
        result.manifest = manifest
        result.language_hints = hints
        return result


class ZipExtractionAgent:
    """Extracts a ZIP file with zip-slip protection and size validation."""

    @staticmethod
    def run(solution_id: str, zip_path: Path, workspace: Path) -> IngestionResult:
        result = IngestionResult(solution_id=solution_id, workspace_path=str(workspace))

        if not zipfile.is_zipfile(str(zip_path)):
            result.success = False
            result.errors.append("Uploaded file is not a valid ZIP")
            return result

        try:
            with zipfile.ZipFile(str(zip_path), "r") as zf:
                for info in zf.infolist():
                    # Zip-slip prevention
                    target = (workspace / info.filename).resolve()
                    if not str(target).startswith(str(workspace.resolve())):
                        result.success = False
                        result.errors.append(f"Zip-slip attempt detected: {info.filename}")
                        return result
                    if info.file_size > MAX_FILE_SIZE_BYTES:
                        result.errors.append(f"Skipping oversized file: {info.filename}")
                        continue
                zf.extractall(str(workspace))
        except zipfile.BadZipFile:
            result.success = False
            result.errors.append("Corrupt ZIP file")
            return result

        manifest, hints = _build_manifest(workspace)
        result.manifest = manifest
        result.language_hints = hints
        return result


class SnippetParserAgent:
    """Creates a repo layout from a code snippet."""

    @staticmethod
    def run(solution_id: str, workspace: Path, filename: str = "main.py") -> IngestionResult:
        result = IngestionResult(solution_id=solution_id, workspace_path=str(workspace))

        if not (workspace / filename).exists():
            result.success = False
            result.errors.append(f"Snippet file {filename} not found")
            return result

        # Auto-generate README
        readme = workspace / "README.md"
        if not readme.exists():
            readme.write_text(f"# Snippet Solution\n\nAuto-generated from submitted snippet `{filename}`.\n")

        # Infer requirements for Python
        if filename.endswith(".py"):
            _generate_requirements(workspace / filename, workspace)

        manifest, hints = _build_manifest(workspace)
        result.manifest = manifest
        result.language_hints = hints
        return result


class FileHandlerAgent:
    """Handles single-file uploads, organizing under standard layout."""

    @staticmethod
    def run(solution_id: str, workspace: Path) -> IngestionResult:
        result = IngestionResult(solution_id=solution_id, workspace_path=str(workspace))

        files = list(workspace.iterdir())
        if not files:
            result.success = False
            result.errors.append("No files found in workspace")
            return result

        # Generate README
        readme = workspace / "README.md"
        if not readme.exists():
            readme.write_text("# Single File Solution\n\nAuto-generated layout.\n")

        manifest, hints = _build_manifest(workspace)
        result.manifest = manifest
        result.language_hints = hints
        return result


def _generate_requirements(py_file: Path, workspace: Path) -> None:
    """Extract import statements and write a basic requirements.txt."""
    req_path = workspace / "requirements.txt"
    if req_path.exists():
        return
    imports: set[str] = set()
    stdlib = {
        "os", "sys", "re", "json", "math", "datetime", "time", "collections",
        "itertools", "functools", "pathlib", "typing", "io", "hashlib",
        "subprocess", "tempfile", "shutil", "uuid", "logging", "enum",
        "abc", "dataclasses", "copy", "unittest", "textwrap", "string",
    }
    try:
        content = py_file.read_text(errors="ignore")
        for match in re.finditer(r"^(?:from|import)\s+(\w+)", content, re.MULTILINE):
            mod = match.group(1)
            if mod not in stdlib:
                imports.add(mod)
    except Exception:
        pass
    if imports:
        req_path.write_text("\n".join(sorted(imports)) + "\n")


def run_ingestion(
    solution_id: str,
    submission_type: str,
    workspace: Path,
    github_url: str = "",
    snippet_filename: str = "main.py",
) -> IngestionResult:
    """Dispatcher for ingestion agents."""
    workspace.mkdir(parents=True, exist_ok=True)
    if submission_type == "GITHUB_URL":
        url_file = workspace / ".github_url"
        url = github_url or (url_file.read_text().strip() if url_file.exists() else "")
        # Clone into a temp dir then move
        clone_dir = Path(tempfile.mkdtemp(prefix="clone_"))
        result = GitHubCloneAgent.run(solution_id, url, clone_dir)
        if result.success:
            # Move contents into workspace
            for item in clone_dir.iterdir():
                dest = workspace / item.name
                if item.is_dir():
                    shutil.copytree(str(item), str(dest), dirs_exist_ok=True)
                else:
                    shutil.copy2(str(item), str(dest))
            shutil.rmtree(str(clone_dir), ignore_errors=True)
            result.workspace_path = str(workspace)
        return result
    elif submission_type == "ZIP":
        zip_files = list(workspace.glob("*.zip"))
        if not zip_files:
            # Check for any file named 'upload'
            uploads = list(workspace.glob("upload"))
            if uploads:
                zip_files = uploads
        if not zip_files:
            return IngestionResult(solution_id=solution_id, workspace_path=str(workspace), success=False, errors=["No ZIP file found"])
        extract_dir = Path(tempfile.mkdtemp(prefix="extract_"))
        result = ZipExtractionAgent.run(solution_id, zip_files[0], extract_dir)
        if result.success:
            for item in extract_dir.iterdir():
                dest = workspace / item.name
                if item.is_dir():
                    shutil.copytree(str(item), str(dest), dirs_exist_ok=True)
                else:
                    shutil.copy2(str(item), str(dest))
            shutil.rmtree(str(extract_dir), ignore_errors=True)
            result.workspace_path = str(workspace)
        return result
    elif submission_type == "SNIPPET":
        return SnippetParserAgent.run(solution_id, workspace, snippet_filename)
    elif submission_type == "SINGLE_FILE":
        return FileHandlerAgent.run(solution_id, workspace)
    else:
        return IngestionResult(solution_id=solution_id, workspace_path=str(workspace), success=False, errors=[f"Unknown submission type: {submission_type}"])
