"""Optional local compositor for tab-separated GALGAME layer tables and rules."""
from __future__ import annotations

import argparse
from itertools import islice
import json
import operator
import os
from pathlib import Path
import re
import stat
import sys

MAX_PIXELS = 32_000_000
MAX_BYTES = 8 * 1024 * 1024


def linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0)
                                     & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def catalog(root):
    if not root.is_dir():
        raise ValueError("Source must be a directory of extracted layers")
    paths = []
    for name, folders, files in os.walk(root, onerror=raise_io_error):
        here = Path(name)
        folders[:] = [f for f in folders if f != ".git" and not linked(here / f)]
        for f in files:
            if f.lower().endswith("_info.txt") and not linked(here / f):
                paths.append(here / f)
    return sorted(paths, key=lambda p: (p.as_posix().casefold(), p.as_posix()))


def raise_io_error(error):
    raise error


def lines(path):
    if linked(path) or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError(f"Unsafe or oversized metadata file {path.name}")
    raw = path.read_bytes()
    encodings = ("utf-16",) if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else (
        ("utf-16-le", "utf-16-be") if b"\0" in raw[:256] else ("utf-8-sig", "cp932"))
    for enc in encodings:
        try:
            text = raw.decode(enc)
            if "\t" in text:
                break
        except UnicodeError:
            continue
    else:
        raise ValueError(f"Expected tab-separated UTF-8, UTF-16 or CP932 in {path.name}")
    for line in text.split("\n"):
        if line and line[0] != "#":
            yield line.rstrip("\r").split("\t") + [""] * 12


def rules(path):
    common, clothes, faces, variables = [], {}, {}, {"eye": 2, "lip": 0}
    target = ""
    for row in lines(path):
        tag, key, mode, value, extra, folder = row[:6]
        tag, mode = tag.lower(), mode.lower()
        if tag == "target":
            target = key
        elif tag == "var":
            variables[key] = int(row[2])
        elif tag == "common" and key:
            common.append(key)
        elif tag == "dress":
            entry = clothes.setdefault(key, {"base": [], "poses": {}})
            if mode == "base" and value:
                entry["base"].append(value)
            elif mode in ("pose", "diff", "diffface"):
                pose = entry["poses"].setdefault(value, {"layers": [], "folder": ""})
                if extra and mode != "diffface":
                    pose["layers"].append(extra)
                if folder:
                    pose["folder"] = folder
            else:
                raise ValueError(f"Unknown dress rule {mode!r}")
        elif tag == "face" and mode == "base" and value:
            parts = re.split(r"(?=[#@])", key, 1)
            faces.setdefault(parts[0], []).append((value, parts[1] if len(parts) > 1 else target, extra))
        elif tag:
            raise ValueError(f"Unsupported rule {tag!r} in {path.name}")
    if not faces or not any(c["poses"] for c in clothes.values()):
        raise ValueError("Missing face or pose rules")
    return common, clothes, faces, variables


def layer_table(info):
    base = info.name[:-9]
    table = info.with_name(base + ".txt")
    nodes = {}
    width = height = 0
    for row in lines(table):
        if row[0] == "" and row[4] and row[5]:
            width, height = int(row[4]), int(row[5])
        elif row[0] in ("0", "2"):
            if not row[9] or row[9] in nodes:
                raise ValueError(f"Missing or duplicate layer ID in {table.name}")
            nodes[row[9]] = row
    if width < 1 or height < 1 or width * height > MAX_PIXELS or not nodes:
        raise ValueError(f"Invalid layer table or oversized canvas {table.name}")
    lookup = {}
    for key, node in nodes.items():
        name = node[1]
        parent = node[10]
        depth = 0
        while parent and parent in nodes:
            depth += 1
            if depth > 128:
                raise ValueError("Layer group cycle or excessive nesting")
            name = nodes[parent][1] + "/" + name
            parent = nodes[parent][10]
        for alias in {name.casefold(), node[1].casefold()}:
            lookup.setdefault(alias, []).append(key)
    return (width, height), nodes, lookup


def applies(target, dress, pose):
    def matches(pattern, value):
        if not pattern:
            return True
        negated = pattern.startswith("!")
        pattern = pattern.removeprefix("!").casefold()
        value = value.casefold()
        ok = value.startswith(pattern[:-1]) if pattern.endswith("*") else value == pattern
        return ok != negated

    match = re.fullmatch(r"(?:#([^@#]+))?(?:@([^@#]+))?", target)
    if match is None:
        raise ValueError(f"Unsupported face target {target!r}")
    return matches(match[1], pose) and matches(match[2], dress)


def enabled(condition, variables):
    """Recognize static numeric comparisons only. No expression interpreter."""
    if not condition:
        return True
    simple = re.fullmatch(r"(lip|eye)([012])", condition)
    if simple:
        return variables[simple[1]] == int(simple[2])
    match = re.fullmatch(r"\s*(?:\(int\)\s*)?(\w+)\s*(==|!=|<=|>=|<|>)\s*(-?\d+)\s*", condition)
    if not match or match[1] not in variables:
        raise ValueError(f"Unsupported condition {condition!r}")
    compare = {"==": operator.eq, "!=": operator.ne, "<=": operator.le, ">=": operator.ge,
               "<": operator.lt, ">": operator.gt}
    return compare[match[2]](variables[match[1]], int(match[3]))


