# YolkSprite 🥚 GALGAME Sprite Extractor Skill

**Galgame 立绘提取工具和 AI Agent Skill** · Scan visual novel character sprites, choose characters, and extract original layers, expression sheets and assembly rules locally.

[中文说明](README.zh-CN.md) · [Skill instructions](skills/galgame-sprite-extractor/SKILL.md) · [CLI reference](skills/galgame-sprite-extractor/references/cli.md)

YolkSprite is for people recovering character art from their own projects or authorized local assets. The first chat reply includes a short tutorial. Give the agent a folder or path, review its inventory, then choose characters and a destination. The agent reports actual files, disk use and any problems.

> 🥚 欢迎使用「蛋黄 GALGAME 立绘提取 Skill」！  
> 把游戏文件夹拖进来，我先列出角色和素材数量。你可以直接说「只提小爱的表情，先来两份」。

## Install into an agent

If your agent can read GitHub repositories and work with local files, send it this request.

> Help me install YolkSprite from https://github.com/danhuang667-bot/galgame-sprite-extractor-skill . Review the skill and its scripts, then install the complete `skills/galgame-sprite-extractor` folder. Keep any existing installation intact and show me how to start.

For a manual install, [download the project ZIP](https://github.com/danhuang667-bot/galgame-sprite-extractor-skill/archive/refs/heads/main.zip) and extract it first.

The installable skill is **`skills/galgame-sprite-extractor/`**. Copy this entire directory, including scripts and references. The agent needs local filesystem access and a Python 3.10+ runtime. No Python packages are required for scanning or copying. No account, keys or network connection are needed by the extractor.

From the repository root, the following command installs the skill in the local Codex skills directory. It refuses to replace an existing installation.

```sh
python -X utf8 install.py
```

For other skill-aware hosts, specify their skills directory with `python -X utf8 install.py --skills-dir "PATH"`. In Codex, open a new session and invoke `$galgame-sprite-extractor`. Hosts that load instructions manually can use the following prompt from the project root.

> Read skills/galgame-sprite-extractor/SKILL.md and follow it to help me extract visual novel character sprites. Start with the short tutorial and scan before copying any files.

A plain chatbot without file and shell access can explain the CLI but cannot extract local files. An installation alone cannot send an unsolicited message. Welcome text appears when the agent first uses the skill.

## Try the CLI

```sh
python skills/galgame-sprite-extractor/scripts/yolksprite.py scan "./Game"
python skills/galgame-sprite-extractor/scripts/yolksprite.py plan "./Game" --character Alice --limit 2
python skills/galgame-sprite-extractor/scripts/yolksprite.py extract "./Game" --character Alice --limit 2 --out "./Export"
```

Replace the example names with values from your own scan. Repeat `--character` or use `--all`. Each run writes a fresh directory with the original bytes, a UTF-8 `report.json` and per-file SHA-256 digests. Per-group limits follow natural path order. File counts and image header checks cannot establish the number of complete visual variants.

## What can it read?

| Input | Behavior |
| --- | --- |
| Loose files, ordinary ZIP, standard unprotected KiriKiri XP3 | Offline discovery by directory, filename and companion tables. Archive paths are checked before copying. |
| Known folders of sprites with opaque names | Use `--sprite-root` on that folder only. |
| Windows game adapter | Optional character table lookup and PNG layer recovery for selected editions of Riddle Joker, Café Stella, Senren Banka, Sabbat of the Witch and Limelight Lemonade Jam. Requires a matching executable, `data.xp3` and explicit permission to run the trusted game. Experimental, version dependent. |
| Matching PNG layers, coordinate tables and `*_info.txt` | Inspect dress, pose and face labels. Optional static composition uses Pillow. Render one preview first. |
| Encrypted or nonstandard archives, RPA, PAK, PCK, ARC | No general decoder. Use an authorized unpacked source. |

The tool does not download games, modify their packages or automatically launch an executable on a normal scan. The optional Windows adapter launches game code, which may have its own side effects. A recognized filename does not establish trust. Reports may contain absolute local paths. Keep exported assets and private reports out of public repositories.

## Test

```sh
python -m unittest discover -s tests -v
```

The test suite uses synthetic data. Pillow is optional for the compositor tests and rendering. No game artwork, game binaries, dialogue, music or user reports are included.
