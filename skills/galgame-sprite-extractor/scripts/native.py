"""Optional Windows adapter for trusted, locally installed games.

Matching uses file names only. Both probe and export start the game's executable.
The caller must obtain permission before using either operation. No game assets or
installation locations are bundled with this adapter.
"""

from __future__ import annotations

import csv
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

_EXES = (
    "RiddleJoker_CHS.exe", "RiddleJoker.exe", "CafeStella.exe",
    "SenrenBanka.exe", "SabbatOfTheWitch.exe", "limelight_lj.exe",
)
_BOOT = """try { Plugins.link("PackinOne.dll"); } catch(e) {}
try { Scripts.execStorage("startup.tjs"); } catch(e) {}
"""
_END = "::YOLK_END::"


def _link(path: Path) -> bool:
    return bool(getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT) or path.is_symlink()


def match(folder: Path) -> Path | None:
    """Recognize expected installation names only. This is not a trust check."""
    if os.name != "nt":
        return None
    try:
        folder = Path(folder).expanduser().resolve(strict=True)
        data = folder / "data.xp3"
        if data.is_file() and not _link(data):
            for name in _EXES:
                path = folder / name
                if path.is_file() and not _link(path):
                    return path
    except (OSError, RuntimeError):
        pass
    return None


def _game(exe: Path) -> Path:
    path = Path(exe).expanduser().absolute()
    if os.name != "nt":
        raise RuntimeError("读取本地游戏引擎需要 Windows")
    if match(path.parent) != path:
        raise ValueError("游戏版本不匹配或安装目录已改变，请重新扫描")
    return path


def _valid(value: str) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= 110
            and value == value.strip(" .")
            and not re.search(r'[\x00-\x1f<>:"/\\|?*\u2028\u2029]', value)
            and not re.match(r"(?i)^(con|prn|aux|nul|clock\$|conin\$|conout\$|com[1-9¹²³]|lpt[1-9¹²³]) *(?:\.|$)", value))


