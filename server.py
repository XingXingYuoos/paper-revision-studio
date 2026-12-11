"""Paper Revision Studio — Local Three-Pane LaTeX Revision Server & Optional Overleaf MCP Bridge.

Zero third-party dependencies (Python 3.10+ standard library only).
Provides:
  - Static Three-Pane Revision Studio UI + self-hosted SIL OFL fonts
  - Strict Host header allowlist on ALL endpoints (GET/POST/OPTIONS) to defend against DNS rebinding
    (defaults to loopback hosts; explicit reverse-proxy hosts configurable via --allowed-hosts / ALLOWED_HOSTS)
  - Defense-in-depth CSRF protection on all POST endpoints
    (strict Content-Type: application/json + Origin / Sec-Fetch-Site / Referer checks)
  - Atomic JSON state persistence (state.json + state.previous.json)
  - Backup export/import (JSON)
  - Optional server-side Overleaf MCP Streamable HTTP integration with strict fail-closed
    snapshot confirmation validation before any cloud write
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import threading
import time
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from overleaf_client import OverleafMCPClient, OverleafMCPError, validate_snapshot_response

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
FONTS_DIR = ROOT / "fonts"
DATA_DIR = ROOT / "data"

APP_VERSION = "2.0.2"
VALID_STATUSES = {"unchanged", "pending", "approved", "needs_work", "pushed"}
MAX_BODY_BYTES = 8 * 1024 * 1024
DEFAULT_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def local_stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def safe_filename_slug(name: str, fallback: str = "paper-revision") -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", (name or "").strip()).strip("-").lower()
    return slug[:40] or fallback


def parse_host_header(raw_host: str) -> tuple[str, int | None] | None:
    """Parse and validate an HTTP Host header into (normalized_hostname, optional_port)."""
    s = (raw_host or "").strip()
    if not s or any(ch in s for ch in (" ", "\t", "\r", "\n", "/", "\\", "@", "?", "#")):
        return None
    if s.startswith("["):
        m = re.fullmatch(r"(\[[0-9a-fA-F:]+\])(?::(\d{1,5}))?", s)
        if not m:
            return None
        hostname = m.group(1).lower()
        port_s = m.group(2)
    else:
        m = re.fullmatch(r"([A-Za-z0-9.-]+)(?::(\d{1,5}))?", s)
        if not m:
            return None
        hostname = m.group(1).lower().rstrip(".")
        if not hostname or ".." in hostname:
            return None
        port_s = m.group(2)
    port: int | None = None
    if port_s is not None:
        port = int(port_s)
        if port < 1 or port > 65535:
            return None
    return hostname, port


def build_allowed_hosts(bind_host: str, explicit_hosts: str = "") -> tuple[set[str], set[tuple[str, int]]]:
    """Build strict Host allowlists: (any_port_hostnames, exact_host_port_pairs).

    Loopback hosts (127.0.0.1, localhost, [::1]) are always permitted so local access,
    SSH port forwarding, and Docker loopback port publishing work cleanly.
    Wildcard '*' entries are explicitly ignored to preserve DNS rebinding protection.
    """
    any_port: set[str] = set(DEFAULT_LOOPBACK_HOSTS)
    exact_pairs: set[tuple[str, int]] = set()

    bh = (bind_host or "").strip().lower()
    if bh and bh not in ("0.0.0.0", "::", "[::]", ""):
        norm_bh = f"[{bh}]" if (":" in bh and not bh.startswith("[")) else bh
        parsed = parse_host_header(norm_bh)
        if parsed:
            any_port.add(parsed[0])

    for raw_item in (explicit_hosts or "").split(","):
        item = raw_item.strip()
        if not item:
            continue
        if "*" in item:
            print(
                f"[Paper Revision Studio] Warning: wildcard ALLOWED_HOSTS entry {item!r} is ignored for DNS rebinding protection.",
                flush=True,
            )
            continue
        parsed = parse_host_header(item)
        if not parsed:
            print(f"[Paper Revision Studio] Warning: ignoring malformed ALLOWED_HOSTS entry {item!r}.", flush=True)
            continue
        hname, hport = parsed
        if hport is None:
            any_port.add(hname)
        else:
            exact_pairs.add((hname, hport))
    return any_port, exact_pairs


def is_host_allowed(raw_host: str, any_port: set[str], exact_pairs: set[tuple[str, int]]) -> bool:
    parsed = parse_host_header(raw_host)
    if parsed is None:
        return False
    hname, hport = parsed
    if hname in any_port:
        return True
    if hport is not None and (hname, hport) in exact_pairs:
        return True
    return False


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def parse_compile_log(log_text: str) -> dict[str, Any]:
    pages = None
    m_pages = re.search(r"Output written on [^\(]+\((\d+)\s+page", log_text)
    if m_pages:
        pages = int(m_pages.group(1))
    errors: list[str] = []
    warnings: list[str] = []
    lines = log_text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("! "):
            ctx = line
            if i + 1 < len(lines) and lines[i + 1].strip():
                ctx += " | " + lines[i + 1].strip()
            errors.append(ctx[:240])
        elif (
            "LaTeX Warning:" in line
            or "Undefined control sequence" in line
            or "Package natbib Warning:" in line
        ):
            warnings.append(line.strip()[:220])
    return {
        "pages": pages,
        "errorCount": len(errors),
        "warningCount": len(warnings),
        "errors": errors[:20],
        "warnings": warnings[:25],
        "logTail": "\n".join(lines[-120:]),
    }


class WorkbenchStore:
    def __init__(self, data_dir: Path, overleaf: OverleafMCPClient) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.manuscript_path = self.data_dir / "manuscript.json"
        self.state_path = self.data_dir / "state.json"
        self.prev_state_path = self.data_dir / "state.previous.json"
        self.history_path = self.data_dir / "push_history.json"
        self.live_tex_path = self.data_dir / "live_main.tex"
        self.latest_pdf_path = self.data_dir / "latest_output.pdf"
        self.overleaf = overleaf
        self._lock = threading.RLock()
        self.manuscript = self._load_manuscript()
        self.state = self._load_or_init_state()
        self.history = self._load_history()

    def _load_manuscript(self) -> dict[str, Any]:
        if not self.manuscript_path.is_file():
            raise FileNotFoundError(
                f"Missing manuscript file: {self.manuscript_path}. "
                "Run examples/demo_paper/build_demo_data.py or import_tex.py to generate it."
            )
        return json.loads(self.manuscript_path.read_text(encoding="utf-8"))

    def reload_manuscript(self) -> dict[str, Any]:
        with self._lock:
            self.manuscript = self._load_manuscript()
            self._reconcile_state_with_manuscript()
            return self.manuscript

    def _default_item_state(self, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "pending" if item.get("hasProposal") else "unchanged",
            "orig_zh": "",
            "rev_zh": item.get("rev_zh", ""),
            "rev_en": item.get("rev_en", ""),
            "zhNeedsEnSync": False,
            "zhEditedAt": "",
            "enSyncedAt": "",
            "ownerNote": "",
            "pushedEn": "",
            "pushedAt": "",
            "updatedAt": "",
        }

    def _load_or_init_state(self) -> dict[str, Any]:
        if self.state_path.is_file():
            try:
                st = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(st, dict) and isinstance(st.get("items"), dict):
                    self.state = st
                    self._reconcile_state_with_manuscript()
                    return self.state
            except Exception:
                pass
        st = {
            "schema": "paper-revision-state-v2",
            "updatedAt": utc_now(),
            "lastSyncedAt": "",
            "lastCompile": None,
            "items": {
                it["id"]: self._default_item_state(it)
                for it in self.manuscript.get("items", [])
            },
        }
        atomic_write_json(self.state_path, st)
        return st

    def _reconcile_state_with_manuscript(self) -> None:
        items_map = self.state.setdefault("items", {})
        changed = False
        for it in self.manuscript.get("items", []):
            iid = it["id"]
            if iid not in items_map:
                items_map[iid] = self._default_item_state(it)
                changed = True
            else:
                rec = items_map[iid]
                if rec.get("status") not in VALID_STATUSES:
                    rec["status"] = "pending" if it.get("hasProposal") else "unchanged"
                    changed = True
                for k, default_v in (
                    ("orig_zh", ""),
                    ("rev_zh", it.get("rev_zh", "")),
                    ("rev_en", it.get("rev_en", "")),
                    ("zhNeedsEnSync", False),
                    ("zhEditedAt", ""),
                    ("enSyncedAt", ""),
                    ("ownerNote", ""),
                    ("pushedEn", ""),
                    ("pushedAt", ""),
                    ("updatedAt", ""),
                ):
                    if k not in rec:
                        rec[k] = default_v
                        changed = True
        if changed:
            atomic_write_json(self.state_path, self.state)

    def _load_history(self) -> list[dict[str, Any]]:
        if self.history_path.is_file():
            try:
                data = json.loads(self.history_path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data
            except Exception:
                pass
        return []

    def _save_state_locked(self) -> None:
        if self.state_path.is_file():
            try:
                self.prev_state_path.write_bytes(self.state_path.read_bytes())
            except Exception:
                pass
        self.state["updatedAt"] = utc_now()
        atomic_write_json(self.state_path, self.state)

    def get_bootstrap(self) -> dict[str, Any]:
        with self._lock:
            return {
                "version": APP_VERSION,
                "manuscript": self.manuscript,
                "state": self.state,
                "pushHistory": self.history[:30],
                "overleaf": {
                    "configured": self.overleaf.configured,
                    "projectId": self.overleaf.project_id,
                    "projectUrl": self.overleaf.project_url,
                    "hasCachedPdf": self.latest_pdf_path.is_file(),
                    "pdfUpdatedAt": (
                        datetime.fromtimestamp(self.latest_pdf_path.stat().st_mtime, tz=timezone.utc)
                        .isoformat(timespec="seconds")
                        .replace("+00:00", "Z")
                        if self.latest_pdf_path.is_file()
                        else ""
                    ),
                },
            }

    def update_state(self, incoming: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            inc_items = incoming.get("items")
            if not isinstance(inc_items, dict):
                raise ValueError("Missing 'items' object in state payload.")
            valid_ids = {it["id"] for it in self.manuscript.get("items", [])}
            cur_items = self.state.setdefault("items", {})
            now = utc_now()
            for iid, patch in inc_items.items():
                if iid not in valid_ids or not isinstance(patch, dict):
                    continue
                rec = cur_items.setdefault(iid, {
                    "status": "unchanged",
                    "orig_zh": "",
                    "rev_zh": "",
                    "rev_en": "",
                    "zhNeedsEnSync": False,
                    "zhEditedAt": "",
                    "enSyncedAt": "",
                    "ownerNote": "",
                    "pushedEn": "",
                    "pushedAt": "",
                    "updatedAt": "",
                })
                if "status" in patch and patch["status"] in VALID_STATUSES:
                    rec["status"] = patch["status"]
                for field in ("orig_zh", "rev_zh", "rev_en", "ownerNote", "zhEditedAt", "enSyncedAt"):
                    if field in patch and isinstance(patch[field], str):
                        if len(patch[field]) > 250000:
                            raise ValueError(f"Field {field} exceeds max length.")
                        rec[field] = patch[field]
                if "zhNeedsEnSync" in patch and isinstance(patch["zhNeedsEnSync"], bool):
                    rec["zhNeedsEnSync"] = patch["zhNeedsEnSync"]
                rec["updatedAt"] = now
            self._save_state_locked()
            return {"ok": True, "updatedAt": self.state["updatedAt"]}

    def import_backup(self, backup: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(backup, dict) or not isinstance(backup.get("state"), dict):
            raise ValueError("无效的备份文件格式。")
        return self.update_state(backup["state"])

    def _compute_anchor_status(self, live_tex_norm: str) -> dict[str, str]:
        out: dict[str, str] = {}
        cur_items = self.state.get("items", {})
        for it in self.manuscript.get("items", []):
            iid = it["id"]
            rec = cur_items.get(iid, {})
            orig = it["orig_en"].replace("\r\n", "\n")
            rev = (rec.get("rev_en") or it["rev_en"]).replace("\r\n", "\n")
            pushed = (rec.get("pushedEn") or "").replace("\r\n", "\n")
            if rev != orig and live_tex_norm.count(rev) == 1:
                out[iid] = "already_applied"
            elif pushed and live_tex_norm.count(pushed) == 1:
                out[iid] = "ready_repush"
            elif live_tex_norm.count(orig) == 1:
                out[iid] = "ready"
            else:
                out[iid] = "drifted"
        return out

    def sync_from_overleaf(self) -> dict[str, Any]:
        live_tex = self.overleaf.read_file(self.manuscript.get("texFile", "main.tex"))
        live_norm = live_tex.replace("\r\n", "\n")
        with self._lock:
            self.live_tex_path.write_text(live_tex, encoding="utf-8")
            anchor_status = self._compute_anchor_status(live_norm)
            self.state["lastSyncedAt"] = utc_now()
            self.state["anchorStatus"] = anchor_status
            self._save_state_locked()
            return {
                "ok": True,
                "lastSyncedAt": self.state["lastSyncedAt"],
                "charCount": len(live_tex),
                "lineCount": live_norm.count("\n") + 1,
                "anchorStatus": anchor_status,
            }

    def compile_only(self) -> dict[str, Any]:
        t0 = time.time()
        comp = self.overleaf.compile_project()
        build_id = comp.get("buildId", "")
        clsi_id = comp.get("clsiServerId", "")
        status = comp.get("status", "unknown")
        log_summary: dict[str, Any] = {
            "pages": None,
            "errorCount": 0,
            "warningCount": 0,
            "errors": [],
            "warnings": [],
            "logTail": "",
        }
        pdf_bytes = 0
        if build_id:
            try:
                log_text = self.overleaf.get_compile_log(build_id, clsi_id)
                log_summary = parse_compile_log(log_text)
            except Exception as exc:
                log_summary["warnings"].append(f"读取编译日志失败: {exc}")
            if status == "success":
                try:
                    pdf_url = self.overleaf.get_output_file_link(build_id, clsi_id, "output.pdf")
                    if pdf_url.startswith("http"):
                        pdf_bytes = self.overleaf.download_pdf(pdf_url, self.latest_pdf_path)
                except Exception as exc:
                    log_summary["warnings"].append(f"缓存最新 PDF 失败（仍可在 Overleaf 查看）: {exc}")

        result = {
            "ok": status == "success",
            "status": status,
            "buildId": build_id,
            "clsiServerId": clsi_id,
            "elapsedSec": round(time.time() - t0, 1),
            "pdfBytes": pdf_bytes,
            "hasCachedPdf": self.latest_pdf_path.is_file(),
            "compiledAt": utc_now(),
            **log_summary,
        }
        with self._lock:
            self.state["lastCompile"] = result
            self._save_state_locked()
        return result

    def push_to_overleaf(
        self,
        item_ids: list[str],
        track_changes: bool = False,
        version_comment: str = "",
        allow_skip_snapshot: bool = False,
    ) -> dict[str, Any]:
        if not item_ids:
            raise ValueError("请先勾选至少一条「已确认修改」的章节再推送。")

        with self._lock:
            items_by_id = {it["id"]: it for it in self.manuscript.get("items", [])}
            cur_items = self.state.get("items", {})
            plan: list[dict[str, Any]] = []
            for iid in item_ids:
                it = items_by_id.get(iid)
                if not it:
                    raise ValueError(f"未找到章节编号: {iid}")
                rec = cur_items.get(iid, {})
                target_en = (rec.get("rev_en") or it["rev_en"]).replace("\r\n", "\n")
                orig_en = it["orig_en"].replace("\r\n", "\n")
                pushed_en = (rec.get("pushedEn") or "").replace("\r\n", "\n")
                plan.append({
                    "id": iid,
                    "code": it["code"],
                    "title": it["title"],
                    "orig_en": orig_en,
                    "pushed_en": pushed_en,
                    "target_en": target_en,
                })

        tex_file = self.manuscript.get("texFile", "main.tex")
        live_tex = self.overleaf.read_file(tex_file)
        use_crlf = "\r\n" in live_tex
        live_norm = live_tex.replace("\r\n", "\n")

        # Validate every replacement BEFORE modifying Overleaf
        ops: list[tuple[dict[str, Any], str, str]] = []
        skipped: list[str] = []
        drifted: list[str] = []
        working_norm = live_norm

        for entry in plan:
            target = entry["target_en"]
            if working_norm.count(target) == 1 and target != entry["orig_en"]:
                skipped.append(entry["code"])
                continue
            anchor = ""
            if entry["pushed_en"] and working_norm.count(entry["pushed_en"]) == 1:
                anchor = entry["pushed_en"]
            elif working_norm.count(entry["orig_en"]) == 1:
                anchor = entry["orig_en"]
            else:
                drifted.append(f"{entry['code']}（{entry['title']}）")
                continue
            if anchor == target:
                skipped.append(entry["code"])
                continue
            working_norm = working_norm.replace(anchor, target, 1)
            ops.append((entry, anchor, target))

        if drifted:
            raise ValueError(
                f"以下章节在 Overleaf 最新 {tex_file} 中未找到唯一匹配锚点（可能已被手动修改），已中止推送以防覆写："
                + "、".join(drifted)
            )

        # Fail-closed pre-push version snapshot:
        # Must receive a non-empty, protocol-validated confirmation from create_version();
        # empty, invalid, unconfirmed, or error responses abort cloud writes unless allow_skip_snapshot=True.
        snap_note = version_comment.strip() or f"Before Revision Studio Push ({local_stamp()})"
        snapshot_ok = False
        snapshot_msg = ""
        if ops:
            try:
                raw_snap = self.overleaf.create_version(snap_note)
                snapshot_msg = validate_snapshot_response(raw_snap)
                snapshot_ok = True
            except Exception as exc:
                if not allow_skip_snapshot:
                    raise OverleafMCPError(
                        f"推送前未能确认 Overleaf 历史版本快照创建成功，已中止云端写入以保障可回滚（未改动 {tex_file}）：{exc}"
                    ) from exc
                snapshot_ok = False
                snapshot_msg = f"未确认历史快照（已按显式选项跳过）：{exc}"

            if track_changes:
                for entry, anchor, target in ops:
                    old_s = anchor.replace("\n", "\r\n") if use_crlf else anchor
                    new_s = target.replace("\n", "\r\n") if use_crlf else target
                    self.overleaf.edit_file(tex_file, old_s, new_s, track_changes=True)
            else:
                final_tex = working_norm.replace("\n", "\r\n") if use_crlf else working_norm
                self.overleaf.write_file(tex_file, final_tex, track_changes=False)
        else:
            snapshot_msg = "无待写入变更，跳过快照。"

        # Trigger Overleaf online compile & cache PDF
        compile_res = self.compile_only()

        # Persist pushed status + push history
        now = utc_now()
        applied_codes = [e["code"] for e, _, _ in ops]
        with self._lock:
            self.live_tex_path.write_text(
                working_norm.replace("\n", "\r\n") if use_crlf else working_norm,
                encoding="utf-8",
            )
            for entry in plan:
                rec = self.state["items"].setdefault(entry["id"], {})
                rec["status"] = "pushed"
                rec["pushedEn"] = entry["target_en"]
                rec["pushedAt"] = now
                rec["updatedAt"] = now
            self.state["lastSyncedAt"] = now
            self.state["anchorStatus"] = self._compute_anchor_status(working_norm)
            self._save_state_locked()

            hist_item = {
                "pushedAt": now,
                "localTime": local_stamp(),
                "appliedCodes": applied_codes,
                "skippedCodes": skipped,
                "trackChanges": bool(track_changes),
                "versionComment": snap_note,
                "snapshotOk": snapshot_ok,
                "snapshotMessage": snapshot_msg[:200],
                "compileStatus": compile_res.get("status"),
                "pages": compile_res.get("pages"),
                "errorCount": compile_res.get("errorCount", 0),
                "warningCount": compile_res.get("warningCount", 0),
                "buildId": compile_res.get("buildId", ""),
            }
            self.history.insert(0, hist_item)
            self.history = self.history[:40]
            atomic_write_json(self.history_path, self.history)

        return {
            "ok": True,
            "appliedCount": len(ops),
            "appliedCodes": applied_codes,
            "skippedCodes": skipped,
            "trackChanges": bool(track_changes),
            "snapshotOk": snapshot_ok,
            "snapshotMessage": snapshot_msg[:200],
            "compile": compile_res,
            "overleafUrl": self.overleaf.project_url,
            "state": self.state,
            "pushHistory": self.history[:30],
        }


def make_handler(
    store: WorkbenchStore,
    cors_origin: str = "",
    allowed_any_port_hosts: set[str] | None = None,
    allowed_exact_host_ports: set[tuple[str, int]] | None = None,
):
    normalized_cors = ""
    if cors_origin and cors_origin.strip() != "*":
        normalized_cors = cors_origin.strip().rstrip("/")
    any_port_hosts = set(allowed_any_port_hosts or DEFAULT_LOOPBACK_HOSTS)
    exact_host_ports = set(allowed_exact_host_ports or set())

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"[{local_stamp()}] {self.address_string()} {fmt % args}", flush=True)

        def _maybe_cors(self) -> None:
            if normalized_cors:
                self.send_header("Access-Control-Allow-Origin", normalized_cors)
                self.send_header("Vary", "Origin")

        def _validate_host(self) -> tuple[int, str] | None:
            """Enforce strict Host allowlist on ALL requests (GET/POST/OPTIONS) against DNS rebinding."""
            raw_host = (self.headers.get("Host") or "").strip()
            if not is_host_allowed(raw_host, any_port_hosts, exact_host_ports):
                return (
                    HTTPStatus.FORBIDDEN,
                    f"已拒绝未在允许列表中的 Host 头（DNS 重绑定防护）：{raw_host or '<missing>'}。"
                    "若通过反向代理访问，请在服务端显式配置 --allowed-hosts / ALLOWED_HOSTS。",
                )
            return None

        def _validate_write_request(self) -> tuple[int, str] | None:
            """Reject cross-origin simple POSTs (CSRF) and non-JSON Content-Types."""
            raw_ct = (self.headers.get("Content-Type") or "").strip()
            media_type = raw_ct.split(";", 1)[0].strip().lower()
            if media_type != "application/json":
                return (
                    HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                    "写接口仅接受 Content-Type: application/json（已拒绝非 JSON 或简单表单/纯文本请求）。",
                )

            # Host has already been validated by _validate_host() against the strict allowlist.
            host = (self.headers.get("Host") or "").strip().lower()
            allowed_origins: set[str] = {f"http://{host}", f"https://{host}"}
            if normalized_cors:
                allowed_origins.add(normalized_cors.lower())

            origin_hdr = (self.headers.get("Origin") or "").strip().rstrip("/").lower()
            sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if sfs and sfs not in ("same-origin", "none"):
                if not (normalized_cors and origin_hdr == normalized_cors.lower()):
                    return (
                        HTTPStatus.FORBIDDEN,
                        f"已拒绝跨站写请求（Sec-Fetch-Site={sfs}）。",
                    )

            if origin_hdr:
                if origin_hdr not in allowed_origins:
                    return (
                        HTTPStatus.FORBIDDEN,
                        f"已拒绝跨源写请求（Origin={origin_hdr} 与当前同源主机不匹配）。",
                    )
            else:
                ref_hdr = (self.headers.get("Referer") or "").strip()
                if ref_hdr:
                    ref_p = urlparse(ref_hdr)
                    if ref_p.scheme and ref_p.netloc:
                        ref_origin = f"{ref_p.scheme.lower()}://{ref_p.netloc.lower()}"
                        if ref_origin not in allowed_origins:
                            return (
                                HTTPStatus.FORBIDDEN,
                                f"已拒绝跨源写请求（Referer 来源 {ref_origin} 与当前同源主机不匹配）。",
                            )
            return None

        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self._maybe_cors()
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(
            self,
            data: bytes,
            ctype: str,
            cache: str = "no-cache",
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            self._maybe_cors()
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self) -> dict[str, Any]:
            cl = int(self.headers.get("Content-Length", "0"))
            if cl <= 0:
                return {}
            if cl > MAX_BODY_BYTES:
                raise ValueError("请求体过大。")
            raw = self.rfile.read(cl)
            obj = json.loads(raw.decode("utf-8"))
            if not isinstance(obj, dict):
                raise ValueError("JSON 请求体必须为对象。")
            return obj

        def do_OPTIONS(self) -> None:
            host_err = self._validate_host()
            if host_err is not None:
                status_code, msg = host_err
                self._send_json({"ok": False, "error": msg}, status_code)
                return
            self.send_response(HTTPStatus.NO_CONTENT)
            self._maybe_cors()
            if normalized_cors:
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            host_err = self._validate_host()
            if host_err is not None:
                status_code, msg = host_err
                self._send_json({"ok": False, "error": msg}, status_code)
                return

            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/health":
                self._send_json({
                    "ok": True,
                    "service": "paper-revision-studio",
                    "version": APP_VERSION,
                    "overleafConfigured": store.overleaf.configured,
                })
                return
            if path == "/api/bootstrap":
                self._send_json(store.get_bootstrap())
                return
            if path == "/api/export/backup":
                boot = store.get_bootstrap()
                slug = safe_filename_slug(boot["manuscript"].get("brandName", ""), "paper-revision")
                raw = json.dumps({
                    "exportedAt": utc_now(),
                    "schema": "paper-revision-backup-v2",
                    "state": boot["state"],
                    "pushHistory": boot["pushHistory"],
                }, ensure_ascii=False, indent=2).encode("utf-8")
                self._send_bytes(raw, "application/json; charset=utf-8", "no-store", {
                    "Content-Disposition": f'attachment; filename="{slug}-backup.json"'
                })
                return
            if path == "/api/overleaf/pdf":
                if not store.latest_pdf_path.is_file():
                    self._send_json(
                        {"ok": False, "error": "尚未缓存编译后的 PDF，请先配置 Overleaf 并点击编译或推送。"},
                        HTTPStatus.NOT_FOUND,
                    )
                    return
                slug = safe_filename_slug(store.manuscript.get("brandName", ""), "manuscript")
                self._send_bytes(
                    store.latest_pdf_path.read_bytes(),
                    "application/pdf",
                    "no-store",
                    {"Content-Disposition": f'inline; filename="{slug}_latest.pdf"'},
                )
                return
            if path == "/api/overleaf/tex":
                if not store.live_tex_path.is_file():
                    self._send_json(
                        {"ok": False, "error": "请先点击「同步 Overleaf」拉取最新 .tex 源码。"},
                        HTTPStatus.NOT_FOUND,
                    )
                    return
                self._send_bytes(
                    store.live_tex_path.read_bytes(),
                    "text/plain; charset=utf-8",
                    "no-store",
                )
                return

            # Self-hosted SIL OFL fonts
            if path.startswith("/fonts/"):
                rel = Path(path[len("/fonts/"):]).name
                fp = FONTS_DIR / rel
                if fp.is_file():
                    ctype = (
                        "font/woff2"
                        if fp.suffix == ".woff2"
                        else (mimetypes.guess_type(str(fp))[0] or "application/octet-stream")
                    )
                    self._send_bytes(fp.read_bytes(), ctype, "public, max-age=604800")
                    return
                self._send_json({"error": "font_not_found"}, HTTPStatus.NOT_FOUND)
                return

            # Static frontend files
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            if ".." in rel or "/" in rel:
                self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)
                return
            fp = STATIC_DIR / rel
            if fp.is_file():
                ctype = mimetypes.guess_type(str(fp))[0] or "application/octet-stream"
                if fp.suffix in (".html", ".css", ".js", ".svg"):
                    ctype += "; charset=utf-8"
                self._send_bytes(fp.read_bytes(), ctype, "no-cache")
                return
            self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            host_err = self._validate_host()
            if host_err is not None:
                status_code, msg = host_err
                self._send_json({"ok": False, "error": msg}, status_code)
                return

            guard_err = self._validate_write_request()
            if guard_err is not None:
                status_code, msg = guard_err
                self._send_json({"ok": False, "error": msg}, status_code)
                return

            parsed = urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json()
                if path == "/api/state":
                    self._send_json(store.update_state(body))
                    return
                if path == "/api/import/backup":
                    self._send_json(store.import_backup(body))
                    return
                if path == "/api/manuscript/reload":
                    store.reload_manuscript()
                    self._send_json(store.get_bootstrap())
                    return
                if path == "/api/overleaf/sync":
                    self._send_json(store.sync_from_overleaf())
                    return
                if path == "/api/overleaf/compile":
                    self._send_json(store.compile_only())
                    return
                if path == "/api/overleaf/push":
                    item_ids = body.get("itemIds")
                    if not isinstance(item_ids, list) or not all(isinstance(x, str) for x in item_ids):
                        raise ValueError("itemIds 必须为字符串列表。")
                    res = store.push_to_overleaf(
                        item_ids=item_ids,
                        track_changes=bool(body.get("trackChanges", False)),
                        version_comment=str(body.get("versionComment", "")),
                        allow_skip_snapshot=bool(body.get("allowSkipSnapshot", False)),
                    )
                    self._send_json(res)
                    return
                self._send_json({"ok": False, "error": "unknown_endpoint"}, HTTPStatus.NOT_FOUND)
            except (ValueError, OverleafMCPError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"ok": False, "error": f"服务器内部错误: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Paper Revision Studio Server")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "18092")))
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--env-file", type=Path, default=None)
    parser.add_argument(
        "--allowed-hosts",
        default=os.environ.get("ALLOWED_HOSTS", ""),
        help="Comma-separated extra allowed Host headers for reverse-proxy access (e.g. 'rev.example.com,rev2.example.com:8443'). Loopback hosts are allowed by default.",
    )
    parser.add_argument(
        "--cors-origin",
        default=os.environ.get("CORS_ORIGIN", ""),
        help="Optional single explicit allowed origin (wildcard '*' is ignored for CSRF safety)",
    )
    args = parser.parse_args()

    cors_origin = args.cors_origin.strip()
    if cors_origin == "*":
        print("[Paper Revision Studio] Warning: wildcard CORS_ORIGIN='*' is ignored for CSRF protection.", flush=True)
        cors_origin = ""

    any_port_hosts, exact_host_ports = build_allowed_hosts(args.host, args.allowed_hosts)
    overleaf = OverleafMCPClient(env_file=args.env_file)
    store = WorkbenchStore(args.data_dir, overleaf)
    server = ThreadingHTTPServer(
        (args.host, args.port),
        make_handler(
            store,
            cors_origin=cors_origin,
            allowed_any_port_hosts=any_port_hosts,
            allowed_exact_host_ports=exact_host_ports,
        ),
    )
    allowed_desc = sorted(any_port_hosts) + [f"{h}:{p}" for h, p in sorted(exact_host_ports)]
    print(
        f"[Paper Revision Studio v{APP_VERSION}] Serving http://{args.host}:{args.port} "
        f"(overleaf_configured={overleaf.configured}, project={overleaf.project_id or 'local-only'}, "
        f"allowed_hosts={allowed_desc})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
