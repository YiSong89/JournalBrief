"""Build the versioned JournalBrief ZIP from the current source files."""

from pathlib import Path
from stat import S_IFREG
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from settings import APP_NAME, PROJECT_ROOT, VERSION


RELEASE_FILES = (
    ".env.example",
    ".gitignore",
    "README.md",
    "assets/favicon.ico",
    "assets/journalbrief-icon-256.png",
    "assets/journalbrief-icon.png",
    "assets/journalbrief-icon.svg",
    "assets/journalbrief-logo-dark.svg",
    "assets/journalbrief-logo.svg",
    "build_dist.py",
    "config.example.toml",
    "docs/configuration.md",
    "docs/hku-api-setup.html",
    "docs/install-macos-linux.md",
    "docs/install-windows.md",
    "docs/scheduling.md",
    "journalbrief.py",
    "paper_access.py",
    "requirements-dev.txt",
    "requirements.txt",
    "run.bat",
    "run.sh",
    "settings.py",
    "setup.bat",
    "setup.sh",
    "summarizer.py",
    "tests/conftest.py",
)


def build_distribution() -> Path:
    """Package source, templates, and tests with consistent ZIP metadata."""
    files = list(RELEASE_FILES)
    files.extend(path.relative_to(PROJECT_ROOT).as_posix()
                 for path in (PROJECT_ROOT / "tests").glob("test_*.py"))
    dist = PROJECT_ROOT / "dist"
    dist.mkdir(exist_ok=True)
    output = dist / f"{APP_NAME}-{VERSION}.zip"

    with TemporaryDirectory(dir=dist) as temp_dir:
        temporary_zip = Path(temp_dir) / output.name
        with ZipFile(temporary_zip, "w") as archive:
            for relative in sorted(files):
                path = PROJECT_ROOT / relative
                if path.is_symlink():
                    raise ValueError(f"Release file must be a regular file: {relative}")
                member = ZipInfo(f"{APP_NAME}/{relative}")
                member.create_system = 3
                permissions = 0o755 if path.suffix == ".sh" else 0o644
                member.external_attr = (S_IFREG | permissions) << 16
                archive.writestr(member, path.read_bytes(), compress_type=ZIP_DEFLATED)
        temporary_zip.replace(output)

    return output


if __name__ == "__main__":
    print(build_distribution())
