# YolkSprite 🥚 蛋黄 GALGAME 立绘提取 Skill

[English](README.md) · [给 Agent 的入口](skills/galgame-sprite-extractor/SKILL.md) · [命令说明](skills/galgame-sprite-extractor/references/cli.md)

用一句话选择人物，按需导出立绘、表情差分、原始图层和拼合规则。默认先扫描，原文件留在原处。整个项目可在本地运行，适合恢复自己的作品和获准使用的本地素材。

## 给 AI Agent 安装

如果你的 Agent 能读取 GitHub 并操作本地文件，可以直接把下面这段发给它。

> 帮我安装 https://github.com/danhuang667-bot/galgame-sprite-extractor-skill 里的 YolkSprite 立绘提取 Skill。请先检查技能说明和脚本，再把 `skills/galgame-sprite-extractor` 整个文件夹装到本机技能目录。保留已有安装，告诉我怎么开始。

也可以[下载项目 ZIP](https://github.com/danhuang667-bot/galgame-sprite-extractor-skill/archive/refs/heads/main.zip) 并解压，在项目根目录运行以下命令。需要 Python 3.10 或更高版本。

```sh
python -X utf8 install.py
```

安装器把 `skills/galgame-sprite-extractor` 复制到 Codex 的技能目录。遇到已有安装会保留旧文件。打开新对话，输入 `$galgame-sprite-extractor`。首次调用时会出现下面的引导。安装本身不会主动发消息。

> 🥚 **欢迎使用「蛋黄 GALGAME 立绘提取 Skill」！**
>
> 你好呀，我是蛋黄助手 YolkSprite～ 我能帮你按人物找立绘、整理表情差分，保留图层和拼合规则。有配套规则时，还能试拼透明 PNG。
>
> 📖 **第一次用，跟我走三步就好**
>
> ① 把游戏文件夹拖进对话，或粘贴完整路径。  
> ② 我先扫描，列出角色、素材数量和预计占用。你可以挑一个、选多个，或告诉我要几份。  
> ③ 选好保存位置，我会把素材分好类，再把结果和报告交给你。
>
> 🎀 想先看看哪部游戏？把文件夹或路径发过来吧！( •̀ ω •́ )✧

其他支持 SKILL.md 的工具可复制整个技能目录，或用 `python -X utf8 install.py --skills-dir "目标技能目录"`。如果 Agent 只能读取文件和运行命令，可直接对它说下面这句话。

> 请读取项目中的 skills/galgame-sprite-extractor/SKILL.md，按里面的新手流程帮我扫描游戏立绘。先把人物清单发给我，等我选好再提取。

纯聊天机器人无法直接访问本地磁盘。拖放只传了文件名时，可以粘贴完整路径，或提供 Agent 有权读取的 ZIP。

## 扫描后怎么选

| 想做什么 | 可以这样说 |
| --- | --- |
| 先看清单 | 帮我扫描这个文件夹，先不导出。 |
| 指定人物 | 只要小爱和小美，原图层和拼合规则都留着。 |
| 少量试提 | 小爱和小美的表情文件，每人先提两份。 |
| 查看服装和表情 | 看看刚才的图层目录有哪些服装、姿态和表情规则。 |
| 试拼 | 用刚才的规则合成一张透明 PNG，原图层别动。 |

人物名来自目录、文件名前缀、已有别名表或引擎人物表，可能需要核对。一个图集可能装着多张表情，一组引擎入口也可能对应多个图层。磁盘估算按能读到的原文件大小计算，引擎还没导出的部分会单列。按数量限额时取每组自然排序靠前的文件，可能不够拼出完整人物。

## 支持范围

- 可直接扫描散装素材、普通 ZIP 和标准无保护 XP3。封包相当于存放游戏素材的容器，扩展名相同也可能有不同的内部结构。遇到不兼容的封包，扫描结果只代表能识别的内容。
- Windows 可选引擎适配覆盖《密命王牌》《星光咖啡馆与死神之蝶》《千恋＊万花》《魔女的夜宴》《橘光柠水随想曲》的部分版本。仅在确认可信的本地程序并明确允许启动后使用。游戏程序可能产生自己的运行记录。人物表能读到也不代表每个图层都能导出。
- RPA、PAK、PCK、ARC 和加密或专用封包没有通用解析支持。可以改用已获授权的散装素材目录。未识别到文件时，不能据此判断游戏没有立绘。
- 若有同目录的 PNG 图层、坐标表和 `*_info.txt` 规则，可以尝试静态拼合。合成才需要 Pillow，默认只尝试一张。复杂条件、缺图层或名称冲突会报错。
- 每次提取会在指定位置新建时间目录，默认放在源目录旁的 `YolkSprite-Exports`。`report.json` 记录文件清单、大小、摘要、异常和来源。报告含本机路径，公开分享前请检查。原件复制与图片可用性分开核对，文件头检查无法验证画面。

## 不通过 Agent 也能用

```sh
python skills/galgame-sprite-extractor/scripts/yolksprite.py scan "D:\Games\Demo"
python skills/galgame-sprite-extractor/scripts/yolksprite.py plan "D:\Games\Demo" --character "小爱" --kind expressions --limit 2
python skills/galgame-sprite-extractor/scripts/yolksprite.py extract "D:\Games\Demo" --character "小爱" --kind expressions --limit 2 --out "D:\Export"
```

把示例路径和角色名换成扫描到的实际值。以上命令在项目根目录使用，Windows 也可将 `python` 换成 `py -3`。
