# -*- coding: utf-8 -*-
"""Agent Skill 工具箱 — 高清 PyQt5 WebEngine 桌面入口。

新增：
- 原生拖放 ZIP 压缩包或本地文件夹直接触发导入扫描
- UI 偏好持久化（/api/prefs）与「存为播放集」自动补收入库（/api/tools/collect_all）
- 修复带格式警告的 Skill 顺便启用时的 name_override 传递
"""
from __future__ import annotations

import json
import os
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "1")
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")

from PyQt5.QtCore import QObject, Qt, QUrl, pyqtSignal
from PyQt5.QtGui import QGuiApplication, QIcon
from PyQt5.QtWebEngineWidgets import QWebEngineView
from PyQt5.QtWidgets import QApplication, QFileDialog, QMainWindow

import core
import translator

# ---------------------------------------------------------------------------
# 资源路径与临时目录管理
# ---------------------------------------------------------------------------


def _resource_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent


RES_DIR = _resource_dir()
UI_DIR = RES_DIR / "ui"
ICON_PATH = RES_DIR / "skill_manager.ico"

_TEMP_CLONES: dict[str, Path] = {}
_TEMP_LOCK = threading.Lock()


def _cleanup_clone(session_id: str) -> None:
    if not session_id:
        return
    with _TEMP_LOCK:
        p = _TEMP_CLONES.pop(session_id, None)
    if p and p.exists():
        core.rmtree_force(p)


def _cleanup_all_clones() -> None:
    with _TEMP_LOCK:
        paths = list(_TEMP_CLONES.values())
        _TEMP_CLONES.clear()
    for p in paths:
        core.rmtree_force(p)


# ---------------------------------------------------------------------------
# Qt 主线程原生文件对话框桥接
# ---------------------------------------------------------------------------


class DialogBridge(QObject):
    pick_dir_sig = pyqtSignal(str, object)
    pick_file_sig = pyqtSignal(str, str, object)
    save_file_sig = pyqtSignal(str, str, str, object)

    def __init__(self, parent: QMainWindow):
        super().__init__(parent)
        self._win = parent
        self.pick_dir_sig.connect(self._on_pick_dir)
        self.pick_file_sig.connect(self._on_pick_file)
        self.save_file_sig.connect(self._on_save_file)

    def _on_pick_dir(self, title: str, box: dict) -> None:
        try:
            path = QFileDialog.getExistingDirectory(self._win, title)
            box["result"] = path or ""
        finally:
            box["event"].set()

    def _on_pick_file(self, title: str, file_filter: str, box: dict) -> None:
        try:
            path, _ = QFileDialog.getOpenFileName(self._win, title, str(Path.home()), file_filter)
            box["result"] = path or ""
        finally:
            box["event"].set()

    def _on_save_file(self, title: str, default_name: str, file_filter: str, box: dict) -> None:
        try:
            default_path = str(Path.home() / "Desktop" / default_name)
            path, _ = QFileDialog.getSaveFileName(self._win, title, default_path, file_filter)
            box["result"] = path or ""
        finally:
            box["event"].set()

    def pick_directory(self, title: str = "选择文件夹") -> str:
        box = {"event": threading.Event(), "result": ""}
        self.pick_dir_sig.emit(title, box)
        box["event"].wait()
        return str(box["result"])

    def pick_file(self, title: str, file_filter: str) -> str:
        box = {"event": threading.Event(), "result": ""}
        self.pick_file_sig.emit(title, file_filter, box)
        box["event"].wait()
        return str(box["result"])

    def save_file(self, title: str, default_name: str, file_filter: str) -> str:
        box = {"event": threading.Event(), "result": ""}
        self.save_file_sig.emit(title, default_name, file_filter, box)
        box["event"].wait()
        return str(box["result"])


# ---------------------------------------------------------------------------
# 本地 HTTP API 服务
# ---------------------------------------------------------------------------

MIME_MAP = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


def _serialize_state() -> dict:
    all_tools = core.get_all_tools()
    mods = core.scan_library()
    skills = core.scan_all(all_tools)
    categories = core.list_categories()
    playsets = core.list_playsets()

    tools_out = [
        {
            "key": t.key,
            "name": t.name,
            "short_name": t.short_name,
            "color": t.color,
            "writable": any(r.deletable for r in t.roots),
            "is_custom": t.is_custom,
            "roots": [str(r.path) for r in t.roots],
        }
        for t in all_tools
    ]

    writable_out = [t for t in tools_out if t["writable"]]

    mods_out = [
        {
            "mod_id": m.mod_id,
            "name": m.name,
            "description": m.description,
            "category": m.category,
            "source": str(m.source),
            "md_path": str(m.md_path),
            "source_url": m.source_url,
            "added_at": m.added_at,
            "valid": m.valid,
            "error": m.error,
            "size_kb": m.size_kb,
            "enabled_tools": sorted(m.enabled_tools),
        }
        for m in mods
    ]

    skills_out = [
        {
            "tool_key": s.tool_key,
            "tool_name": s.tool_name,
            "tool_color": s.tool_color,
            "name": s.name,
            "description": s.description,
            "source": str(s.source),
            "md_path": str(s.md_path),
            "root": str(s.root),
            "root_desc": s.root_desc,
            "deletable": s.deletable,
            "valid": s.valid,
            "error": s.error,
            "size_kb": s.size_kb,
        }
        for s in skills
    ]

    return {
        "tools": tools_out,
        "writable_tools": writable_out,
        "categories": categories,
        "mods": mods_out,
        "skills": skills_out,
        "playsets": playsets,
        "ui_prefs": core.get_ui_prefs(),
        "library_dir": str(core.LIBRARY_DIR),
    }


