"""Create the versioned release directory releases/GSTFlow-v1.0.0 and GSTFlow-v1.0.0.zip."""

from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parent.parent
VERSION = "1.0.0"
RELEASE_NAME = f"GSTFlow-v{VERSION}"


def _ignore_patterns(directory: str, entries: list[str]) -> set[str]:
    ignored = {"__pycache__", ".pytest_cache", "venv", ".env", "gstflow.db"}
    return {e for e in entries if e in ignored or e.endswith(".pyc") or e.endswith(".db")}


def build_release() -> tuple[Path, Path]:
    releases_root = ROOT / "releases"
    release_dir = releases_root / RELEASE_NAME
    if release_dir.exists():
        shutil.rmtree(release_dir)
    release_dir.mkdir(parents=True, exist_ok=True)

    source_dir = release_dir / "source"
    source_dir.mkdir(parents=True, exist_ok=True)

    # Copy installable source code
    for folder in ("app", "scripts", "tests"):
        shutil.copytree(ROOT / folder, source_dir / folder, ignore=_ignore_patterns)

    # Ensure empty storage directories exist in source/
    for sub in ("uploads", "generated", "watched"):
        (source_dir / "storage" / sub).mkdir(parents=True, exist_ok=True)
        (source_dir / "storage" / sub / ".gitkeep").write_text("", encoding="utf-8")

    root_files = [
        "requirements.txt",
        ".env.example",
        ".gitignore",
        ".dockerignore",
        "install.bat",
        "run.bat",
        "Dockerfile",
        "docker-compose.yml",
        "docker-entrypoint.sh",
        "README.md",
        "CHANGELOG.md",
        "LICENSE",
    ]
    for fname in root_files:
        src = ROOT / fname
        if src.exists():
            shutil.copy2(src, source_dir / fname)

    # Copy top-level release docs & requirements per Section 19 layout
    for fname in ("README.md", "CHANGELOG.md", "requirements.txt"):
        shutil.copy2(ROOT / fname, release_dir / fname)

    # Copy sample_data and reports
    shutil.copytree(ROOT / "sample_data", release_dir / "sample_data", ignore=_ignore_patterns)
    shutil.copytree(ROOT / "reports", release_dir / "reports", ignore=_ignore_patterns)

    # Also include sample_data and reports inside source/ so extracting source/ alone has everything pre-generated
    shutil.copytree(ROOT / "sample_data", source_dir / "sample_data", ignore=_ignore_patterns)
    shutil.copytree(ROOT / "reports", source_dir / "reports", ignore=_ignore_patterns)

    # Create ZIP
    zip_path = releases_root / f"{RELEASE_NAME}.zip"
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(release_dir.rglob("*")):
            if file_path.is_file():
                arcname = file_path.relative_to(releases_root)
                zf.write(file_path, arcname)

    return release_dir, zip_path


if __name__ == "__main__":
    r_dir, z_path = build_release()
    print(f"Release folder: {r_dir}")
    print(f"Release ZIP: {z_path} ({z_path.stat().st_size / (1024 * 1024):.2f} MB)")
