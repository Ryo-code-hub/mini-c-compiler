"""轻量本地 Web 演示界面（成员 D）。

实现选型
--------
需求只要求「极简 Web 演示」，并且**零额外依赖**能离线运行最重要，因此这里用
标准库 ``http.server`` 起一个只监听本机的小服务，配一张单页 HTML + 原生 JS：

- 后端：``ThreadingHTTPServer`` + JSON API（编译、读规则、列示例）
- 前端：``src/web/index.html``，分 Tab 展示 Token 表、AST 图、DFA 图、
  原始/优化后 LLVM IR、运行输出与编译报告
- 语义：所有编译产物都经过 ``src.pipeline.compile_source``，与 CLI 完全同一条
  路径，Web 只是 CLI 的薄封装（需求 3 的原话）。

这样做的代价是页面没有热更新、模板能力弱；收益是 ``python -m src.cli web``
即可演示，不要求全组再装 Streamlit。
"""

from __future__ import annotations

import base64
import json
import mimetypes
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import pipeline

WEB_ROOT = Path(__file__).resolve().parent
STATIC_DIR = WEB_ROOT / "web"
INDEX_FILE = STATIC_DIR / "index.html"
EXAMPLES_DIR = pipeline.PROJECT_ROOT / "examples"
RULES_DIR = pipeline.PROJECT_ROOT / "rules"
WEB_OUTPUT_DIR = pipeline.PROJECT_ROOT / "output" / "web"

MAX_BODY_BYTES = 4 * 1024 * 1024  # 4 MB，防止误传大文件

_IMAGE_MIME = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _as_data_url(path: Path) -> str:
    """把图片读成 data URL，前端无需再发一次请求。"""
    mime = _IMAGE_MIME.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}"


def _read_text(path: Path, limit: int = 2_000_000) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    return text[:limit]


def _collect_images(result: pipeline.CompileResult) -> dict[str, str]:
    images: dict[str, str] = {}
    for key, path in result.images.items():
        if path.exists() and path.suffix.lower() in _IMAGE_MIME:
            try:
                images[key] = _as_data_url(path)
            except OSError:
                continue
    return images


def _error_payload(exc: Exception, stage: str = "") -> dict[str, Any]:
    return {
        "ok": False,
        "stage": getattr(exc, "stage", stage),
        "message": getattr(exc, "message", str(exc)),
        "line": getattr(exc, "line", None),
        "col": getattr(exc, "col", None),
        "formatted": exc.format() if isinstance(exc, pipeline.CompileError) else f"内部错误：{exc}",
    }


# ---------------------------------------------------------------------------
# 请求处理
# ---------------------------------------------------------------------------