def make_handler(dialog_bridge: DialogBridge):
    class ApiHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            return

        def _send_json(self, data: dict, status: int = 200) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_file(self, path: Path) -> None:
            if not path.is_file():
                self.send_error(404, "Not Found")
                return
            raw = path.read_bytes()
            mime = MIME_MAP.get(path.suffix.lower(), "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            body = self.rfile.read(length).decode("utf-8", "replace")
            return json.loads(body) if body.strip() else {}

        def do_GET(self) -> None:
            p = urlparse(self.path).path
            try:
                if p in ("/", "/index.html"):
                    self._send_file(UI_DIR / "index.html")
                elif p == "/app.css":
                    self._send_file(UI_DIR / "app.css")
                elif p == "/app.js":
                    self._send_file(UI_DIR / "app.js")
                elif p == "/favicon.ico":
                    self._send_file(ICON_PATH)
                elif p == "/api/state":
                    self._send_json(_serialize_state())
                elif p == "/api/translate/config":
                    self._send_json(translator.load_config())
                else:
                    self.send_error(404, "Not Found")
            except Exception as ex:
                self._send_json({"error": str(ex)}, status=500)

        def do_POST(self) -> None:
            p = urlparse(self.path).path
            try:
                body = self._read_json()

                if p == "/api/prefs":
                    prefs = core.save_ui_prefs(body)
                    self._send_json({"ok": True, "ui_prefs": prefs})

                elif p == "/api/mods/toggle":
                    mod_id = str(body.get("mod_id") or "")
                    tool_key = str(body.get("tool_key") or "")
                    mod = next((m for m in core.scan_library() if m.mod_id == mod_id), None)
                    if mod is None:
                        raise FileNotFoundError(f"模组不存在: {mod_id}")
                    enabled = core.toggle_mod_in_tool(mod, tool_key)
                    tool = next((t for t in core.get_all_tools() if t.key == tool_key), None)
                    self._send_json({
                        "ok": True,
                        "enabled": enabled,
                        "tool_name": tool.name if tool else tool_key,
                    })

                elif p == "/api/mods/category":
                    core.set_mod_category(
                        str(body.get("mod_id") or ""),
                        str(body.get("category") or "未分类"),
                    )
                    self._send_json({"ok": True})

                elif p == "/api/mods/delete":
                    mod_id = str(body.get("mod_id") or "")
                    mod = next((m for m in core.scan_library() if m.mod_id == mod_id), None)
                    if mod is None:
                        raise FileNotFoundError(f"模组不存在: {mod_id}")
                    core.delete_library_mod(mod)
                    self._send_json({"ok": True})

                elif p == "/api/categories/add":
                    cats = core.add_category(str(body.get("name") or ""))
                    self._send_json({"ok": True, "categories": cats})

                # --- 自定义 AI 工具 & 自动补收入库 ---
                elif p == "/api/tools/add":
                    entry = core.add_custom_tool(
                        name=str(body.get("name") or ""),
                        path=str(body.get("path") or ""),
                        color=str(body.get("color") or "#6366F1"),
                        short_name=str(body.get("short_name") or ""),
                    )
                    self._send_json({"ok": True, "tool": entry})

                elif p == "/api/tools/remove":
                    core.remove_custom_tool(str(body.get("key") or ""))
                    self._send_json({"ok": True})

                elif p == "/api/tools/collect_all":
                    res = core.collect_tool_skills_to_library(str(body.get("tool_key") or ""))
                    self._send_json({"ok": True, **res})

                # --- 播放集方案 ---
                elif p == "/api/playsets/save":
                    ps = core.save_playset(
                        name=str(body.get("name") or ""),
                        mod_ids=list(body.get("mod_ids") or []),
                        description=str(body.get("description") or ""),
                        default_tool=str(body.get("default_tool") or ""),
                        playset_id=str(body.get("id") or ""),
                    )
                    self._send_json({"ok": True, "playset": ps})

                elif p == "/api/playsets/delete":
                    core.delete_playset(str(body.get("id") or ""))
                    self._send_json({"ok": True})

                elif p == "/api/playsets/apply":
                    res = core.apply_playset_to_tool(
                        playset_id=str(body.get("id") or ""),
                        tool_key=str(body.get("tool_key") or ""),
                        mode=str(body.get("mode") or "sync"),
                    )
                    self._send_json({"ok": True, **res})

                elif p == "/api/playsets/export":
                    pid = str(body.get("id") or "")
                    payload = core.export_playset_payload(pid)
                    safe_name = core.sanitize_folder_name(payload["name"]) + "_播放集.json"
                    chosen = dialog_bridge.save_file(
                        "导出播放集配置", safe_name, "JSON 配置文件 (*.json);;所有文件 (*.*)"
                    )
                    if chosen:
                        Path(chosen).write_text(
                            json.dumps(payload, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                    self._send_json({"ok": True, "saved_path": chosen})

                elif p == "/api/playsets/import_file":
                    chosen = dialog_bridge.pick_file(
                        "导入播放集 JSON", "JSON 配置文件 (*.json);;所有文件 (*.*)"
                    )
                    if not chosen:
                        self._send_json({"ok": True, "cancelled": True})
                    else:
                        data = json.loads(Path(chosen).read_text(encoding="utf-8"))
                        res = core.import_playset_payload(data)
                        self._send_json({"ok": True, "cancelled": False, **res})

                # --- 已装 Skill 操作 ---
                elif p == "/api/skills/delete":
                    targets = {str(Path(x).resolve()) for x in (body.get("paths") or [])}
                    deleted = 0
                    for info in core.scan_all():
                        if str(info.source.resolve()) in targets:
                            core.delete_skill(info)
                            deleted += 1
                    self._send_json({"ok": True, "deleted": deleted})

                elif p == "/api/skills/save_to_library":
                    src = Path(str(body.get("path") or ""))
                    dest = core.save_to_library(
                        src,
                        category=str(body.get("category") or "未分类"),
                        source_url=str(body.get("source_url") or ""),
                        overwrite=bool(body.get("overwrite", True)),
                    )
                    self._send_json({"ok": True, "dest": str(dest)})

                elif p == "/api/skills/copy_to_tools":
                    src = Path(str(body.get("path") or ""))
                    tool_keys = list(body.get("tool_keys") or [])
                    overwrite = bool(body.get("overwrite", True))
                    copied = 0
                    for tk in tool_keys:
                        core.install_skill(src, str(tk), overwrite=overwrite, name_override=src.name)
                        copied += 1
                    self._send_json({"ok": True, "copied": copied})

                elif p == "/api/skills/detail":
                    md_path = Path(str(body.get("md_path") or ""))
                    text = core.read_skill_body(md_path)
                    self._send_json({"ok": True, "body": text})

                elif p == "/api/skills/open_folder":
                    target = Path(str(body.get("path") or ""))
                    if not target.exists():
                        raise FileNotFoundError(f"目录不存在: {target}")
                    core.open_in_explorer(target)
                    self._send_json({"ok": True})

                # --- 创意工坊下载/扫描 ---
                elif p == "/api/workshop/discover":
                    mode = str(body.get("mode") or "github")
                    source = str(body.get("source") or "").strip()
                    session_id = ""
                    source_url = ""
                    if mode == "github":
                        tmp_root, scan_root = core.clone_github(source)
                        session_id = uuid.uuid4().hex
                        source_url = source
                        with _TEMP_LOCK:
                            _TEMP_CLONES[session_id] = tmp_root
                        found = core.discover_skills(scan_root)
                    elif mode == "zip":
                        tmp_root = core.extract_zip(Path(source))
                        session_id = uuid.uuid4().hex
                        source_url = f"zip:{Path(source).name}"
                        with _TEMP_LOCK:
                            _TEMP_CLONES[session_id] = tmp_root
                        found = core.discover_skills(tmp_root)
                    else:
                        found = core.discover_skills(Path(source))

                    items = [
                        {
                            "name": x["name"],
                            "description": x["description"],
                            "dir": str(x["dir"]),
                            "error": x["error"],
                            "size_kb": x["size_kb"],
                        }
                        for x in found
                    ]
                    self._send_json({
                        "ok": True,
                        "session_id": session_id,
                        "source_url": source_url,
                        "skills": items,
                    })

                elif p == "/api/workshop/import":
                    session_id = str(body.get("session_id") or "")
                    source_url = str(body.get("source_url") or "")
                    dirs = list(body.get("dirs") or [])
                    category = str(body.get("category") or "未分类")
                    enable_tools = list(body.get("enable_tools") or [])
                    overwrite = bool(body.get("overwrite", True))

                    imported = 0
                    try:
                        for d in dirs:
                            dest = core.save_to_library(
                                Path(str(d)),
                                category=category,
                                source_url=source_url,
                                overwrite=overwrite,
                            )
                            imported += 1
                            for tk in enable_tools:
                                core.install_skill(
                                    dest, str(tk), overwrite=True, name_override=dest.name
                                )
                    finally:
                        _cleanup_clone(session_id)

                    self._send_json({"ok": True, "imported": imported})

                elif p == "/api/workshop/cleanup":
                    _cleanup_clone(str(body.get("session_id") or ""))
                    self._send_json({"ok": True})

                # --- 翻译 ---
                elif p == "/api/translate/config":
                    translator.save_config(body)
                    self._send_json({"ok": True})

                elif p == "/api/translate/test":
                    msg = translator.test_backend(body)
                    self._send_json({"ok": True, "message": msg})

                elif p == "/api/translate/run":
                    text = str(body.get("text") or "")
                    target = str(body.get("target") or "zh")
                    translated, backend = translator.translate(text, target)
                    self._send_json({
                        "ok": True,
                        "translated": translated,
                        "backend": backend,
                        "backend_label": translator.backend_label(backend),
                    })

                # --- 原生对话框 ---
                elif p == "/api/dialog/pick_dir":
                    title = str(body.get("title") or "选择文件夹")
                    chosen = dialog_bridge.pick_directory(title)
                    self._send_json({"ok": True, "path": chosen})

                elif p == "/api/dialog/pick_zip":
                    chosen = dialog_bridge.pick_file(
                        "选择 Skill ZIP 压缩包", "ZIP 压缩包 (*.zip);;所有文件 (*.*)"
                    )
                    self._send_json({"ok": True, "path": chosen})

                elif p == "/api/dialog/save_md":
                    default_name = str(body.get("default_name") or "agent_skills.md")
                    content = str(body.get("content") or "")
                    chosen = dialog_bridge.save_file(
                        "导出 Skill 清单", default_name, "Markdown 文件 (*.md);;所有文件 (*.*)"
                    )
                    if chosen:
                        Path(chosen).write_text(content, encoding="utf-8")
                    self._send_json({"ok": True, "saved_path": chosen})

                else:
                    self.send_error(404, "Not Found")
            except Exception as ex:
                self._send_json({"error": str(ex)}, status=400)

    return ApiHandler


# ---------------------------------------------------------------------------
# 支持原生拖放 ZIP / 文件夹的 WebEngine 视图与主窗口
# ---------------------------------------------------------------------------


class DropWebEngineView(QWebEngineView):
    def __init__(self, parent: QMainWindow):
        super().__init__(parent)
        self.setAcceptDrops(True)

    @staticmethod
    def _extract_valid_drop_path(event) -> str:
        mime = event.mimeData()
        if not mime or not mime.hasUrls():
            return ""
        for u in mime.urls():
            if u.isLocalFile():
                p = Path(u.toLocalFile())
                if p.is_dir() or (p.is_file() and p.suffix.lower() == ".zip"):
                    return str(p)
        return ""

    def dragEnterEvent(self, event) -> None:
        if self._extract_valid_drop_path(event):
            event.acceptProposedAction()
            self.page().runJavaScript("window.__onDragState && window.__onDragState(true);")
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self._extract_valid_drop_path(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self.page().runJavaScript("window.__onDragState && window.__onDragState(false);")
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self.page().runJavaScript("window.__onDragState && window.__onDragState(false);")
        local_path = self._extract_valid_drop_path(event)
        if local_path:
            event.acceptProposedAction()
            payload = json.dumps(local_path, ensure_ascii=False)
            self.page().runJavaScript(f"window.__onNativeDrop && window.__onNativeDrop({payload});")
        else:
            event.ignore()


class SkillToolboxWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Agent Skill 工具箱 — 本地 MOD 创意工坊")
        self.resize(1300, 840)
        self.setMinimumSize(1000, 640)
        if ICON_PATH.is_file():
            self.setWindowIcon(QIcon(str(ICON_PATH)))

        self.bridge = DialogBridge(self)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.bridge))
        port = self.server.server_address[1]
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()

        self.web = DropWebEngineView(self)
        self.web.setContextMenuPolicy(Qt.NoContextMenu)
        self.web.setUrl(QUrl(f"http://127.0.0.1:{port}/"))
        self.setCentralWidget(self.web)

    def closeEvent(self, event) -> None:
        try:
            self.server.shutdown()
            self.server.server_close()
        except Exception:
            pass
        _cleanup_all_clones()
        super().closeEvent(event)


def main() -> None:
    try:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except Exception:
        pass

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName("Agent Skill 工具箱")
    if ICON_PATH.is_file():
        app.setWindowIcon(QIcon(str(ICON_PATH)))

    win = SkillToolboxWindow()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