def _literal(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _run(exe: Path, work: Path, body: str, timeout: int) -> int:
    """Use a private data path and discard the generated startup script afterwards."""
    state = work / "state"
    state.mkdir()
    # Some editions require a short, local startup argument. Resolve DOS aliases.
    temp = Path(tempfile.gettempdir()).resolve()
    if temp.is_relative_to(exe.parent):
        temp = work
    with tempfile.NamedTemporaryFile(dir=temp, prefix="yolk_", suffix=".tjs",
                                     mode="w", encoding="utf-16", delete=False) as f:
        script = Path(f.name)
    try:
        script.write_text(_BOOT + "try {\n" + body + "\n} catch(e) { System.exit(2); }\n",
                          encoding="utf-16")
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        args = [str(_game(exe)), "-startup=" + str(script), "-datapath=" + str(state)]
        env = dict(os.environ, TMP=str(work), TEMP=str(work))
        with subprocess.Popen(args, cwd=exe.parent, env=env, startupinfo=si,
                              stdin=subprocess.DEVNULL) as proc:
            try:
                return proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired as error:
                raise RuntimeError(f"游戏引擎超过 {timeout} 秒未完成操作") from error
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    except OSError as error:
        raise RuntimeError(f"无法启动游戏或写入临时工作区 {work.parent}，请检查权限") from error
    finally:
        script.unlink(missing_ok=True)


def probe(exe: Path) -> dict[str, list[str]]:
    """Start the game to read charlist.csv only. Never request image data here."""
    exe = _game(exe)
    # A few editions cannot save a table into a subdirectory of Windows TEMP.
    parent = Path.home().resolve()
    if parent.is_relative_to(exe.parent):
        raise ValueError("临时工作区不能位于游戏目录中")
    with tempfile.TemporaryDirectory(prefix="YolkRead_", dir=parent) as td:
        work = Path(td).resolve()
        table = work / "charlist.csv"
        body = ('var lines=[]; lines.load("charlist.csv"); lines.save('
                + _literal(table.as_posix()) + '); System.exit(0);')
        if _run(exe, work, body, 60) or not table.is_file() or _link(table):
            raise RuntimeError("引擎未返回人物表，请检查游戏版本及用户目录写入权限")
        if table.stat().st_size > 8 * 1024**2:
            raise RuntimeError("人物表大小异常")
        result: dict[str, list[str]] = {}
        with table.open(encoding="utf-16", newline="") as stream:
            for line in csv.reader(stream):
                if len(line) < 2:
                    continue
                name, entry = (v.strip() for v in line[:2])
                if not name or name.startswith("#") or not entry:
                    continue
                if not _valid(name) or not _valid(entry):
                    raise ValueError("人物表含有无法安全使用的名称或文件入口")
                if entry not in result.setdefault(name, []):
                    result[name].append(entry)
        if not result:
            raise RuntimeError("人物表没有可用的立绘入口")
        return result


def _selection(rows: dict[str, list[str]]) -> list[list[str]]:
    if not rows or not isinstance(rows, dict):
        raise ValueError("请先选择人物")
    selected = []
    seen = {"charlist.csv", "inventory.tsv"}
    for name, entries in rows.items():
        if not _valid(name) or name.casefold() in seen or not isinstance(entries, list) or not entries:
            raise ValueError("人物名无效、重复或未指定立绘入口")
        seen.add(name.casefold())
        if not all(_valid(entry) for entry in entries):
            raise ValueError("立绘入口无效")
        selected.extend([name, entry] for entry in dict.fromkeys(entries))
    return selected


def export(exe: Path, rows: dict[str, list[str]], destination: Path,
           notify: Callable[[str], None]) -> list[str]:
    """Export a selected subset of probe results as PNG layers and UTF-16 rules."""
    exe = _game(exe)
    selected = _selection(rows)
    dest = Path(destination).expanduser()
    if dest.exists() and _link(dest):
        raise ValueError("输出目录不能是链接")
    dest = dest.resolve()
    if dest.is_relative_to(exe.parent):
        raise ValueError("请将输出目录设在游戏目录之外")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise ValueError("请选择全新的空输出目录")
    dest.parent.mkdir(exist_ok=True, parents=True)
    template = Path(__file__).with_name("sprite.tjs").read_text(encoding="utf-8")
    notify(f"正在读取 {len(rows)} 位人物的 {len(selected)} 个立绘入口")
    with tempfile.TemporaryDirectory(prefix="YolkLayers_", dir=dest.parent) as td:
        work = Path(td).resolve()
        stage = work / "layers"
        stage.mkdir()
        for name in rows:
            (stage / name).mkdir()
        errors = work / "errors.txt"
        inventory = stage / "inventory.tsv"
        values = {"__OUT_DIR__": stage.as_posix(), "__CHAR_ROWS__": selected,
                  "__INVENTORY_FILE__": inventory.as_posix(), "__ERR_FILE__": errors.as_posix()}
        body = re.sub("|".join(values), lambda m: _literal(values[m[0]]), template)
        status = _run(exe, work, body, 2400)
        if not inventory.is_file() or _link(inventory) or not errors.is_file() or _link(errors):
            raise RuntimeError("引擎没有返回完整的图层清单，请核对游戏版本和输出位置")
        issues = errors.read_text(encoding="utf-16").splitlines()
        if not issues or issues.pop() != _END:
            raise RuntimeError("引擎读取图层时中断")
        if status and not issues:
            issues.append(f"引擎退出码 {status}")
        if _link(stage) or {item.name for item in stage.iterdir()} != set(rows) | {"inventory.tsv"}:
            raise RuntimeError("引擎返回了预期以外的目录结构")
        count = 0
        for name in rows:
            person = stage / name
            if _link(person) or not person.is_dir():
                raise RuntimeError("人物输出目录异常")
            saved = 0
            for file in person.iterdir():
                if _link(file) or not file.is_file() or file.suffix.lower() not in (".png", ".txt"):
                    raise RuntimeError("图层输出中含有意外文件")
                if file.suffix.lower() == ".png":
                    with file.open("rb") as stream:
                        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                            raise RuntimeError(f"图层不是有效的 PNG 文件 {file.name}")
                    saved += 1
            if not saved:
                issues.append(f"{name} 没有可导出的图层")
            count += saved
            notify(f"{name} 已读取 {saved} 张图层")
        if not count:
            raise RuntimeError("未能读取图层。" + " / ".join(issues[:3]))
        with (stage / "charlist.csv").open("x", encoding="utf-16", newline="") as stream:
            csv.writer(stream).writerows(selected)
        dest.mkdir(exist_ok=True)
        if _link(dest) or any(dest.iterdir()) or dest.resolve() != dest:
            raise RuntimeError("输出目录在读取期间发生了变化")
        for child in stage.iterdir():
            child.rename(dest / child.name)
        return issues

