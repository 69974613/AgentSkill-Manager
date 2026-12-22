# -*- coding: utf-8 -*-
"""Skill 详情翻译模块。

通道：本地 Ollama（默认，离线免费）→ OpenAI 兼容 API（兜底）。
不硬编码密钥：在线通道的 Key 留空时自动从工具箱的 FYUE角色卡工作台 读取 .fyue_key.json。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

CONFIG_PATH = Path.home() / ".skill_manager_translate.json"
CACHE_PATH = Path.home() / ".skill_manager_translate_cache.json"


def _candidate_fyue_keys() -> list[Path]:
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    home = Path.home()
    # 用相对/可移植写法：不写死任何人的盘符或安装目录。
    # 如你的 FYUE 放在别处，把它的 .fyue_key.json 路径加到这里即可。
    return [
        base.parent / "FYUE角色卡工作台" / ".fyue_key.json",
        home / "Desktop" / "工具箱" / "FYUE角色卡工作台" / ".fyue_key.json",
        home / ".fyue_key.json",
    ]


DEFAULT_CONFIG = {
    "backend": "auto",                       # auto | ollama | api
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "qwen3.5:9b",
    "api_url": "https://api.aisaibasi.icu/v1",
    "api_model": "[gemini-推荐-c]gemini-2.5-flash",
    "api_key": "",                           # 留空 → 自动读 FYUE
}

_CACHE_LIMIT = 400
_CHUNK_LIMIT = 2600
HTTP_TIMEOUT = 180
HTTP_TIMEOUT_API = 60

# 本机代理会把请求带偏（POST 零字节超时），统一走直连
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        if CONFIG_PATH.is_file():
            saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update({k: v for k, v in saved.items() if k in DEFAULT_CONFIG})
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict) -> None:
    clean = {k: str(cfg.get(k, DEFAULT_CONFIG[k])) for k in DEFAULT_CONFIG}
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)


def api_key(cfg: dict) -> str:
    key = str(cfg.get("api_key") or "").strip()
    if key:
        return key
    for p in _candidate_fyue_keys():
        try:
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8"))
                k = str(data.get("api_key") or "").strip()
                if k:
                    return k
        except (OSError, ValueError, AttributeError):
            continue
    return ""


# ---------------------------------------------------------------------------
# 通道探测
# ---------------------------------------------------------------------------


def _ollama_alive(cfg: dict) -> bool:
    url = str(cfg.get("ollama_url") or DEFAULT_CONFIG["ollama_url"]).rstrip("/") + "/api/tags"
    try:
        req = urllib.request.Request(url, method="GET")
        with _OPENER.open(req, timeout=3) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        names = [m.get("name", "") for m in data.get("models", [])]
        model = str(cfg.get("ollama_model") or "").lower()
        return bool(names) and (not model or any(model in n.lower() for n in names))
    except (OSError, ValueError, urllib.error.URLError):
        return False


def pick_backend(cfg: dict) -> str:
    """返回 'ollama' 或 'api'；auto 模式下本地可用就走本地。"""
    mode = str(cfg.get("backend") or "auto").lower()
    if mode == "ollama":
        return "ollama" if _ollama_alive(cfg) else "none"
    if mode == "api":
        return "api" if api_key(cfg) else "none"
    # auto：本地可用优先，否则切在线 API
    if _ollama_alive(cfg):
        return "ollama"
    return "api" if api_key(cfg) else "none"


def backend_label(backend: str) -> str:
    return {"ollama": "本地模型", "api": "在线 API", "none": "未配置"}.get(backend, backend)


def test_backend(cfg: dict) -> str:
    """实际发一条极短翻译请求，返回可读结果。"""
    backend = pick_backend(cfg)
    if backend == "none":
        return "没有可用通道：请启动 Ollama，或在翻译设置里填写 API Key。"
    try:
        out = _call(backend, "hello", "zh", cfg)
        return f"{backend_label(backend)} 可用 — 测试输出：{out[:60]}"
    except Exception as ex:
        return f"{backend_label(backend)} 连接失败：{ex}"


# ---------------------------------------------------------------------------
# 翻译
# ---------------------------------------------------------------------------


def detect_lang(text: str) -> str:
    """粗判语言：中文字符占比超过 8% 视为中文。"""
    if not text or not text.strip():
        return "zh"
    han = len(re.findall(r"[\u4e00-\u9fff]", text))
    return "zh" if han / max(1, len(text)) > 0.08 else "en"


def split_chunks(text: str, limit: int = _CHUNK_LIMIT) -> list[str]:
    """按行切块，尽量不切断 Markdown 代码块；超长单行再按字符切。"""
    lines = text.splitlines(keepends=True)
    chunks: list[str] = []
    cur = ""
    for line in lines:
        while len(line) > limit:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) > limit and cur:
            chunks.append(cur)
            cur = line
        else:
            cur += line
    if cur:
        chunks.append(cur)
    return chunks or [""]


def build_prompt(chunk: str, target: str) -> str:
    lang = "简体中文" if target == "zh" else "英文"
    return (
        f"你是技术文档翻译助手。请把下面的文本完整翻译成{lang}。\n"
        "要求：\n"
        "- 保留 Markdown 结构（标题、列表、代码块标记、链接、加粗）不变。\n"
        "- 代码块里的代码、命令、变量名、路径、URL、模型名、Skill 名称不翻译，原样保留。\n"
        "- 只输出译文，不要输出解释、注释、前后缀或“以下是翻译”之类的话。\n"
        "- 保持原有段落与换行。\n\n"
        "文本：\n---\n" + chunk + "\n---"
    )


def clean_translation(out: str, fallback: str) -> str:
    s = re.sub(r"<think>.*?</think>", "", out or "", flags=re.S | re.I).strip()
    m = re.match(r"^```(?:markdown|md|text)?\s*\n(.*?)\n```$", s, re.S | re.I)
    if m:
        s = m.group(1).strip()
    s = re.sub(r"^(?:翻译如下|译文[:：]?|以下是翻译[:：]?)\s*\n?", "", s, flags=re.I)
    s = re.sub(r"^\s*-{3,}\s*\n", "", s)
    s = re.sub(r"\n\s*-{3,}\s*$", "", s)
    return s.strip() or fallback


def _post_json(url: str, payload: dict, headers: dict | None = None,
               timeout: int = HTTP_TIMEOUT) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    h = {"Content-Type": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method="POST")
    with _OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _call(backend: str, text: str, target: str, cfg: dict) -> str:
    prompt = build_prompt(text, target)
    if backend == "ollama":
        url = str(cfg.get("ollama_url") or DEFAULT_CONFIG["ollama_url"]).rstrip("/") + "/api/chat"
        payload = {
            "model": cfg.get("ollama_model") or DEFAULT_CONFIG["ollama_model"],
            "stream": False,
            "think": False,
            "keep_alive": "30m",
            "messages": [{"role": "user", "content": prompt}],
            "options": {"temperature": 0.1, "num_ctx": 8192},
        }
        data = _post_json(url, payload)
        return str(data.get("message", {}).get("content") or "")
    key = api_key(cfg)
    if not key:
        raise RuntimeError("没有可用的 API Key（可启动 Ollama 或在设置里填写）")
    url = str(cfg.get("api_url") or DEFAULT_CONFIG["api_url"]).rstrip("/") + "/chat/completions"
    payload = {
        "model": cfg.get("api_model") or DEFAULT_CONFIG["api_model"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
    }
    data = _post_json(url, payload, headers={"Authorization": "Bearer " + key},
                      timeout=HTTP_TIMEOUT_API)
    return str(data.get("choices", [{}])[0].get("message", {}).get("content") or "")


def _cache_read() -> dict:
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _cache_write(cache: dict) -> None:
    while len(cache) > _CACHE_LIMIT:
        cache.pop(next(iter(cache)))
    try:
        tmp = CACHE_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, CACHE_PATH)
    except OSError:
        pass


def translate(text: str, target: str, cfg: dict | None = None,
              progress=None) -> tuple[str, str]:
    """翻译文本，返回 (译文, 使用的通道标识)。"""
    if not text or not text.strip():
        return text, "skip"
    if detect_lang(text) == target:
        return text, "skip"

    cfg = cfg or load_config()
    backend = pick_backend(cfg)
    if backend == "none":
        raise RuntimeError("没有可用的翻译通道：请启动 Ollama，或在翻译设置里填写 API Key。")
    auto = str(cfg.get("backend") or "auto") == "auto"

    def call(chunk: str) -> str:
        nonlocal backend
        try:
            return _call(backend, chunk, target, cfg)
        except Exception:
            if auto:
                alt = "api" if backend == "ollama" else "ollama"
                if alt == "api" and not api_key(cfg):
                    raise
                if alt == "ollama" and not _ollama_alive(cfg):
                    raise
                backend = alt
                return _call(backend, chunk, target, cfg)
            raise

    key = hashlib.sha256(
        (text + "\x00" + target + "\x00" + backend + "\x00" +
         str(cfg.get("ollama_model")) + str(cfg.get("api_model"))).encode("utf-8")
    ).hexdigest()
    cache = _cache_read()
    if key in cache:
        return str(cache[key]), backend + ":cache"

    chunks = split_chunks(text)
    out: list[str] = []
    for i, chunk in enumerate(chunks, 1):
        if progress:
            progress(i, len(chunks))
        out.append(clean_translation(call(chunk), chunk))
    result = "\n".join(out)
    cache[key] = result
    _cache_write(cache)
    return result, backend
