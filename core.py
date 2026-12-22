# -*- coding: utf-8 -*-
"""Agent Skill 工具箱核心逻辑：
1. 本地模组库（GitHub 整仓/子目录、ZIP 压缩包、本地文件夹入库、自定义分类、按 AI 一键启用/停用）
2. 自定义 AI 工具目录（支持在内置 AI 工具外自由新增/移除）
3. 播放集方案（多套模组组合一键同步到任意 AI 工具，支持 JSON 导入导出）
4. UI 偏好持久化 + Windows 只读文件安全清理 + 无黑框 git 克隆
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlsplit

import yaml

HOME = Path.home()
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# 程序根目录（兼容源码运行与 PyInstaller 打包）
APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
LIBRARY_DIR = APP_DIR / "library"
LIBRARY_META_PATH = APP_DIR / "library_meta.json"

DEFAULT_CATEGORIES: tuple[str, ...] = (
    "编程开发",
    "写作创作",
    "效率工具",
    "数据分析",
    "AI 辅助",
    "未分类",
)

DEFAULT_UI_PREFS: dict = {
    "layout": "grid",
    "sort_by": "name_asc",
    "fast_delete": False,
}


def rmtree_force(path: Path) -> None:
    """兼容 Windows 下 .git 只读文件的强制目录清理。"""
    def _on_err(func, p, _exc_info):
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            func(p)
        except OSError:
            pass

    if path.exists():
        shutil.rmtree(path, onerror=_on_err)


# ---------------------------------------------------------------------------
# 工具定义：内置工具 + 用户自定义 AI 工具
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SkillRoot:
    path: Path
    mode: str = "flat"       # flat: 一层子目录/SKILL.md；nested: 递归任意深度
    deletable: bool = True   # 是否允许写入/删除
    desc: str = ""


@dataclass(frozen=True)
class ToolSpec:
    key: str
    name: str
    short_name: str
    roots: tuple[SkillRoot, ...]
    color: str
    is_custom: bool = False


BUILTIN_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        key="codex", name="Codex", short_name="Codex",
        roots=(SkillRoot(HOME / ".codex" / "skills", desc="用户技能"),),
        color="#10A37F",
    ),
    ToolSpec(
        key="dsh", name="DeepSeek Harness", short_name="Harness",
        roots=(
            SkillRoot(HOME / ".dsh" / "skills", desc="用户技能"),
            SkillRoot(HOME / ".agents" / "skills", desc="内置/共享技能"),
        ),
        color="#4D6BFE",
    ),
    ToolSpec(
        key="workbuddy", name="WorkBuddy", short_name="WorkBuddy",
        roots=(SkillRoot(HOME / ".workbuddy" / "skills", desc="用户技能"),),
        color="#7B61FF",
    ),
    ToolSpec(
        key="zcode", name="ZCode", short_name="ZCode",
        roots=(SkillRoot(
            HOME / ".zcode" / "cli" / "plugins" / "cache",
            mode="nested", deletable=False,
            desc="插件内置技能（只读）",
        ),),
        color="#00B8D9",
    ),
    ToolSpec(
        key="claude", name="Claude Code", short_name="Claude Code",
        roots=(SkillRoot(HOME / ".claude" / "skills", desc="用户技能"),),
        color="#D97757",
    ),
    ToolSpec(
        key="cursor", name="Cursor", short_name="Cursor",
        roots=(SkillRoot(HOME / ".cursor" / "skills", desc="用户技能"),),
        color="#0EA5E9",
    ),
)

TOOLS = BUILTIN_TOOLS
WRITABLE_TOOLS = tuple(t for t in BUILTIN_TOOLS if any(r.deletable for r in t.roots))


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class SkillInfo:
    tool_key: str
    tool_name: str
    tool_color: str
    name: str
    description: str
    source: Path
    md_path: Path
    root: Path
    root_desc: str
    deletable: bool
    valid: bool = True
    error: str = ""
    size_kb: float = 0.0


@dataclass
class LibraryMod:
    mod_id: str
    name: str
    description: str
    category: str
    source: Path
    md_path: Path
    source_url: str = ""
    added_at: str = ""
    valid: bool = True
    error: str = ""
    size_kb: float = 0.0
    enabled_tools: set[str] = field(default_factory=set)


def _calc_size_kb(folder: Path) -> float:
    try:
        total = 0
        for p in folder.rglob("*"):
            if p.is_file():
                total += p.stat().st_size
        return round(total / 1024, 1)
    except OSError:
        return 0.0


def sanitize_folder_name(raw: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (raw or "").strip()).strip(". ") or "unnamed-skill"


# ---------------------------------------------------------------------------
# 元数据读写（模组分类 + 自定义 AI 工具 + 播放集方案 + UI 偏好）
# ---------------------------------------------------------------------------


def _load_library_meta() -> dict:
    try:
        if LIBRARY_META_PATH.is_file():
            data = json.loads(LIBRARY_META_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("mods", {})
                data.setdefault("categories", list(DEFAULT_CATEGORIES))
                data.setdefault("custom_tools", [])
                data.setdefault("playsets", [])
                data.setdefault("ui_prefs", dict(DEFAULT_UI_PREFS))
                return data
    except (OSError, ValueError):
        pass
    return {
        "mods": {},
        "categories": list(DEFAULT_CATEGORIES),
        "custom_tools": [],
        "playsets": [],
        "ui_prefs": dict(DEFAULT_UI_PREFS),
    }


def _save_library_meta(meta: dict) -> None:
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    tmp = LIBRARY_META_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, LIBRARY_META_PATH)


def get_ui_prefs() -> dict:
    meta = _load_library_meta()
    prefs = dict(DEFAULT_UI_PREFS)
    saved = meta.get("ui_prefs")
    if isinstance(saved, dict):
        if saved.get("layout") in ("grid", "list"):
            prefs["layout"] = saved["layout"]
        if saved.get("sort_by") in ("name_asc", "name_desc", "added_desc", "enabled_desc", "size_desc"):
            prefs["sort_by"] = saved["sort_by"]
        if isinstance(saved.get("fast_delete"), bool):
            prefs["fast_delete"] = saved["fast_delete"]
    return prefs


def save_ui_prefs(patch: dict) -> dict:
    meta = _load_library_meta()
    prefs = get_ui_prefs()
    if patch.get("layout") in ("grid", "list"):
        prefs["layout"] = patch["layout"]
    if patch.get("sort_by") in ("name_asc", "name_desc", "added_desc", "enabled_desc", "size_desc"):
        prefs["sort_by"] = patch["sort_by"]
    if "fast_delete" in patch:
        prefs["fast_delete"] = bool(patch["fast_delete"])
    meta["ui_prefs"] = prefs
    _save_library_meta(meta)
    return prefs


def get_all_tools() -> list[ToolSpec]:
    meta = _load_library_meta()
    out: list[ToolSpec] = list(BUILTIN_TOOLS)
    seen = {t.key for t in out}
    for ct in meta.get("custom_tools") or []:
        if not isinstance(ct, dict):
            continue
        key = str(ct.get("key") or "").strip()
        name = str(ct.get("name") or "").strip()
        path_str = str(ct.get("path") or "").strip()
        if not key or not name or not path_str or key in seen:
            continue
        seen.add(key)
        color = str(ct.get("color") or "#6366F1").strip()
        short_name = str(ct.get("short_name") or name).strip()
        out.append(ToolSpec(
            key=key,
            name=name,
            short_name=short_name,
            roots=(SkillRoot(Path(path_str), desc="自定义工具目录"),),
            color=color,
            is_custom=True,
        ))
    return out


def get_writable_tools() -> list[ToolSpec]:
    return [t for t in get_all_tools() if any(r.deletable for r in t.roots)]


def add_custom_tool(name: str, path: str, color: str = "#6366F1", short_name: str = "") -> dict:
    name = name.strip()
    path = path.strip()
    if not name:
        raise ValueError("请输入 AI 工具名称")
    if not path:
        raise ValueError("请选择该 AI 工具的 Skill 存放目录")
    meta = _load_library_meta()
    customs = list(meta.get("custom_tools") or [])
    key = "custom_" + uuid.uuid4().hex[:8]
    entry = {
        "key": key,
        "name": name,
        "short_name": (short_name.strip() or name[:12]),
        "path": str(Path(path)),
        "color": color.strip() or "#6366F1",
    }
    customs.append(entry)
    meta["custom_tools"] = customs
    _save_library_meta(meta)
    return entry


def remove_custom_tool(tool_key: str) -> None:
    meta = _load_library_meta()
    customs = [c for c in (meta.get("custom_tools") or []) if c.get("key") != tool_key]
    meta["custom_tools"] = customs
    _save_library_meta(meta)


# ---------------------------------------------------------------------------
# frontmatter 解析
# ---------------------------------------------------------------------------

_FM_RE = re.compile(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", re.DOTALL)


def parse_frontmatter(md_path: Path) -> tuple[str, str, str]:
    """返回 (name, description, error)。error 为空表示成功。"""
    try:
        text = md_path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return "", "", f"读取失败: {e}"

    m = _FM_RE.match(text)
    if not m:
        return "", "", "缺少 YAML frontmatter（--- 包裹的头部）"

    fm_text = m.group(1)
    data: dict = {}
    yaml_err = ""
    try:
        parsed = yaml.safe_load(fm_text) or {}
        if isinstance(parsed, dict):
            data = parsed
        else:
            yaml_err = "frontmatter 不是键值结构"
    except yaml.YAMLError as e:
        yaml_err = str(e)

    name = str(data.get("name", "")).strip()
    desc = str(data.get("description", "")).strip()

    if not name or not desc or yaml_err:
        def grab(key: str) -> str:
            mm = re.search(rf"^{key}\s*:\s*(.*?)\s*$", fm_text, re.MULTILINE)
            return mm.group(1).strip().strip('"\'') if mm else ""
        name = name or grab("name")
        desc = desc or grab("description")

    if not name:
        return "", desc, yaml_err or "frontmatter 缺少 name 字段"
    if yaml_err and (not desc):
        return name, desc, f"frontmatter 解析警告: {yaml_err[:80]}"
    return name, desc, ""


def read_skill_body(md_path: Path, limit: int = 8000) -> str:
    try:
        text = md_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = _FM_RE.match(text)
    body = (text[m.end():] if m else text).strip()
    if len(body) > limit:
        body = body[:limit] + "\n\n…（正文过长已截断，完整内容请打开文件夹查看）"
    return body


# ---------------------------------------------------------------------------
# 扫描各 AI 工具已安装的 Skill
# ---------------------------------------------------------------------------


def _iter_skill_dirs(root: SkillRoot) -> list[Path]:
    if not root.path.exists():
        return []
    out: list[Path] = []
    if root.mode == "flat":
        try:
            for child in root.path.iterdir():
                if child.is_dir() and (child / "SKILL.md").is_file():
                    out.append(child)
        except OSError:
            return []
    else:
        try:
            for md in root.path.rglob("SKILL.md"):
                out.append(md.parent)
        except OSError:
            return []
    seen: set[Path] = set()
    uniq = []
    for p in out:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            uniq.append(p)
    return uniq


def scan_all(tools: list[ToolSpec] | tuple[ToolSpec, ...] | None = None,
             progress: Callable[[str], None] | None = None) -> list[SkillInfo]:
    target_tools = list(tools) if tools is not None else get_all_tools()
    result: list[SkillInfo] = []
    for tool in target_tools:
        if progress:
            progress(f"扫描 {tool.name} …")
        for root in tool.roots:
            for d in _iter_skill_dirs(root):
                md = d / "SKILL.md"
                name, desc, err = parse_frontmatter(md)
                if not name:
                    name = d.name
                result.append(SkillInfo(
                    tool_key=tool.key,
                    tool_name=tool.name,
                    tool_color=tool.color,
                    name=name,
                    description=desc,
                    source=d,
                    md_path=md,
                    root=root.path,
                    root_desc=root.desc,
                    deletable=root.deletable,
                    valid=not err,
                    error=err,
                    size_kb=_calc_size_kb(d),
                ))
    return result


# ---------------------------------------------------------------------------
# 本地模组库（分类、扫描、保存、启用/停用、移出）
# ---------------------------------------------------------------------------


def list_categories() -> list[str]:
    meta = _load_library_meta()
    cats: list[str] = []
    for c in list(DEFAULT_CATEGORIES) + list(meta.get("categories") or []):
        c = str(c).strip()
        if c and c not in cats:
            cats.append(c)
    for info in (meta.get("mods") or {}).values():
        c = str(info.get("category") or "").strip()
        if c and c not in cats:
            cats.append(c)
    return cats


def add_category(cat_name: str) -> list[str]:
    cat = cat_name.strip()
    if not cat:
        return list_categories()
    meta = _load_library_meta()
    cats = list_categories()
    if cat not in cats:
        cats.append(cat)
    meta["categories"] = cats
    _save_library_meta(meta)
    return cats


def _tool_writable_root(tool_key: str) -> Path:
    tool = next((t for t in get_all_tools() if t.key == tool_key), None)
    if tool is None:
        raise ValueError(f"未知工具: {tool_key}")
    root = next((r for r in tool.roots if r.deletable), None)
    if root is None:
        raise PermissionError(f"{tool.name} 的技能目录为只读，不允许直接写入")
    return root.path


def _mod_target_path(mod_id: str, tool_key: str) -> Path:
    return _tool_writable_root(tool_key) / mod_id


def scan_library() -> list[LibraryMod]:
    """扫描本地模组库，并实时探测每个模组在各 AI 工具中的启用状态。"""
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    meta = _load_library_meta()
    mods_meta = meta.get("mods") or {}
    writable = get_writable_tools()
    out: list[LibraryMod] = []

    try:
        children = sorted(LIBRARY_DIR.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []

    for child in children:
        if not child.is_dir():
            continue
        md = child / "SKILL.md"
        if not md.is_file():
            continue
        mod_id = child.name
        name, desc, err = parse_frontmatter(md)
        if not name:
            name = mod_id
        m = mods_meta.get(mod_id) or {}
        cat = str(m.get("category") or "未分类").strip() or "未分类"
        enabled: set[str] = set()
        for t in writable:
            t_dir = _mod_target_path(mod_id, t.key)
            if (t_dir / "SKILL.md").is_file():
                enabled.add(t.key)
        out.append(LibraryMod(
            mod_id=mod_id,
            name=name,
            description=desc,
            category=cat,
            source=child,
            md_path=md,
            source_url=str(m.get("source_url") or ""),
            added_at=str(m.get("added_at") or ""),
            valid=not err,
            error=err,
            size_kb=_calc_size_kb(child),
            enabled_tools=enabled,
        ))
    return out


def save_to_library(
    src_dir: Path,
    category: str = "未分类",
    source_url: str = "",
    overwrite: bool = False,
) -> Path:
    """把下载或本地的 Skill 存入本地模组库，不直接写入任何 AI 工具。"""
    src_dir = Path(src_dir)
    md = src_dir / "SKILL.md"
    if not md.is_file():
        raise ValueError(f"源目录没有 SKILL.md: {src_dir}")
    name, _, _err = parse_frontmatter(md)
    mod_id = sanitize_folder_name(name or src_dir.name)
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    dest = LIBRARY_DIR / mod_id

    if dest.exists():
        if src_dir.resolve() == dest.resolve():
            return dest
        if not overwrite:
            raise FileExistsError(f"模组库中已存在同名 Skill：{mod_id}")
        rmtree_force(dest)

    shutil.copytree(src_dir, dest, dirs_exist_ok=False)

    cat = category.strip() or "未分类"
    meta = _load_library_meta()
    if cat not in meta.get("categories", []):
        meta.setdefault("categories", list(DEFAULT_CATEGORIES)).append(cat)
    meta.setdefault("mods", {})[mod_id] = {
        "category": cat,
        "source_url": source_url.strip(),
        "added_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    _save_library_meta(meta)
    return dest


def collect_tool_skills_to_library(tool_key: str) -> dict:
    """把指定 AI 工具中已安装的 Skill 全部确保收入模组库，返回 mod_ids 与新入库数量。"""
    tool = next((t for t in get_all_tools() if t.key == tool_key), None)
    if tool is None:
        raise ValueError(f"未知工具: {tool_key}")
    installed = scan_all([tool])
    existing_ids = {m.mod_id for m in scan_library()}
    mod_ids: list[str] = []
    newly_collected = 0
    for s in installed:
        if not s.deletable:
            continue
        mod_id = sanitize_folder_name(s.name or s.source.name)
        if mod_id not in existing_ids:
            dest = save_to_library(s.source, category="未分类", overwrite=True)
            mod_id = dest.name
            existing_ids.add(mod_id)
            newly_collected += 1
        if mod_id not in mod_ids:
            mod_ids.append(mod_id)
    return {"mod_ids": mod_ids, "newly_collected": newly_collected}


def set_mod_category(mod_id: str, category: str) -> None:
    cat = category.strip() or "未分类"
    meta = _load_library_meta()
    if cat not in meta.get("categories", []):
        meta.setdefault("categories", list(DEFAULT_CATEGORIES)).append(cat)
    entry = meta.setdefault("mods", {}).setdefault(mod_id, {})
    entry["category"] = cat
    _save_library_meta(meta)


def toggle_mod_in_tool(mod: LibraryMod, tool_key: str) -> bool:
    """在指定 AI 工具中切换该模组的启用状态。返回切换后的状态（True=已启用，False=已停用）。"""
    target = _mod_target_path(mod.mod_id, tool_key)
    if (target / "SKILL.md").is_file():
        from send2trash import send2trash
        send2trash(str(target))
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        rmtree_force(target)
    shutil.copytree(mod.source, target, dirs_exist_ok=False)
    return True


def delete_library_mod(mod: LibraryMod) -> None:
    """从本地模组库删除（移入回收站），不影响各 AI 工具已复制的副本。"""
    if not mod.source.exists():
        raise FileNotFoundError(f"路径不存在: {mod.source}")
    try:
        mod.source.resolve().relative_to(LIBRARY_DIR.resolve())
    except ValueError:
        raise PermissionError(f"路径不在模组库目录下，拒绝删除: {mod.source}")
    from send2trash import send2trash
    send2trash(str(mod.source))
    meta = _load_library_meta()
    if mod.mod_id in (meta.get("mods") or {}):
        del meta["mods"][mod.mod_id]
        _save_library_meta(meta)


# ---------------------------------------------------------------------------
# 播放集方案（Paradox Playset 风格：组合、一键应用、JSON 导入导出）
# ---------------------------------------------------------------------------


def list_playsets() -> list[dict]:
    meta = _load_library_meta()
    out = []
    for p in meta.get("playsets") or []:
        if isinstance(p, dict) and p.get("id") and p.get("name"):
            out.append({
                "id": str(p["id"]),
                "name": str(p["name"]),
                "description": str(p.get("description") or ""),
                "default_tool": str(p.get("default_tool") or ""),
                "mod_ids": [str(x) for x in (p.get("mod_ids") or [])],
                "updated_at": str(p.get("updated_at") or ""),
            })
    return out


def save_playset(
    name: str,
    mod_ids: list[str],
    description: str = "",
    default_tool: str = "",
    playset_id: str = "",
) -> dict:
    name = name.strip()
    if not name:
        raise ValueError("请输入播放集名称")
    meta = _load_library_meta()
    playsets = list(meta.get("playsets") or [])
    uniq_mods: list[str] = []
    for mid in mod_ids:
        m = str(mid).strip()
        if m and m not in uniq_mods:
            uniq_mods.append(m)

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    pid = playset_id.strip() or ("ps_" + uuid.uuid4().hex[:8])
    entry = {
        "id": pid,
        "name": name,
        "description": description.strip(),
        "default_tool": default_tool.strip(),
        "mod_ids": uniq_mods,
        "updated_at": now,
    }
    replaced = False
    for idx, p in enumerate(playsets):
        if isinstance(p, dict) and p.get("id") == pid:
            playsets[idx] = entry
            replaced = True
            break
    if not replaced:
        playsets.append(entry)
    meta["playsets"] = playsets
    _save_library_meta(meta)
    return entry


def delete_playset(playset_id: str) -> None:
    meta = _load_library_meta()
    meta["playsets"] = [
        p for p in (meta.get("playsets") or [])
        if not (isinstance(p, dict) and p.get("id") == playset_id)
    ]
    _save_library_meta(meta)


def apply_playset_to_tool(playset_id: str, tool_key: str, mode: str = "sync") -> dict:
    playset = next((p for p in list_playsets() if p["id"] == playset_id), None)
    if playset is None:
        raise FileNotFoundError("播放集不存在")

    root_path = _tool_writable_root(tool_key)
    root_path.mkdir(parents=True, exist_ok=True)
    mods_by_id = {m.mod_id: m for m in scan_library()}

    desired = set(playset["mod_ids"])
    enabled_cnt = 0
    removed_cnt = 0
    missing: list[str] = []

    if mode == "sync":
        from send2trash import send2trash
        for child in list(root_path.iterdir()):
            if child.is_dir() and (child / "SKILL.md").is_file() and child.name not in desired:
                send2trash(str(child))
                removed_cnt += 1

    for mid in playset["mod_ids"]:
        mod = mods_by_id.get(mid)
        if mod is None:
            missing.append(mid)
            continue
        target = root_path / mod.mod_id
        if target.exists():
            rmtree_force(target)
        shutil.copytree(mod.source, target, dirs_exist_ok=False)
        enabled_cnt += 1

    return {
        "enabled": enabled_cnt,
        "removed": removed_cnt,
        "missing": missing,
    }


def export_playset_payload(playset_id: str) -> dict:
    playset = next((p for p in list_playsets() if p["id"] == playset_id), None)
    if playset is None:
        raise FileNotFoundError("播放集不存在")
    mods_by_id = {m.mod_id: m for m in scan_library()}
    mod_details = []
    for mid in playset["mod_ids"]:
        m = mods_by_id.get(mid)
        mod_details.append({
            "mod_id": mid,
            "name": m.name if m else mid,
            "category": m.category if m else "未分类",
            "source_url": m.source_url if m else "",
        })
    return {
        "format": "agent-skill-playset-v1",
        "name": playset["name"],
        "description": playset["description"],
        "default_tool": playset["default_tool"],
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "mod_ids": playset["mod_ids"],
        "mods": mod_details,
    }


def import_playset_payload(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("无效的播放集 JSON 格式")
    name = str(payload.get("name") or "").strip() or "导入的播放集"
    desc = str(payload.get("description") or "").strip()
    default_tool = str(payload.get("default_tool") or "").strip()
    mod_ids = [str(x).strip() for x in (payload.get("mod_ids") or []) if str(x).strip()]
    if not mod_ids and isinstance(payload.get("mods"), list):
        mod_ids = [
            str(m.get("mod_id") or "").strip()
            for m in payload["mods"]
            if isinstance(m, dict) and m.get("mod_id")
        ]

    saved = save_playset(name=name, mod_ids=mod_ids, description=desc, default_tool=default_tool)
    existing_ids = {m.mod_id for m in scan_library()}
    missing = [mid for mid in mod_ids if mid not in existing_ids]
    return {
        "playset": saved,
        "matched": len(mod_ids) - len(missing),
        "missing": missing,
    }


# ---------------------------------------------------------------------------
# 发现（安装源）：递归找 SKILL.md + ZIP 解压 + GitHub 子目录识别
# ---------------------------------------------------------------------------


def discover_skills(src: Path) -> list[dict]:
    src = Path(src)
    if not src.exists():
        return []
    candidates: list[Path] = []
    if src.is_file() and src.name.lower() == "skill.md":
        candidates = [src.parent]
    elif src.is_dir():
        if (src / "SKILL.md").is_file():
            candidates.append(src)
        for md in src.rglob("SKILL.md"):
            candidates.append(md.parent)
    seen: set[Path] = set()
    out = []
    for d in candidates:
        rp = d.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        md = d / "SKILL.md"
        name, desc, err = parse_frontmatter(md)
        out.append({
            "name": name or d.name,
            "description": desc,
            "dir": d,
            "md": md,
            "error": err,
            "size_kb": _calc_size_kb(d),
        })
    return out


_GH_SUBPATH_RE = re.compile(
    r"^https?://github\.com/([^/]+)/([^/]+)/(?:tree|blob)/([^/]+)/(.*)$",
    re.IGNORECASE,
)


def parse_github_url(raw_url: str) -> tuple[str, str, str]:
    """解析 GitHub 链接，自动剥离查询参数与锚点，返回 (clone_url, branch, subpath)。"""
    raw = raw_url.strip()
    sp = urlsplit(raw)
    clean_url = f"{sp.scheme}://{sp.netloc}{sp.path}".rstrip("/") if sp.scheme and sp.netloc else raw.rstrip("/")

    m = _GH_SUBPATH_RE.match(clean_url)
    if m:
        owner, repo, branch, subpath = m.groups()
        repo = repo[:-4] if repo.lower().endswith(".git") else repo
        subpath = unquote(subpath).strip("/")
        if subpath.lower().endswith("/skill.md"):
            subpath = subpath[: -len("/skill.md")]
        elif subpath.lower() == "skill.md":
            subpath = ""
        return f"https://github.com/{owner}/{repo}.git", branch, subpath
    return clean_url, "", ""


def clone_github(url: str, progress: Callable[[str], None] | None = None, timeout: int = 120) -> tuple[Path, Path]:
    """无黑框克隆 GitHub 仓库（支持子目录链接），带超时与友好错误提示。"""
    clone_url, branch, subpath = parse_github_url(url)
    tmp = Path(tempfile.mkdtemp(prefix="skillmgr_"))
    if progress:
        progress(f"克隆 {clone_url} …")

    def _run_git(cmd: list[str]) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=_NO_WINDOW,
            )
        except FileNotFoundError:
            rmtree_force(tmp)
            raise RuntimeError("未检测到 Git，请先安装 Git 或改用「ZIP 压缩包」方式导入。")
        except subprocess.TimeoutExpired:
            rmtree_force(tmp)
            raise RuntimeError(f"GitHub 克隆超时（超过 {timeout} 秒），请检查网络或改用 ZIP 导入。")

    cmd = ["git", "clone", "--depth", "1", "--quiet"]
    if branch:
        cmd += ["--branch", branch]
    cmd += [clone_url, str(tmp)]

    proc = _run_git(cmd)
    if proc.returncode != 0 and branch:
        rmtree_force(tmp)
        tmp = Path(tempfile.mkdtemp(prefix="skillmgr_"))
        proc = _run_git(["git", "clone", "--depth", "1", "--quiet", clone_url, str(tmp)])

    if proc.returncode != 0:
        rmtree_force(tmp)
        raise RuntimeError(f"git clone 失败: {proc.stderr.strip() or proc.stdout.strip()}")

    scan_root = tmp
    if subpath:
        candidate = (tmp / subpath).resolve()
        try:
            candidate.relative_to(tmp.resolve())
            if candidate.exists():
                scan_root = candidate
        except ValueError:
            pass
    return tmp, scan_root


def extract_zip(zip_path: Path) -> Path:
    """安全解压 ZIP 压缩包到临时目录，返回临时根目录。"""
    zip_path = Path(zip_path)
    if not zip_path.is_file():
        raise FileNotFoundError(f"ZIP 文件不存在: {zip_path}")
    tmp = Path(tempfile.mkdtemp(prefix="skillmgr_zip_"))
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            tmp_resolved = tmp.resolve()
            for info in zf.infolist():
                target = (tmp / info.filename).resolve()
                try:
                    target.relative_to(tmp_resolved)
                except ValueError:
                    continue
                zf.extract(info, tmp)
    except Exception as ex:
        rmtree_force(tmp)
        raise RuntimeError(f"ZIP 解压失败: {ex}")
    return tmp


def install_skill(src_dir: Path, tool_key: str,
                  overwrite: bool = False,
                  name_override: str | None = None) -> Path:
    root_path = _tool_writable_root(tool_key)
    root_path.mkdir(parents=True, exist_ok=True)

    md = src_dir / "SKILL.md"
    if not md.is_file():
        raise ValueError(f"源目录没有 SKILL.md: {src_dir}")
    name, _, err = parse_frontmatter(md)
    if err and not name_override:
        raise ValueError(f"SKILL.md 格式错误: {err}")
    target_name = sanitize_folder_name(name_override or name or src_dir.name)
    dest = root_path / target_name

    if dest.exists():
        if src_dir.resolve() == dest.resolve():
            return dest
        if not overwrite:
            raise FileExistsError(f"目标已存在: {dest}")
        rmtree_force(dest)

    shutil.copytree(src_dir, dest, dirs_exist_ok=False)
    return dest


# ---------------------------------------------------------------------------
# 删除（回收站）与打开资源管理器
# ---------------------------------------------------------------------------


def delete_skill(info: SkillInfo) -> None:
    if not info.deletable:
        raise PermissionError(f"该技能位于只读位置，禁止删除: {info.source}")
    if not info.source.exists():
        raise FileNotFoundError(f"路径不存在: {info.source}")
    try:
        info.source.resolve().relative_to(info.root.resolve())
    except ValueError:
        raise PermissionError(f"路径不在技能根目录下，拒绝删除: {info.source}")
    from send2trash import send2trash
    send2trash(str(info.source))


def open_in_explorer(path: Path) -> None:
    try:
        os.startfile(str(path))  # type: ignore[attr-defined]
    except Exception:
        subprocess.run(["explorer", str(path)], check=False, creationflags=_NO_WINDOW)