class DemoRequestHandler(BaseHTTPRequestHandler):
    server_version = "miniC-Compiler/0.1"
    protocol_version = "HTTP/1.1"

    # ---- 基础输出 ----

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self._send_json({"ok": False, "error": "文件不存在"}, HTTPStatus.NOT_FOUND)
            return
        body = path.read_bytes()
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix == ".html":
            mime = "text/html; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401 - 精简日志
        print(f"[web] {self.address_string()} {fmt % args}")

    # ---- GET ----

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        route = self.path.split("?", 1)[0]
        if route in {"/", "/index.html"}:
            self._send_file(INDEX_FILE)
        elif route == "/api/health":
            self._handle_health()
        elif route == "/api/rules":
            self._handle_rules()
        elif route == "/api/examples":
            self._handle_examples()
        else:
            self._send_json({"ok": False, "error": f"未知路径 {route}"}, HTTPStatus.NOT_FOUND)

    def _handle_health(self) -> None:
        checks = pipeline.probe_environment()
        ready = sum(1 for check in checks if check["ok"])
        self._send_json(
            {
                "ok": True,
                "ready": ready,
                "total": len(checks),
                "checks": checks,
            }
        )

    def _handle_rules(self) -> None:
        lexer_path = RULES_DIR / "minic.lex"
        parser_path = RULES_DIR / "minic.cfg"
        self._send_json(
            {
                "ok": True,
                "lexer": {
                    "path": str(lexer_path),
                    "exists": lexer_path.exists(),
                    "content": _read_text(lexer_path),
                },
                "parser": {
                    "path": str(parser_path),
                    "exists": parser_path.exists(),
                    "content": _read_text(parser_path),
                },
            }
        )

    def _handle_examples(self) -> None:
        examples = []
        if EXAMPLES_DIR.exists():
            for path in sorted(EXAMPLES_DIR.glob("*.minic")):
                examples.append({"name": path.name, "source": _read_text(path, 200_000)})
        self._send_json({"ok": True, "examples": examples})

    # ---- POST ----

    def do_POST(self) -> None:  # noqa: N802
        route = self.path.split("?", 1)[0]
        if route != "/api/compile":
            self._send_json({"ok": False, "error": f"未知路径 {route}"}, HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._send_json({"ok": False, "error": "请求体为空"}, HTTPStatus.BAD_REQUEST)
            return
        if length > MAX_BODY_BYTES:
            self._send_json({"ok": False, "error": "源码过大（>4MB）"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "请求体不是合法 JSON"}, HTTPStatus.BAD_REQUEST)
            return
        if not isinstance(payload, dict):
            self._send_json({"ok": False, "error": "请求体必须是 JSON 对象"}, HTTPStatus.BAD_REQUEST)
            return
        self._handle_compile(payload)

    def _handle_compile(self, payload: dict[str, Any]) -> None:
        source = payload.get("source")
        if not isinstance(source, str) or not source.strip():
            self._send_json({"ok": False, "error": "请先输入 mini-C 源码"}, HTTPStatus.BAD_REQUEST)
            return
        if len(source) > MAX_BODY_BYTES:
            self._send_json({"ok": False, "error": "源码过大（>4MB）"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return

        run = bool(payload.get("run"))
        stdin_text = payload.get("stdin") or ""
        if not isinstance(stdin_text, str):
            stdin_text = str(stdin_text)
        do_opt = payload.get("do_opt", True) is not False
        do_build = payload.get("do_build", True) is not False
        # 演示机可能没装 LLVM：自动降级为「只到 IR」，并在 warnings 中说明，
        # 而不是让整个编译失败；显式 false 仍然遵守。
        notes: list[str] = []
        if do_opt and not pipeline.toolchain_available("optimize"):
            do_opt = False
            notes.append("未找到 opt/clang 工具链，已跳过 -O2 优化，仅保留原始 IR。")
        if do_build and not pipeline.toolchain_available("build"):
            do_build = False
            notes.append("未找到 clang 工具链，已跳过机器码生成，仅保留 LLVM IR。")
        stem = str(payload.get("stem") or "web")

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out_dir = WEB_OUTPUT_DIR / f"{stamp}-{stem}"
        suffix = 1
        while out_dir.exists():
            out_dir = WEB_OUTPUT_DIR / f"{stamp}-{stem}-{suffix}"
            suffix += 1

        try:
            result = pipeline.compile_source(
                source,
                out_dir=out_dir,
                stem=stem,
                do_opt=do_opt,
                do_build=do_build,
                do_run=run,
                stdin_text=stdin_text,
            )
        except pipeline.CompileError as exc:
            self._send_json(_error_payload(exc))
            return
        except Exception as exc:  # noqa: BLE001 - 演示页面不应因内部异常直接断开
            self._send_json(_error_payload(exc))
            return

        # 未渲染成功的 .dot 也回传文本，前端可退化为「查看 DOT 源码」。
        for note in notes:
            if note not in result.warnings:
                result.warnings.append(note)
        dot_sources: dict[str, str] = {}
        for key, path in result.images.items():
            if path.suffix.lower() == ".dot" and path.exists():
                dot_sources[key] = _read_text(path)

        self._send_json(
            {
                "ok": True,
                "out_dir": str(result.out_dir),
                "tokens": result.tokens,
                "ast": pipeline.to_jsonable(result.ast),
                "ir": result.ir,
                "ir_opt": result.ir_opt,
                "images": _collect_images(result),
                "dot_sources": dot_sources,
                "run": result.run_result,
                "warnings": result.warnings,
                "report": result.report,
            }
        )


# ---------------------------------------------------------------------------
# 服务启动
# ---------------------------------------------------------------------------

def make_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    """创建（但不启动）HTTP 服务器；测试里用 port=0 拿随机端口。"""
    return ThreadingHTTPServer((host, port), DemoRequestHandler)


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = make_server(host, port)
    actual_host, actual_port = server.server_address[:2]
    url = f"http://{actual_host}:{actual_port}/"
    print("mini-C 编译器 Web 演示")
    print(f"  地址：{url}")
    print("  提示：Ctrl+C 停止服务；页面上的所有产物同样保存在 output/web/ 下。")
    if not INDEX_FILE.exists():
        print(f"  [警告] 找不到前端页面：{INDEX_FILE}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止 Web 服务。")
    finally:
        server.server_close()


__all__ = ["DemoRequestHandler", "make_server", "serve", "INDEX_FILE"]
