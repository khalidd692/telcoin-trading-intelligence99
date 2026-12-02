"""Read-only local duplicate finder for Linux."""
import argparse
from collections import defaultdict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat


DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
CHUNK_SIZE = 1024 * 1024


@contextmanager
def open_directory(path, *, dir_fd=None):
    """Open path components relative to pinned directories, without following symlinks."""
    if dir_fd is None:
        absolute = Path(os.path.abspath(path))
        fd = os.open(absolute.anchor, DIRECTORY)
        parts = absolute.parts[1:]
    else:
        fd = os.dup(dir_fd)
        parts = path.parts
    try:
        for part in parts:
            next_fd = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        yield fd
    finally:
        os.close(fd)


def version(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def file_digest(root_fd, relative, expected):
    with open_directory(relative.parent, dir_fd=root_fd) as fd:
        file_fd = os.open(relative.name, os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
        try:
            pinned = os.fstat(file_fd)
            if not stat.S_ISREG(pinned.st_mode) or version(pinned) != expected:
                raise OSError("file changed before hashing")
            sha256 = hashlib.sha256()
            with open(f"/proc/self/fd/{file_fd}", "rb") as stream:
                while chunk := stream.read(CHUNK_SIZE):
                    sha256.update(chunk)
                after = os.fstat(stream.fileno())
            named = os.stat(relative.name, dir_fd=fd, follow_symlinks=False)
            if version(after) != expected or version(named) != expected:
                raise OSError("file changed during hashing")
            return sha256.hexdigest()
        finally:
            os.close(file_fd)


def scan(root):
    root = Path(os.path.abspath(root))
    sizes = defaultdict(list)
    errors = []

    def report_error(path, error):
        errors.append({"path": str(path), "error": error.strerror or str(error)})

    with open_directory(root) as root_fd:
        def walk_error(exc):
            report_error(exc.filename or ".", exc)

        for folder, dirs, names, fd in os.fwalk(
            ".", dir_fd=root_fd, follow_symlinks=False, onerror=walk_error,
        ):
            dirs.sort()
            for name in sorted(names):
                path = Path(folder) / name
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except OSError as exc:
                    report_error(path, exc)
                    continue
                if stat.S_ISREG(info.st_mode):
                    sizes[info.st_size].append((path, version(info)))

        groups = []
        for size, entries in sorted(sizes.items()):
            if len(entries) < 2:
                continue
            hashes = defaultdict(list)
            for path, expected in entries:
                try:
                    digest = file_digest(root_fd, path, expected)
                except OSError as exc:
                    report_error(path, exc)
                    continue
                hashes[digest].append(str(path))
            for digest, paths in sorted(hashes.items()):
                if len(paths) > 1:
                    groups.append({"size": size, "sha256": digest, "paths": sorted(paths)})
    return {"groups": groups, "errors": errors}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Find regular files with duplicate contents. Read-only.")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    try:
        report = scan(args.directory)
    except OSError as exc:
        report = {"groups": [], "errors": [{"path": str(args.directory), "error": exc.strerror or str(exc)}]}
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
