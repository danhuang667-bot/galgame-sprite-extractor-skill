"""Read loose sprite assets, ordinary ZIPs and unprotected, standard XP3s.

No game or embedded code is run. Paths in an archive remain under its filename.
The caller chooses the output directory and creates the destination parents.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import struct
from typing import BinaryIO, Iterator
import unicodedata
import zipfile
import zlib


_SUFFIXES = frozenset("""
    .png .jpg .jpeg .bmp .webp .gif .tga .tif .tiff .avif .jxl .dds .qoi .ktx
    .ktx2 .heic .svg .psd .psb .ora .kra .clip .ase .aseprite .tlg .tlg5
    .tlg6 .eri .pbd .pimg .uipsb .stand .atlas .skel .spine .plist .json
    .xml .yaml .yml .csv .tsv .txt .ini .meta .moc .moc3 .live2d .mtn
    .model3 .exp3 .motion3 .physics3 .pose3 .cdi3 .cmo3 .can3 .pngs
""".split())
_SKIP = {'.git', '.svn', '.hg', '.venv', '__pycache__', 'node_modules',
         '.yolksprite-output', '.yolk-output', '$recycle.bin', 'system volume information'}
_MARKERS = {'.yolksprite-output', '.yolk-output'}
_BLOCK = 1 << 20
_INDEX_LIMIT = 128 << 20
_MAGIC = b'XP3\r\n \n\x1a\x8bg\x01'
_INVALID = re.compile(r'[\x00-\x1f<>:"|?*]')
_RESERVED = {'CON', 'AUX', 'PRN', 'NUL', 'CONIN$', 'CONOUT$', 'CLOCK$'} | {
    kind + digit for kind in ('COM', 'LPT') for digit in '0123456789¹²³'
}


def _safe(name: str) -> str:
    name = name.replace('\\', '/')
    if PureWindowsPath(name).anchor:
        raise ValueError('absolute or drive-qualified path')
    for part in name.split('/'):
        if (not part or part.endswith((' ', '.')) or _INVALID.search(part)
                or part.split('.', 1)[0].rstrip().upper() in _RESERVED):
            raise ValueError('unsafe path component')
    return name


def _link(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400))


def _stamp(path: Path) -> tuple[int, ...]:
    info = path.lstat()
    if _link(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError('source is not a regular file')
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _read(f: BinaryIO, size: int) -> bytes:
    data = f.read(size)
    if len(data) != size:
        raise ValueError('unexpected end of file')
    return data


def _chunks(data: bytes) -> Iterator[tuple[bytes, bytes]]:
    pos = 0
    while pos < len(data):
        if len(data) - pos < 12:
            raise ValueError('truncated XP3 chunk')
        tag, size = struct.unpack_from('<4sQ', data, pos)
        pos += 12
        if size > len(data) - pos:
            raise ValueError('invalid XP3 chunk length')
        yield tag, data[pos:pos + size]
        pos += size


@dataclass(frozen=True)
class _XP3:
    segments: tuple[tuple[int, int, int, int], ...]
    checksum: int | None

    def blocks(self, src: BinaryIO) -> Iterator[bytes]:
        checksum = 1
        for flag, offset, remaining, packed in self.segments:
            src.seek(offset)
            dec = zlib.decompressobj() if flag else None
            while packed:
                raw = _read(src, min(packed, _BLOCK))
                packed -= len(raw)
                while raw:
                    data = dec.decompress(raw, min(_BLOCK, remaining + 1)) if dec else raw
                    raw = dec.unconsumed_tail if dec else b''
                    remaining -= len(data)
                    if remaining < 0 or (dec and dec.unused_data):
                        raise ValueError('invalid XP3 segment data')
                    checksum = zlib.adler32(data, checksum)
                    yield data
            if remaining or (dec and not dec.eof):
                raise ValueError('truncated XP3 segment')
        if self.checksum is not None and checksum != self.checksum:
            raise ValueError('XP3 checksum mismatch')


def _xp3(path: Path, length: int) -> Iterator[tuple[str, int, _XP3]]:
    with path.open('rb') as src:
        if _read(src, len(_MAGIC)) != _MAGIC:
            raise ValueError('not a standard XP3 file')
        remaining = _INDEX_LIMIT
        seen = set()
        while True:
            offset = int.from_bytes(_read(src, 8), 'little')
            if offset in seen or len(seen) > 4096 or not 19 <= offset <= length - 9:
                raise ValueError('invalid XP3 directory offset')
            seen.add(offset)
            src.seek(offset)
            mode, packed = struct.unpack('<BQ', _read(src, 9))
            if mode & ~0x81 or packed > _INDEX_LIMIT:
                raise ValueError('unsupported XP3 directory format')
            size = int.from_bytes(_read(src, 8), 'little') if mode & 1 else packed
            remaining -= size
            if remaining < 0:
                raise ValueError('XP3 directory exceeds 128 MiB')
            data = _read(src, packed)
            if mode & 1:
                dec = zlib.decompressobj()
                data = dec.decompress(data, size + 1)
                if len(data) != size or not dec.eof or dec.unused_data:
                    raise ValueError('invalid XP3 directory data')
            for tag, payload in _chunks(data):
                if tag.startswith(b'Hxv'):
                    raise ValueError('protected or nonstandard XP3 directory skipped')
                if tag != b'File':
                    continue
                chunks = dict(_chunks(payload))
                if not {b'info', b'segm'} <= chunks.keys():
                    raise ValueError('missing XP3 descriptor')
                info = chunks[b'info']
                flags, original, stored, n = struct.unpack_from('<IQQH', info)
                if flags:
                    raise ValueError('protected or nonstandard XP3 entry skipped')
                if not n or len(info) != 22 + 2 * n:
                    raise ValueError('invalid XP3 filename')
                name = info[22:].decode('utf-16-le')
                parts = tuple(struct.iter_unpack('<IQQQ', chunks[b'segm']))
                if sum(s[2] for s in parts) != original or sum(s[3] for s in parts) != stored:
                    raise ValueError('XP3 segment lengths disagree')
                for flag, start, decoded, encoded in parts:
                    if flag not in (0, 1) or start + encoded > length or (not flag and decoded != encoded):
                        raise ValueError('invalid XP3 segment')
                checksum = struct.unpack('<I', chunks[b'adlr'])[0] if b'adlr' in chunks else None
                yield name, original, _XP3(parts, checksum)
            if not mode & 128:
                break


@dataclass(frozen=True)
class Entry:
    rel: str
    size: int
    _path: Path = field(repr=False)
    _stamp: tuple[int, ...] = field(repr=False)
    _item: zipfile.ZipInfo | _XP3 | None = field(repr=False, default=None)

    def _blocks(self) -> Iterator[bytes]:
        with self._path.open('rb') as src:
            if isinstance(self._item, _XP3):
                yield from self._item.blocks(src)
            elif isinstance(self._item, zipfile.ZipInfo):
                with zipfile.ZipFile(src) as archive, archive.open(self._item) as stream:
                    while data := stream.read(_BLOCK):
                        yield data
            else:
                while data := src.read(_BLOCK):
                    yield data

    def metadata(self, limit: int = 4 << 20) -> bytes:
        """Read a small coordinate or rule table without extracting the archive."""
        if self.size > limit:
            raise ValueError('metadata exceeds size limit')
        data = bytearray()
        for block in self._blocks():
            data.extend(block)
            if len(data) > limit:
                raise ValueError('metadata exceeds size limit')
        if len(data) != self.size:
            raise ValueError('metadata length mismatch')
        return bytes(data)

    def copy_to(self, dst: Path) -> None:
        """Write exactly one new file. Never overwrite an existing file."""
        dst = Path(dst)
        if _stamp(self._path) != self._stamp:
            raise ValueError('source changed since scan')
        if _link(dst.parent.lstat()):
            raise ValueError('destination parent is a link')
        output = dst.open('xb')
        try:
            with output:
                written = 0
                for block in self._blocks():
                    written += len(block)
                    if written > self.size or output.write(block) != len(block):
                        raise OSError('invalid output size or short write')
                if written != self.size or _stamp(self._path) != self._stamp:
                    raise ValueError('source length or modification time changed')
        except BaseException:
            dst.unlink(missing_ok=True)
            raise


def _zip(path: Path, warnings: list[str]) -> Iterator[tuple[str, int, zipfile.ZipInfo]]:
    with zipfile.ZipFile(path) as archive:
        for item in archive.infolist():
            if item.is_dir():
                continue
            kind = stat.S_IFMT(item.external_attr >> 16)
            if item.flag_bits & 0x41:
                warnings.append(f'{path.name}/{item.filename}: encrypted ZIP entry skipped')
            elif kind not in (0, stat.S_IFREG) or item.external_attr & 0x400:
                warnings.append(f'{path.name}/{item.filename}: link or special file skipped')
            else:
                yield item.orig_filename, item.file_size, item


def _files(root: Path, warnings: list[str]) -> Iterator[tuple[Path, str]]:
    info = root.lstat()
    if _link(info):
        warnings.append(f'{root}: link skipped')
        return
    if stat.S_ISREG(info.st_mode):
        yield root, root.name
        return
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError('source must be a file or directory')
    for parent, dirs, files in os.walk(root, onerror=lambda e: warnings.append(str(e))):
        folder = Path(parent)
        if any(name.casefold() in _MARKERS for name in files + dirs):
            dirs.clear()
            continue
        valid = []
        for name in sorted(dirs, key=str.casefold):
            if name.casefold() in _SKIP:
                continue
            try:
                if _link((folder / name).lstat()):
                    warnings.append(f'{folder / name}: link skipped')
                else:
                    valid.append(name)
            except OSError as exc:
                warnings.append(str(exc))
        dirs[:] = valid
        for name in sorted(files, key=str.casefold):
            path = folder / name
            yield path, path.relative_to(root).as_posix()


def scan(source: Path) -> tuple[list[Entry], list[str]]:
    """Return readable sprite candidates and non-fatal scan warnings."""
    root = Path(source).expanduser().absolute()
    if not _link(root.lstat()):
        root = root.resolve(strict=True)
    entries: list[Entry] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for path, rel in _files(root, warnings):
        suffix = path.suffix.casefold()
        if suffix in {'.rpa', '.pak', '.pck', '.arc', '.cpk', '.rar', '.7z', '.assets', '.unity3d'}:
            warnings.append(f'{rel}: archive format not supported')
            continue
        if suffix not in _SUFFIXES and suffix not in {'.zip', '.xp3'}:
            continue
        try:
            if '\\' in rel:
                raise ValueError('literal backslash in filesystem name')
            _safe(rel)
            stamp = _stamp(path)
            if suffix == '.zip':
                items = _zip(path, warnings)
            elif suffix == '.xp3':
                items = _xp3(path, stamp[2])
            else:
                items = [(rel, stamp[2], None)]
            # Don't expose a partial archive if a later XP3 record is protected.
            candidates = []
            ignored = set()
            for name, size, item in items:
                try:
                    name = _safe(name)
                except ValueError as exc:
                    warnings.append(f'{rel}/{name}: {exc}')
                    continue
                parts = name.casefold().split('/')
                if parts[-1] in _MARKERS:
                    ignored.add('/'.join(parts[:-1]))
                if Path(name).suffix.casefold() in _SUFFIXES and not _SKIP.intersection(parts[:-1]):
                    candidates.append((name,size,item))
            for name,size,item in candidates:
                if ignored and any(prefix.as_posix().casefold() in ignored for prefix in Path(name).parents):
                    continue
                if '' in ignored:
                    continue
                relative = f'{rel}/{name}' if item is not None else rel
                key = unicodedata.normalize('NFC', relative).casefold()
                if key in seen:
                    warnings.append(f'{relative}: duplicate path skipped')
                    continue
                seen.add(key)
                entries.append(Entry(relative,size,path,stamp,item))
        except (OSError, ValueError, zipfile.BadZipFile, zlib.error, struct.error, NotImplementedError) as exc:
            warnings.append(f'{rel}: {exc}')
    return entries, warnings
