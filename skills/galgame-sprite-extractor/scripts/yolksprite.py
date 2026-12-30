#!/usr/bin/env python3
"""YolkSprite. Inventory and copy character art for local agent workflows."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import time

import native
import sources

APP = "YolkSprite"
VERSION = "1.0.0"
ALIASES = json.loads(Path(__file__).with_name("aliases.json").read_text(encoding="utf-8"))
ROOT = re.compile(r"^(?:fg(?:image)?|stand(?:ing)?(?:image)?s?|tachi(?:e)?|sprites?|portraits?|busts?|"
                  r"chara(?:cters?)?|chars?|faces?|live2d|立绘(?:图层)?|人物立绘|立繪|立ち絵|立ち|"
                  r"角色立绘|透明图层与规则|原始素材|gallery-assets|actors?)(?:[_. -]?\d+)?$", re.I)
BLOCK = re.compile(r"^(?:bg(?:m|image)?|backgrounds?|cg|event|evimage|voice|sound|music|se|"
                   r"gui|ui|system|icons?|menus?|背景|音乐|剧情|语音|事件cg|配音|音效|界面素材)(?:[_. -]?\d+)?$", re.I)
FILE_PREFIX = re.compile(r"^(?:fg(?:image)?|stand|tachi|chara|sprite|portrait|bust|立绘|立繪|立ち絵)[_. \-]+", re.I)
EXP = re.compile(r"(?:^|[/_. \-])(?:faces?|expressions?|emotions?|exp\d?|eyes?|mouth|表情|脸|差分|顔)(?=$|[/_. \-\d])", re.I)
RULE_TYPES = set(".json .txt .csv .tsv .xml .ini .yaml .yml .plist .meta .atlas".split())
MODEL_TYPES = set(".stand .moc .moc3 .live2d .mtn .model3 .exp3 .motion3 .physics3 .pose3 .cdi3 .cmo3 .can3 .pbd .skel .spine".split())
MODEL_SUFFIX = re.compile(r"\.(?:model3|cdi3|exp3|physics3|motion3|pose3|userdata3|model)\.json$", re.I)
PARTS = {"body", "faces", "face", "layers", "layer", "expressions", "poses", "outfits",
         "表情", "身体", "服装", "差分", "姿态", "图层", "原始文件", "costumes", "common", "shared"}
OTHER = "_ungrouped"
SHARED = "_shared"


def natural(text):
    return tuple((1, int(x)) if x.isdecimal() and len(x) < 18 else (0, x.casefold())
                 for x in re.split(r"(\d+)", text))


def normal_name(value):
    return ALIASES["names"].get(value, value)


def free_space(path):
    try:
        while not path.exists() and path.parent != path:
            path = path.parent
        return shutil.disk_usage(path).free
    except OSError:
        return None


def classify(rel, source, pairs, linked, force):
    """Recognize likely sprites. Never promote every image in a game by default."""
    path = Path(rel)
    filename, stem, ext = path.name, path.stem, path.suffix.lower()
    dirs = [Path(p).stem if p.lower().endswith((".zip", ".xp3")) else p
            for p in ([source.stem] if source.is_dir() else []) + list(path.parts[:-1])]
    folded = filename.casefold()
    family = re.match(r"^(.+?)-\d+-(?:body|faces|atlas)-\d+\.", filename, re.I)
    atlas = ALIASES["prefixes"].get(family[1].lower()) if family else None
    paired = pairs.get(path.parent, set())
    base = linked.get(path) or next((b for b in sorted(paired, key=lambda x: (-len(x), x))
                                    if stem in (b, b + "_info") or
                                    (ext == ".png" and stem.startswith(b + "_"))), None)
    anchor = next((i for i, part in enumerate(dirs) if ROOT.fullmatch(part)), None)
    if any(BLOCK.fullmatch(p) for p in dirs[int(source.is_dir()):]):
        return None
    if folded == "charlist.csv":
        return SHARED, "rules", SHARED
    is_model = ext in MODEL_TYPES or MODEL_SUFFIX.search(filename)
    if ext in RULE_TYPES:
        if not (base or is_model or folded.endswith("_info.txt") or
                ((force or anchor is not None) and re.search(r"atlas|sprite|stand|layer|pose|face|表情|图层|立绘|\.atlas$", folded))):
            return None
        kind = "rules"
    elif is_model:
        kind = "models"
    else:
        kind = "expressions" if EXP.search(rel) else "images"
    if not (anchor is not None or force or atlas or family or base or is_model or
            FILE_PREFIX.search(filename) or folded.endswith("_info.txt") or
            re.match(r"^(?:st|fg|ch)\d+[_-]", filename, re.I)):
        return None
    if atlas:
        return atlas, kind, family[1]
    if family:
        return family[1], kind, family[1]
    if base or folded.endswith("_info.txt"):
        token = base or stem[:-5]
        candidate = dirs[-1] if dirs and not ROOT.fullmatch(dirs[-1]) and dirs[-1].casefold() not in PARTS else token
        if source.is_dir() and len(dirs) == 1 and not force:
            candidate = token
    else:
        sub = dirs[anchor + 1:] if anchor is not None else (dirs[1:] if source.is_dir() else dirs)
        candidate = next((s for s in sub if not ROOT.fullmatch(s) and s.casefold() not in PARTS), None)
        if not candidate:
            s = FILE_PREFIX.sub("", stem)
            candidate = re.split(r"[-_. 　]", s, 1)[0].strip()
            if not candidate.isdecimal() and "_" not in s:
                candidate = re.sub(r"\d+$", "", candidate)
            if (not candidate or candidate.isdecimal() or candidate.casefold() in PARTS
                    or candidate.lower() in ("idle", "smile", "happy", "angry", "normal", "sad", "base", "main", "default")
                    or ROOT.fullmatch(candidate)):
                candidate = SHARED if any(s.lower() in ("common", "shared") for s in sub) else OTHER
    return normal_name(candidate), kind, candidate


@dataclass
class Group:
    name: str
    aliases: set = field(default_factory=set)
    files: list = field(default_factory=list)
    engine: dict = field(default_factory=dict)
    id: int = 0

    def summary(self):
        kinds = dict(Counter(kind for kind, _ in self.files))
        return dict(id=self.id, name=self.name, aliases=sorted(self.aliases - {self.name}),
                    files=len(self.files), kinds=kinds, bytes=sum(e.size for _, e in self.files),
                    engine_entries=sum(len(x) for x in self.engine.values()),
                    sample=self.files[0][1].rel if self.files else None)


def progress(msg):
    print(msg, file=sys.stderr, flush=True)


def inventory(source, args):
    exe = native.match(source) if source.is_dir() else None
    if args.allow_game and not exe:
        raise ValueError("No supported local Windows game matched. Try ordinary scan without --allow-game.")
    entries, warnings = sources.scan(source)
    pairs = defaultdict(set)
    for e in entries:
        p = Path(e.rel)
        if p.name.lower().endswith("_info.txt"):
            pairs[p.parent].add(p.name[:-9])
    linked = {}
    for e in entries:
        p = Path(e.rel)
        if p.suffix.lower() != ".txt" or p.stem not in pairs.get(p.parent, ()):
            continue
        try:
            data = e.metadata()
            encoding = "utf16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else (
                "utf-16-le" if b"\0" in data[:128] else "utf-8-sig")
            try:
                table = data.decode(encoding)
            except UnicodeDecodeError:
                table = data.decode("cp932")
            for line in table.splitlines():
                cols = line.split("\t")
                if len(cols) > 11 and cols[0] == "0" and cols[11] and not re.search(r'[/\\:]', cols[11]):
                    linked[p.with_name(cols[11] + ".png")] = p.stem
        except Exception as exc:
            warnings.append(f"{e.rel}: failed to read layer names ({exc})")
    groups = {}
    fingerprint = hashlib.sha256()
    for e in sorted(entries, key=lambda x: natural(x.rel)):
        tag = classify(e.rel, source, pairs, linked, args.sprite_root)
        if not tag:
            continue
        name, k, raw = tag
        g = groups.setdefault(name, Group(name))
        g.files.append((k, e))
        g.aliases.add(raw)
        fingerprint.update(json.dumps([name, e.rel, e.size, k, e._stamp]).encode())
    if args.allow_game:
        progress("Reading the local character table…")
        for raw, items in native.probe(exe).items():
            name = normal_name(raw)
            g = groups.setdefault(name, Group(name))
            g.engine[raw] = items
            g.aliases.add(raw)
            fingerprint.update(json.dumps([name, raw, items]).encode())
    ordered = sorted(groups.values(), key=lambda g: (g.name.startswith("_"), natural(g.name)))
    for i, g in enumerate(ordered, 1):
        g.id = i
    return ordered, fingerprint.hexdigest()[:16], exe, warnings


def select(groups, args):
    if args.all:
        chosen = groups
    else:
        wanted = set()
        for value in args.character:
            found = [g for g in groups if value.casefold() in {s.casefold() for s in g.aliases | {g.name}}]
            if not found and value.isdecimal():
                found = [g for g in groups if g.id == int(value)]
            if len(found) != 1:
                raise ValueError("Unknown or ambiguous character. Check the scan result: " + value)
            wanted.add(found[0].id)
        chosen = [g for g in groups if g.id in wanted]
    if not chosen:
        raise ValueError("No matching sprite resources. Check scan warnings.")
    jobs, engine = [], {}
    for g in chosen:
        if g.engine and (args.kind != "all" or args.limit is not None):
            raise ValueError("Engine exports use whole characters. Filter the exported layers separately.")
        files = [(g, k, e) for k, e in g.files if args.kind in ("all", k)]
        jobs.extend(files[:args.limit])
        engine.update(g.engine)
        if not files and not g.engine and not args.all:
            raise ValueError("No matching files in group " + g.name)
    if not jobs and not engine:
        raise ValueError("No resources for the selected kind.")
    return jobs, engine


def emit_report(directory, report):
    report["report"] = str(directory / "report.json")
    with (directory / "report.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def image_header(path):
    signatures = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",),
                  ".jpeg": (b"\xff\xd8\xff",), ".gif": (b"GIF87a", b"GIF89a"),
                  ".bmp": (b"BM",), ".webp": (b"RIFF",)}
    ext = path.suffix.casefold()
    if ext not in signatures:
        return None
    with path.open("rb") as stream:
        head = stream.read(32)
    return (head.startswith(signatures[ext]) and
            (ext != ".webp" or head[8:12] == b"WEBP") and
            (ext != ".png" or head[12:16] == b"IHDR"))


def run(args):
    start = time.monotonic()
    raw = args.source.strip().strip('"')
    if not raw:
        raise ValueError("Supply a game directory or archive.")
    source = Path(raw).expanduser().resolve(strict=True)
    if source.suffix.casefold() == ".exe" and source.is_file():
        source = source.parent
    if source.parent == source:
        raise ValueError("Choose a game folder, not an entire drive.")
    out = Path(args.out).expanduser().resolve() if args.out else source.parent / "YolkSprite-Exports"
    groups, fingerprint, exe, warnings = inventory(source, args)
    free = free_space(out)
    meta = dict(app=APP, version=VERSION, source=str(source), scan_id=fingerprint,
                output_parent=str(out), free_bytes=free, game_exe=str(exe) if exe else None,
                game_started=args.allow_game, warning_count=len(warnings), warnings=warnings[:25])
    if args.cmd == "scan":
        rows = [g.summary() for g in groups]
        return dict(meta, status="scanned" if rows else "empty", groups=rows,
                    files=sum(r["files"] for r in rows), bytes=sum(r["bytes"] for r in rows),
                    engine_entries=sum(r["engine_entries"] for r in rows))
    if args.scan_id and args.scan_id != fingerprint:
        raise ValueError("Inventory has changed. Scan again before selecting.")
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be positive.")
    if out == source or (source.is_dir() and out.is_relative_to(source)):
        raise ValueError("Choose an output parent outside the game directory.")
    jobs, engine = select(groups, args)
    expected = sum(entry.size for _, _, entry in jobs)
    plan = dict(meta, groups=sorted(set(g.name for g, _, _ in jobs) | {normal_name(n) for n in engine}),
                requested_files=len(jobs), known_bytes=expected,
                engine_entries=sum(len(v) for v in engine.values()), kind=args.kind, limit_per_group=args.limit)
    if args.cmd == "plan":
        return dict(plan, status="planned")
    if free is not None and expected > free:
        raise ValueError("Not enough space for the selected files.")
    out.mkdir(parents=True, exist_ok=True)
    directory = out / datetime.now().strftime("YolkSprite-%Y%m%d-%H%M%S-%f")
    directory.mkdir()
    (directory / ".yolksprite-output").touch()
    errors, records = [], []
    def record(path, name, kind, rel):
        size = path.stat().st_size
        header = image_header(path)
        if header is False:
            warnings.append(f"{path.name}: unexpected image header, preserved original bytes")
        records.append(dict(character=name, kind=kind, original=rel, bytes=size,
                            path=path.relative_to(directory).as_posix(), sha256=digest(path), header_ok=header))
    for i, (g, kind, e) in enumerate(jobs, 1):
        if i == 1 or i % 50 == 0 or i == len(jobs):
            progress(f"Copying {i}/{len(jobs)}")
        try:
            safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", g.name)[:72].rstrip(" .")
            path = directory / "raw" / f"{g.id:03}-{safe}" / e.rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.resolve().is_relative_to(directory):
                raise ValueError("Output path escaped its run directory.")
            e.copy_to(path)
            record(path, g.name, kind, e.rel)
        except Exception as exc:
            errors.append(f"{e.rel}: {exc}")
    if engine:
        target = directory / "engine"
        try:
            errors.extend(native.export(exe, engine, target, progress))
            for p in sorted(target.rglob("*")):
                if p.is_file():
                    parts = p.relative_to(target).parts
                    record(p, normal_name(parts[0]) if len(parts) > 1 else SHARED,
                           "images" if p.suffix.lower() == ".png" else "rules", None)
        except Exception as exc:
            errors.append(str(exc))
    plan.update(warning_count=len(warnings), warnings=warnings[:25])
    result = dict(plan, status="partial" if errors and records else "failed" if errors else "complete",
                  headers_checked=sum(r["header_ok"] is not None for r in records),
                  bad_headers=sum(r["header_ok"] is False for r in records),
                  output=str(directory), saved=len(records), saved_bytes=sum(r["bytes"] for r in records),
                  by_character=dict(Counter(r["character"] for r in records)),
                  errors=errors, elapsed_seconds=round(time.monotonic() - start, 3))
    full = dict(result, manifest=records, warnings=warnings)
    emit_report(directory, full)
    return dict(result, report=full["report"], error_count=len(errors), errors=errors[:15])


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version", action="version", version=APP + " " + VERSION)
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd in ("scan", "plan", "extract"):
        q = sub.add_parser(cmd)
        q.add_argument("source")
        q.add_argument("--out", help="Output parent used for estimates and new runs")
        q.add_argument("--allow-game", action="store_true", help="Start a matched, trusted Windows game")
        q.add_argument("--sprite-root", action="store_true", help="Treat input as a dedicated sprite folder")
        if cmd != "scan":
            group = q.add_mutually_exclusive_group(required=True)
            group.add_argument("--character", action="append", help="Exact name, alias or ID. Repeat to select several.")
            group.add_argument("--all", action="store_true")
            q.add_argument("--kind", choices=["all", "images", "expressions", "rules", "models"], default="all")
            q.add_argument("--limit", type=int, help="First N files per selected group")
            q.add_argument("--scan-id", help="Refuse a changed inventory")
    try:
        result = run(p.parse_args())
    except (ValueError, OSError, RuntimeError, OverflowError) as exc:
        result = dict(status="failed", error=str(exc))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return {"failed": 1, "partial": 2}.get(result["status"], 0)


if __name__ == "__main__":
    sys.exit(main())

