# Agent Skill 管理工具箱

一个本地桌面工具，用来统一管理你电脑上各个 AI 工具的 Skill（技能包）：把 GitHub 仓库、ZIP 压缩包或本地文件夹里的 Skill 收进本地库，再按「播放集方案」一键同步到任意 AI 工具。

界面基于 PyQt5 + QtWebEngine，内嵌一个本地 HTTP 服务（`127.0.0.1` 随机端口）承载 Web UI，所有数据都存在本机，不上传服务器。

## 功能

- **本地模组库**：GitHub 整仓 / 子目录、ZIP 压缩包、本地文件夹三种方式入库，支持自定义分类
- **全部已装 Skill**：汇总扫描本机各 AI 工具的技能目录，按 AI 一键启用 / 停用
- **播放集方案**：多套模组组合一键同步到任意 AI 工具，支持 JSON 导入导出
- **自定义 AI 工具目录**：除内置工具外，可自由新增 / 移除
- **Skill 详情翻译**：默认走本地 Ollama（离线免费），可切到 OpenAI 兼容 API
- **UI 偏好持久化**：布局、排序、快捷删除等设置会保存
- **拖放导入**：直接把 ZIP 或文件夹拖进窗口触发扫描

内置支持的 AI 工具：

| 工具 | 技能目录 |
| --- | --- |
| Codex | `~/.codex/skills` |
| DeepSeek Harness | `~/.dsh/skills`、`~/.agents/skills` |
| WorkBuddy | `~/.workbuddy/skills` |
| ZCode | `~/.zcode/cli/plugins/cache`（只读） |
| Claude Code | `~/.claude/skills` |
| Cursor | `~/.cursor/skills` |

## 目录结构

```
.
├── app.py                 # 桌面入口：PyQt5 窗口 + 内嵌 HTTP 服务
├── core.py                # 核心逻辑：模组库、工具目录、播放集、数据持久化
├── translator.py          # Skill 详情翻译（Ollama / OpenAI 兼容 API）
├── make_assets.py         # 图标生成
├── _make_shortcut.py      # 生成 Windows 桌面快捷方式（可选）
├── AgentSkill工具箱.spec  # PyInstaller 打包配置
└── ui/
    ├── index.html
    ├── app.css
    └── app.js
```

## 运行

依赖 Python 3.10+，需要 PyQt5、PyQtWebEngine、PyYAML、Pillow、send2trash：

```bash
pip install PyQt5 PyQtWebEngine PyYAML Pillow send2trash
python app.py
```

打包成独立 exe（可选）：

```bash
pip install pyinstaller
pyinstaller AgentSkill工具箱.spec
```

`_make_shortcut.py` 只用来在「工具箱」目录生成 `.lnk` 快捷方式，不影响程序本体。

## 翻译配置

翻译默认走本地 Ollama（`http://127.0.0.1:11434`，模型 `qwen3.5:9b`）。如需改用在线 API：

- 配置文件：`~/.skill_manager_translate.json`
- 填入 `api_url`、`api_model`、`api_key`
- `api_key` 也可以留空，程序会自动从相邻目录的 `FYUE角色卡工作台/.fyue_key.json` 读取（不存在也不影响其他功能）

**本仓库不包含任何 API Key**，所有 `api_key` 默认都是空字符串。翻译缓存存在 `~/.skill_manager_translate_cache.json`。

## 数据说明

- 模组库、播放集、UI 偏好都保存在程序目录下的 `library/`、`library_meta.json` 等文件里（首次运行自动生成，已加入 `.gitignore`）
- 所有数据都在本机，不上传任何服务器
- 需要备份时直接复制这些文件即可
