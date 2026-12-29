"""Package a relocatable CPython runtime from an installed arm64 standalone build.

The interpreter includes SQLite, OpenSSL, zlib, ctypes and audioop statically.
There is no dependency on the macOS command line tools at runtime.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

SKIP = {
    "__pycache__", "site-packages", "site.py", "_sitebuiltins.py",
    "idlelib", "ensurepip", "tkinter", "turtle.py", "turtledemo",
    "venv", "distutils", "lib2to3", "pydoc_data", "test", "tests",
    "unittest", "__phello__", "__hello__.py", "lib-dynload",
    "dbm", "crypt.py", "winreg", "msilib", "antigravity.py",
}


def standalone():
    base = Path.home() / ".local/share/uv/python"
    source = Path(os.environ.get("ORYN_RUNTIME_SOURCE", base / "cpython-3.11-macos-aarch64-none"))
    if not source.is_dir():
        source = base / "cpython-3.11.18-macos-aarch64-none"
    return source.resolve(strict=True)


def checked_binary(binary):
    arch = subprocess.check_output(["lipo", "-archs", binary], text=True).strip()
    libs = subprocess.check_output(["otool", "-L", binary], text=True).splitlines()[1:]
    if arch != "arm64" or not libs or any(not line.strip().startswith(("/usr/lib/", "/System/Library/")) for line in libs):
        raise RuntimeError("请使用仅链接 macOS 系统库的独立 arm64 解释器")
    subprocess.run(["codesign", "--force", "--sign", "-", "--timestamp=none", binary], check=True)
    subprocess.run(["codesign", "--verify", "--strict", "--all-architectures", binary], check=True)


def archive(lib, out):
    """Use a relocatable source zip. No user modules, tests, build paths or writable cache."""
    with zipfile.ZipFile(out, "x") as bundle:
        for folder, dirs, files in os.walk(lib):
            dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("config-"))
            for name in sorted(files):
                if not name.endswith(".py") or name in SKIP or name.startswith("_sysconfigdata"):
                    continue
                source = Path(folder) / name
                if source.is_symlink():
                    raise RuntimeError("运行时存在意外链接")
                entry = zipfile.ZipInfo(str(source.relative_to(lib)))
                entry.external_attr = 0o100644 << 16
                bundle.writestr(entry, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
        return len(bundle.filelist)


def package(contents):
    if (contents != contents.resolve() or contents.name != "Contents"
            or contents.parent.suffix != ".app" or not (contents / "Resources").is_dir()
            or (contents / "Resources").is_symlink() or str(contents).startswith("/Applications/")):
        raise ValueError("请传入隔离候选应用的 Contents 绝对路径")
    source = standalone()
    lib = source / "lib/python3.11"
    root = contents / "Resources/Python"
    root.mkdir()
    (root / "bin").mkdir()
    binary = root / "bin/python3.11"
    shutil.copyfile(source / "bin/python3.11", binary)
    binary.chmod(0o755)
    checked_binary(binary)
    # Keep both CPython discovery landmarks inside the bundle, even after moving it.
    native = root / "lib/python3.11/lib-dynload"
    native.mkdir(parents=True)
    (native / "README.txt").write_text("Oryn uses built-in native modules only.\n")
    modules = archive(lib, root / "lib/python311.zip")
    shutil.copyfile(lib / "LICENSE.txt", root / "LICENSE.txt")
    (root / "NOTICE.txt").write_text(
        "CPython 3.11 for macOS arm64, python-build-standalone, build " +
        (source / "BUILD").read_text().strip() +
        ".\nOryn packages a subset of the standard library without installer, third-party "
        "packages, Tk, or tests. The executable was locally code-signed.\n")
    with tempfile.TemporaryDirectory(dir=contents.parent.parent) as work:
        result = subprocess.check_output(
            [binary, "-ISBu", "-c", PROBE, root, contents / "Resources"], text=True,
            cwd=work, env={"HOME":work, "TMPDIR":work, "PATH":"/usr/bin:/bin",
                           "CFFIXED_USER_HOME":work, "SSL_CERT_FILE":"/etc/ssl/cert.pem"})
    print("PASS embedded Python", result.strip(), "modules", modules,
          "bytes", sum(p.stat().st_size for p in root.rglob("*") if p.is_file()))


PROBE = """
import json, sys, ssl, urllib.request, sqlite3, ctypes, audioop, wave, zlib, uuid
from pathlib import Path
root = Path(sys.argv[1])
assert sys.version_info[:2] == (3,11) and sys.flags.isolated and sys.flags.no_site
assert Path(sys.prefix) == root and Path(sys.exec_prefix) == root
assert all(root in Path(p).parents for p in sys.path), sys.path
assert all(name in sys.builtin_module_names for name in ('_sqlite3','_ssl','_ctypes','audioop','zlib'))
with sqlite3.connect(':memory:') as db:
    assert db.execute('SELECT 6*7').fetchone() == (42,)
ctx = ssl.create_default_context()
roots = ctx.cert_store_stats()['x509_ca']
assert roots and ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED
sys.path.insert(0,sys.argv[2])
import importlib
modules=sorted(p.stem for p in Path(sys.argv[2]).glob("*.py"))
for name in modules:
    m=importlib.import_module(name)
    assert Path(m.__file__).parent==Path(sys.argv[2])
assert "production" in modules
print(json.dumps(dict(executor=modules,python=sys.version.split()[0],ssl=ssl.OPENSSL_VERSION,roots=roots,sqlite=sqlite3.sqlite_version)))
"""

if __name__ == "__main__":
    package(Path(sys.argv[1]))
