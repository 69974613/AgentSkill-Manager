# -*- coding: utf-8 -*-
"""生成图标并在「工具箱」目录更新 Agent Skill 工具箱 快捷方式。"""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
TOOLBOX_DIR = HERE.parent
ICON = HERE / "skill_manager.ico"
EXE = HERE / "AgentSkill工具箱.exe"
APP = HERE / "app.py"
# 自动查找 pythonw：优先当前解释器同目录，其次 PATH 中的 pythonw
PYTHONW = Path(sys.executable).with_name("pythonw.exe")
if not PYTHONW.is_file():
    import shutil
    _found = shutil.which("pythonw")
    PYTHONW = Path(_found) if _found else PYTHONW
LNK = TOOLBOX_DIR / "Agent Skill 工具箱.lnk"


def ensure_icon():
    if not ICON.is_file():
        try:
            import make_assets
            make_assets.build_icon()
        except Exception as e:
            print("生成图标失败（将使用默认图标）:", e)


def create_shortcut():
    ensure_icon()
    if EXE.is_file():
        target = str(EXE)
        args = ""
        workdir = str(HERE)
        icon_loc = f"{EXE},0"
        mode = "独立 EXE"
    else:
        target = str(PYTHONW if PYTHONW.is_file() else Path(sys.executable).with_name("pythonw.exe"))
        args = f'"{APP}"'
        workdir = str(HERE)
        icon_loc = f"{ICON},0" if ICON.is_file() else f"{target},0"
        mode = "Pythonw"

    ps = f"""
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut('{LNK}')
$sc.TargetPath = '{target}'
$sc.Arguments = '{args}'
$sc.WorkingDirectory = '{workdir}'
$sc.IconLocation = '{icon_loc}'
$sc.Description = '统一管理 Codex / DeepSeek Harness / WorkBuddy / ZCode / Claude Code / Cursor 技能'
$sc.Save()
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    print(f"快捷方式已更新: {LNK}  （模式：{mode}）")


if __name__ == "__main__":
    create_shortcut()
