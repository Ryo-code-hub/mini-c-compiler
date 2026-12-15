"""本机 LLVM 工具链封装：opt 优化、clang 生成可执行文件、运行程序。

所有函数都通过命令行调用工具，不依赖任何 LLVM Python 绑定。
工具缺失时抛出 ToolchainError，并给出安装提示。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

_INSTALL_HINT = (
    "未找到 LLVM 工具 {tool}。请先安装 LLVM："
    "winget install --id LLVM.LLVM -e，安装后重启终端；"
    "若已安装但不在 PATH，可把 C:\\Program Files\\LLVM\\bin 加入 PATH。"
)

_MSVC_ENV_CACHE: dict[str, str] | None = None
_MINGW_DIRS_CACHE: list[Path] | None = None


class ToolchainError(RuntimeError):
    """LLVM 工具链缺失或命令执行失败。"""


def _winget_llvm_mingw_dirs() -> list[Path]:
    """定位 winget 安装的 llvm-mingw（自带 mingw-w64 CRT，无需 Visual Studio）。"""
    global _MINGW_DIRS_CACHE
    if _MINGW_DIRS_CACHE is not None:
        return list(_MINGW_DIRS_CACHE)

    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        _MINGW_DIRS_CACHE = []
        return []

    packages = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
    if not packages.is_dir():
        _MINGW_DIRS_CACHE = []
        return []

    dirs: list[Path] = []
    for package in packages.glob("MartinStorsjo.LLVM-MinGW*"):
        for clang in package.rglob("clang.exe"):
            if clang.parent.name == "bin":
                dirs.append(clang.parent)
    _MINGW_DIRS_CACHE = dirs
    return list(dirs)


def _candidate_dirs() -> list[Path]:
    """常见安装位置，作为 PATH 之外的兜底探测。"""
    dirs: list[Path] = []
    llvm_home = os.environ.get("LLVM_HOME")
    if llvm_home:
        dirs.append(Path(llvm_home) / "bin")
    dirs.extend(
        [
            Path(r"C:\Program Files\LLVM\bin"),
            Path(r"C:\Program Files (x86)\LLVM\bin"),
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "LLVM" / "bin",
            Path(r"C:\ProgramData\chocolatey\bin"),
        ]
    )
    dirs.extend(_winget_llvm_mingw_dirs())
    return dirs


def find_tool(name: str) -> str | None:
    """按 PATH -> 常见安装目录的顺序查找工具，返回完整路径或 None。"""
    found = shutil.which(name) or shutil.which(f"{name}.exe")
    if found:
        return found

    for directory in _candidate_dirs():
        if not directory:
            continue
        for filename in (name, f"{name}.exe"):
            candidate = directory / filename
            if candidate.is_file():
                return str(candidate)
    return None


def require_tool(name: str) -> str:
    path = find_tool(name)
    if path is None:
        raise ToolchainError(_INSTALL_HINT.format(tool=name))
    return path


def _find_mingw_clang() -> str | None:
    for directory in _winget_llvm_mingw_dirs():
        candidate = directory / "clang.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _clang_for_link() -> str:
    """选择能完成链接的 clang。

    优先使用 MSVC 目标的 clang（需要 Visual Studio 运行库）；
    若本机没有 MSVC 环境，则改用自带 mingw-w64 CRT 的 llvm-mingw。
    """
    if os.name == "nt" and not _msvc_env():
        mingw_clang = _find_mingw_clang()
        if mingw_clang is not None:
            return mingw_clang
    return require_tool("clang")


def _run(
    command: list[str],
    description: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if completed.returncode != 0:
        stderr = (completed.stderr or completed.stdout or "").strip()
        raise ToolchainError(f"{description}失败（退出码 {completed.returncode}）：\n{stderr}")
    return completed


def _find_vcvars64() -> Path | None:
    """定位 Visual Studio 的 vcvars64.bat，用于补齐 Windows 链接环境。"""
    roots = [
        Path(r"C:\Program Files\Microsoft Visual Studio"),
        Path(r"C:\Program Files (x86)\Microsoft Visual Studio"),
    ]
    for root in roots:
        if not root.is_dir():
            continue
        for candidate in root.glob("*/*/VC/Auxiliary/Build/vcvars64.bat"):
            return candidate
    return None


def _msvc_env() -> dict[str, str]:
    """执行 vcvars64.bat 并解析其环境变量。

    Windows 上 clang 链接 printf/scanf 需要 MSVC 运行库与 Windows SDK 的
    LIB/INCLUDE 路径；这些路径只存在于开发者命令行环境中，因此这里
    主动加载一次并缓存。
    """
    global _MSVC_ENV_CACHE
    if _MSVC_ENV_CACHE is not None:
        return _MSVC_ENV_CACHE

    vcvars = _find_vcvars64()
    if vcvars is None:
        _MSVC_ENV_CACHE = {}
        return _MSVC_ENV_CACHE

    completed = subprocess.run(
        f'call "{vcvars}" >nul && set',
        shell=True,
        capture_output=True,
        text=True,
        encoding="mbcs",
        errors="replace",
    )
    env: dict[str, str] = {}
    if completed.returncode == 0:
        for line in completed.stdout.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                env[key] = value

    _MSVC_ENV_CACHE = env
    return env


def run_opt(ll_in: str | Path, ll_out: str | Path, level: str = "-O2") -> Path:
    """对 IR 做 O2 优化，输出仍是文本 IR。

    优先使用 opt；Windows 官方 LLVM 发行包有时不附带 opt.exe，
    此时退回 ``clang -S -emit-llvm -O2``，优化管线完全相同。
    """
    source = Path(ll_in)
    target = Path(ll_out)
    target.parent.mkdir(parents=True, exist_ok=True)

    opt = find_tool("opt")
    if opt is not None:
        command = [opt, "-S", level, str(source), "-o", str(target)]
    else:
        clang = _clang_for_link()
        command = [clang, "-S", "-emit-llvm", level, str(source), "-o", str(target)]

    _run(command, "LLVM IR 优化")
    return target


def build_executable(ll_in: str | Path, exe_out: str | Path) -> Path:
    """调用 clang 把 .ll 编译成本地可执行文件。"""
    clang = _clang_for_link()
    source = Path(ll_in)
    target = Path(exe_out)
    target.parent.mkdir(parents=True, exist_ok=True)

    env: dict[str, str] | None = None
    command = [clang, str(source), "-o", str(target)]
    if os.name == "nt":
        msvc_env = _msvc_env()
        if msvc_env:
            env = os.environ.copy()
            env.update(msvc_env)
            # 直接链接手写 IR 时，clang 不会自动带上 MSVC 的 stdio 兼容库，
            # 需要显式链接 legacy_stdio_definitions.lib 才能解析 scanf/printf。
            command.append("-llegacy_stdio_definitions")

    _run(command, "生成可执行文件", env=env)
    return target


def run_executable(
    exe: str | Path,
    stdin_text: str = "",
    timeout: int = 10,
) -> tuple[int, str, str]:
    """运行编译出的程序，返回 (退出码, stdout, stderr)。"""
    executable = Path(exe)
    completed = subprocess.run(
        [str(executable)],
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        cwd=str(executable.parent),
    )
    return completed.returncode, completed.stdout, completed.stderr
