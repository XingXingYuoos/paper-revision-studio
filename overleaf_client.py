"""Pure-stdlib Overleaf MCP HTTP JSON-RPC client for Paper Revision Studio.

Communicates with an Overleaf MCP Streamable HTTP endpoint over HTTPS with
CookieJar + Mcp-Session-Id persistence, keeping credentials strictly server-side
(never exposed to the browser).
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import re
import ssl
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def load_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


class OverleafMCPError(RuntimeError):
    pass


_SNAPSHOT_ERROR_RE = re.compile(
    r"(?:\b(?:error|failed|failure|denied|forbidden|unauthorized|exception|invalid|unable\s+to|cannot|not\s+found|timed?\s*out)\b|"
    r"失败|错误|拒绝|未找到|无法|异常|超时)",
    re.I,
)
_SNAPSHOT_CONFIRM_RE = re.compile(
    r"(?:\b(?:created|saved|labeled|labelled|ok|success|succeeded|snapshot)\b|"
    r"\b(?:version|id|label)\s*(?:#|:|=|\s)\s*[A-Za-z0-9_-]+|"
    r"已创建|已保存|已标记|创建成功|保存成功|快照成功)",
    re.I,
)


def validate_snapshot_response(raw: Any) -> str:
    """Strictly validate Overleaf `create_version` response semantics.

    Rejects None, non-string, empty/whitespace responses, error payloads, and
    ambiguous payloads that do not provide protocol-level confirmation of snapshot
    creation. Raises OverleafMCPError on any unconfirmed/invalid/error response.
    """
    if not isinstance(raw, str):
        raise OverleafMCPError(
            f"Overleaf create_version 返回非文本响应（type={type(raw).__name__}），无法确认快照已创建。"
        )
    text = raw.strip()
    if not text:
        raise OverleafMCPError("Overleaf create_version 返回空响应，无法确认历史快照已创建。")

    # Try JSON payload semantics first
    if text[0] in ("{", "[", '"') or text.lower() in ("null", "true", "false") or re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        else:
            if parsed is None or parsed is False or parsed == "" or parsed == [] or parsed == {}:
                raise OverleafMCPError(f"Overleaf create_version 返回无效/空 JSON 结果：{text[:120]}")
            if isinstance(parsed, dict):
                if parsed.get("error") or parsed.get("isError") is True:
                    raise OverleafMCPError(f"Overleaf create_version 返回错误：{text[:200]}")
                if parsed.get("ok") is False or parsed.get("success") is False:
                    raise OverleafMCPError(f"Overleaf create_version 返回未成功状态：{text[:200]}")
                status_val = str(parsed.get("status", "")).strip().lower()
                if status_val in ("error", "failed", "failure", "denied", "rejected", "skipped"):
                    raise OverleafMCPError(f"Overleaf create_version 返回失败状态 ({status_val})：{text[:200]}")
                has_confirm_field = (
                    parsed.get("ok") is True
                    or parsed.get("success") is True
                    or status_val in ("ok", "success", "created", "saved", "labeled", "labelled")
                    or any(
                        parsed.get(k) not in (None, "", False) and bool(str(parsed.get(k)).strip())
                        for k in ("id", "version", "versionId", "labelId", "v")
                    )
                )
                if not has_confirm_field:
                    raise OverleafMCPError(
                        f"Overleaf create_version 响应缺少可验证的成功/版本标识字段，无法从协议确认快照成功：{text[:200]}"
                    )
                return text
            if isinstance(parsed, str):
                text = parsed.strip()
                if not text:
                    raise OverleafMCPError("Overleaf create_version 返回空字符串结果，无法确认历史快照已创建。")
            else:
                raise OverleafMCPError(
                    f"Overleaf create_version 返回无法识别的 JSON 类型，无法确认快照成功：{text[:120]}"
                )

    # Plain-text response validation
    if _SNAPSHOT_ERROR_RE.search(text):
        raise OverleafMCPError(f"Overleaf create_version 返回失败或错误消息：{text[:200]}")
    if not _SNAPSHOT_CONFIRM_RE.search(text):
        raise OverleafMCPError(
            f"Overleaf create_version 返回内容无法从协议明确确认快照已创建：{text[:200]}"
        )
    return text


class OverleafMCPClient:
    def __init__(self, env_file: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._req_id = 0
        self._session_id: str | None = None
        self._initialized = False
        self._cookie_jar = http.cookiejar.CookieJar()
        self._ssl_ctx = ssl.create_default_context()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._cookie_jar),
            urllib.request.HTTPSHandler(context=self._ssl_ctx),
        )

        file_env: dict[str, str] = {}
        root = Path(__file__).resolve().parent
        candidates: list[Path] = []
        if env_file:
            candidates.append(env_file)
        if os.environ.get("OVERLEAF_ENV_FILE"):
            candidates.append(Path(os.environ["OVERLEAF_ENV_FILE"]))
        candidates.extend([
            root / ".overleaf.env",
            root / ".env",
            Path.home() / ".config" / "paper-revision-studio" / "overleaf.env",
        ])
        for cand in candidates:
            if cand.is_file():
                file_env = load_env_file(cand)
                break

        self.mcp_url = (
            os.environ.get("OVERLEAF_MCP_URL")
            or file_env.get("OVERLEAF_MCP_URL", "")
        ).strip()
        self.token = (
            os.environ.get("OVERLEAF_TOKEN")
            or os.environ.get("OVERLEAF_MCP_TOKEN")
            or file_env.get("OVERLEAF_TOKEN")
            or file_env.get("OVERLEAF_MCP_TOKEN", "")
        ).strip()

        m = re.search(r"/project/([A-Za-z0-9_-]+)/mcp/?$", self.mcp_url)
        self.project_id = m.group(1) if m else ""
        explicit_url = (
            os.environ.get("OVERLEAF_PROJECT_URL")
            or file_env.get("OVERLEAF_PROJECT_URL", "")
        ).strip()
        if explicit_url:
            self.project_url = explicit_url
        elif self.mcp_url.rstrip("/").endswith("/mcp"):
            self.project_url = self.mcp_url.rstrip("/")[: -len("/mcp")]
        else:
            self.project_url = ""

    @property
    def configured(self) -> bool:
        return bool(self.mcp_url and self.token)

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _reset_session(self) -> None:
        self._session_id = None
        self._initialized = False
        self._cookie_jar.clear()

    def _post_raw(self, payload: dict[str, Any], timeout: int = 120) -> list[dict[str, Any]]:
        if not self.configured:
            raise OverleafMCPError(
                "未配置 Overleaf MCP 连接凭据（请参照 .env.example 创建 .overleaf.env，或设置 OVERLEAF_MCP_URL 与 OVERLEAF_TOKEN）。"
            )

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {self.token}",
            "User-Agent": "Paper-Revision-Studio/2.0.2",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id

        req = urllib.request.Request(self.mcp_url, data=body, headers=headers, method="POST")
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
                if sid:
                    self._session_id = sid
                status = resp.status
                ctype = (resp.headers.get("Content-Type") or "").lower()
                raw_text = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            raise OverleafMCPError(f"Overleaf MCP HTTP {exc.code}: {err_body}") from exc
        except Exception as exc:
            raise OverleafMCPError(f"连接 Overleaf 失败: {exc}") from exc

        if status == 202 or not raw_text.strip():
            return []

        if "text/event-stream" in ctype:
            messages: list[dict[str, Any]] = []
            for event in re.split(r"\r?\n\r?\n", raw_text):
                data_lines = [
                    ln[5:].lstrip()
                    for ln in event.splitlines()
                    if ln.startswith("data:")
                ]
                if not data_lines:
                    continue
                chunk = "\n".join(data_lines).strip()
                if not chunk or chunk == "[DONE]":
                    continue
                try:
                    parsed = json.loads(chunk)
                    if isinstance(parsed, dict):
                        messages.append(parsed)
                except json.JSONDecodeError:
                    continue
            return messages

        parsed = json.loads(raw_text)
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, dict)]
        if isinstance(parsed, dict):
            return [parsed]
        return []

    def _ensure_initialized(self) -> None:
        if self._initialized and self._session_id:
            return
        self._reset_session()
        init_req = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "paper-revision-studio", "version": "2.0.2"},
            },
        }
        msgs = self._post_raw(init_req, timeout=30)
        if not msgs:
            raise OverleafMCPError("Overleaf MCP initialize 未返回响应。")
        for m in msgs:
            if "error" in m:
                raise OverleafMCPError(f"Overleaf 初始化失败: {m['error']}")
        notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        try:
            self._post_raw(notif, timeout=15)
        except OverleafMCPError:
            pass
        self._initialized = True

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None, timeout: int = 120) -> str:
        with self._lock:
            last_err: Exception | None = None
            for attempt in range(2):
                try:
                    self._ensure_initialized()
                    req = {
                        "jsonrpc": "2.0",
                        "id": self._next_id(),
                        "method": "tools/call",
                        "params": {"name": name, "arguments": arguments or {}},
                    }
                    msgs = self._post_raw(req, timeout=timeout)
                    if not msgs:
                        raise OverleafMCPError(
                            f"Overleaf 工具 {name} 未返回有效的 JSON-RPC 响应（空响应或 202 无消息）。"
                        )
                    msg = msgs[-1]
                    if "error" in msg:
                        raise OverleafMCPError(f"MCP tool {name} error: {msg['error']}")
                    if "result" not in msg or not isinstance(msg["result"], dict):
                        raise OverleafMCPError(f"Overleaf 工具 {name} 响应缺少有效的 result 对象。")
                    res = msg["result"]
                    is_err = bool(res.get("isError"))
                    content = res.get("content") or []
                    parts = [
                        c.get("text", "")
                        for c in content
                        if isinstance(c, dict) and c.get("type") == "text"
                    ]
                    joined = "\n".join(parts)
                    if is_err:
                        raise OverleafMCPError(f"Overleaf 工具 {name} 返回错误: {joined[:600]}")
                    return joined
                except OverleafMCPError as exc:
                    last_err = exc
                    if attempt == 0 and any(k in str(exc) for k in ("HTTP 400", "HTTP 403", "HTTP 404", "session")):
                        self._reset_session()
                        continue
                    raise
            raise OverleafMCPError(str(last_err))

    def read_file(self, path: str = "main.tex") -> str:
        return self.call_tool("read_file", {"path": path}, timeout=60)

    def write_file(self, path: str, content: str, track_changes: bool = False) -> str:
        args: dict[str, Any] = {"path": path, "content": content}
        if track_changes:
            args["trackChanges"] = True
        return self.call_tool("write_file", args, timeout=60)

    def edit_file(self, path: str, old_string: str, new_string: str, track_changes: bool = False) -> str:
        args: dict[str, Any] = {
            "path": path,
            "oldString": old_string,
            "newString": new_string,
        }
        if track_changes:
            args["trackChanges"] = True
        return self.call_tool("edit_file", args, timeout=60)

    def create_version(self, comment: str) -> str:
        raw = self.call_tool("create_version", {"comment": comment}, timeout=30)
        return validate_snapshot_response(raw)

    def compile_project(self) -> dict[str, Any]:
        raw = self.call_tool("compile", {}, timeout=180)
        parsed = self._parse_kv_or_json(raw)
        parsed["raw"] = raw
        return parsed

    def get_compile_log(self, build_id: str, clsi_server_id: str = "") -> str:
        args: dict[str, Any] = {"buildId": build_id}
        if clsi_server_id:
            args["clsiServerId"] = clsi_server_id
        return self.call_tool("get_compile_log", args, timeout=60)

    def get_output_file_link(self, build_id: str, clsi_server_id: str = "", file: str = "output.pdf") -> str:
        args: dict[str, Any] = {"buildId": build_id, "file": file}
        if clsi_server_id:
            args["clsiServerId"] = clsi_server_id
        raw = self.call_tool("get_output_file_link", args, timeout=45)
        m = re.search(r"https?://\S+", raw)
        return m.group(0).rstrip('",\' )') if m else raw.strip()

    def download_pdf(self, url: str, dest: Path) -> int:
        req = urllib.request.Request(url, headers={"User-Agent": "Paper-Revision-Studio/2.0.2"})
        with urllib.request.urlopen(req, context=self._ssl_ctx, timeout=90) as resp:
            data = resp.read()
        tmp = dest.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
        return len(data)

    @staticmethod
    def _parse_kv_or_json(text: str) -> dict[str, Any]:
        t = text.strip()
        try:
            obj = json.loads(t)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
        out: dict[str, Any] = {}
        for key in ("status", "buildId", "clsiServerId"):
            m = re.search(rf'"{key}"\s*:\s*"([^"]+)"|{key}\s*[:=]\s*([^\s,\n]+)', t)
            if m:
                out[key] = m.group(1) or m.group(2)
        return out