def paint(info, table, wanted, body_count):
    from PIL import Image

    size, nodes, lookup = table
    selected = set()
    visible_face = False
    for i, (name, folder) in enumerate(wanted):
        keys = lookup.get((folder + "/" + name).casefold()) if folder else None
        keys = keys or lookup.get(name.casefold(), [])
        if len(keys) != 1:
            raise ValueError(f"Missing or ambiguous layer {name!r}")
        if nodes[keys[0]][0] == "0":
            selected.add(keys[0])
            if i >= body_count:
                visible_face = True
    if not visible_face:
        raise ValueError("No drawable face layer")
    base, root = info.name[:-9], info.parent
    image = Image.new("RGBA", size)
    for key, row in reversed(nodes.items()):
        if key not in selected:
            continue
        stems = [row[11], f"{base}_{key}", f"{base}_0_{key}"]
        layer = None
        for stem in filter(None, stems):
            if re.search(r'[<>:"/\\|?*\x00-\x1f]', stem) or stem in (".", ".."):
                raise ValueError("Unsafe layer filename")
            p = root / (stem + ".png")
            if p.is_file() and not linked(p) and p.resolve().parent == root:
                layer = p
                break
        if layer is None:
            raise ValueError(f"Missing PNG for layer {key}")
        with Image.open(layer, formats=["PNG"]) as src:
            if src.width * src.height > MAX_PIXELS:
                raise ValueError("Oversized PNG")
            rgba = src.convert("RGBA")
        opacity = int(row[7] or "255")
        if not 0 <= opacity <= 255:
            raise ValueError("Invalid opacity")
        if opacity < 255:
            rgba.putalpha(rgba.getchannel("A").point(lambda a: a * opacity // 255))
        image.alpha_composite(rgba, (int(row[2] or "0"), int(row[3] or "0")))
    if image.getbbox() is None:
        raise ValueError("Empty composition")
    return image


def variants(data, args):
    common, clothes, faces, variables = data
    checked = 0
    for d, dress in clothes.items():
        if args.dress is not None and args.dress != d:
            continue
        for p, pose in dress["poses"].items():
            if args.pose is not None and args.pose != p:
                continue
            for f, parts in faces.items():
                if args.face is not None and args.face != f:
                    continue
                checked += 1
                if checked > 100_000:
                    raise ValueError("Too many combinations. Narrow the selection.")
                body = common + dress["base"] + pose["layers"]
                layers = []
                for name in body:
                    layer, _, cond = name.partition("$")
                    if enabled(cond, variables):
                        layers.append((layer, ""))
                body_count = len(layers)
                for name, target, test in parts:
                    if applies(target, d, p) and enabled(test, variables):
                        layer, _, cond = name.partition("$")
                        if enabled(cond, variables):
                            layers.append((layer, pose["folder"]))
                if len(layers) == body_count:
                    continue
                yield d, p, f, layers, body_count


def render(args, info, result):
    if args.limit < 1:
        raise ValueError("--limit must be positive")
    dest = args.out.expanduser().resolve()
    data = rules(info)
    table = layer_table(info)
    files, errors = result["files"], result["errors"]
    jobs = islice(variants(data, args), args.limit)
    for index, (dress, pose, face, wanted, body_count) in enumerate(jobs, 1):
        label = "_".join((dress, pose, face))
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", label)[:90]
        path = dest / f"sprite_{args.base:03d}_{index:04d}_{safe}.png"
        try:
            image = paint(info, table, wanted, body_count)
            dest.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as f:
                try:
                    image.save(f, "PNG")
                except Exception:
                    f.close()
                    path.unlink(missing_ok=True)
                    raise
            files.append(dict(path=str(path), dress=dress, pose=pose, face=face))
        except (ValueError, OSError) as exc:
            errors.append(f"{label} - {exc}")
    if not files and not errors:
        errors.append("No matching dress, pose and face with active layers")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="op", required=True)
    sub.add_parser("list").add_argument("source", type=Path)
    build = sub.add_parser("render")
    build.add_argument("source", type=Path)
    build.add_argument("--base", type=int, required=True)
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--limit", type=int, default=1)
    for flag in ("dress", "pose", "face"):
        build.add_argument("--" + flag)
    args = parser.parse_args()
    result = {"errors": []}
    try:
        root = args.source.expanduser().resolve()
        paths = catalog(root)
        if args.op == "list":
            result["bases"] = []
            for i, info in enumerate(paths, 1):
                try:
                    _, clothes, faces, _ = rules(info)
                    layer_table(info)
                    dresses = [dict(name=k, poses=list(v["poses"])) for k, v in clothes.items()]
                    result["bases"].append(dict(id=i, base=info.name[:-9], folder=str(info.parent.relative_to(root)),
                                                dresses=dresses, faces=list(faces)))
                except (ValueError, OSError) as exc:
                    result["errors"].append(f"{info.relative_to(root)} - {exc}")
            if not paths:
                result["errors"].append("No *_info.txt rules found")
        else:
            result["files"] = []
            if not 1 <= args.base <= len(paths):
                raise ValueError("Unknown --base ID. Run list again.")
            render(args, paths[args.base - 1], result)
    except ImportError:
        result["errors"].append("Pillow is required for render. Install it with python -m pip install Pillow")
    except Exception as exc:
        result["errors"].append(str(exc))
    if "files" in result:
        result["count"] = len(result["files"])
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
