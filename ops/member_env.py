"""Check the actual private Windows interpreter without collecting a chat."""
import os
import subprocess
import sys
from pathlib import Path

WHEELS = {
    "lark_oapi": "lark-oapi>=1.4,<2",
    "pypdf": "pypdf",
    "cryptography": "cryptography",
    "zstandard": "zstandard",
    "requests": "requests",
    "bs4": "beautifulsoup4",
}


def pip_source(cmd, run, quiet):
    """Use the installer's existing preference. Never print index credentials."""
    if os.environ.get("PIP_NO_INDEX"):
        return []
    override = os.environ.get("AGENTOS_PIP_INDEX")
    if override:
        if not override.startswith("https://"):
            raise RuntimeError("AGENTOS_PIP_INDEX 需为可信的 HTTPS 地址。")
        return ["--index-url", override]
    if os.environ.get("PIP_INDEX_URL"):
        return []
    for section in ("install", "global"):
        if not run(cmd + ["-m", "pip", "config", "get", section+".index-url"],
                   timeout=12, **quiet).returncode:
            return []
    return ["--index-url", "https://pypi.tuna.tsinghua.edu.cn/simple"]


def check(mode, run=subprocess.run):
    if sys.version_info < (3, 9) or sys.prefix == sys.base_prefix:
        raise RuntimeError("请先修复 AgentOS 专用 Python 环境，不能修改全局 Python。")
    cmd = [sys.executable, "-I", "-B", "-X", "utf8"]
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def missing():
        return [spec for name, spec in WHEELS.items()
                if run(cmd + ["-c", "import " + name], timeout=75 if name == "lark_oapi" else 30, **quiet).returncode]

    needed = missing()
    if needed:
        print("本机尚缺或无法加载", ", ".join(needed), flush=True)
        if mode == "Check":
            raise RuntimeError("只读检查没有安装依赖。")
        # Only fix missing modules inside this venv. No --upgrade or system pip.
        result = run(cmd + ["-m", "pip", "install", "--no-input", "--disable-pip-version-check",
                            "--only-binary=:all:", "--retries", "2", "--timeout", "12",
                            *pip_source(cmd, run, quiet), *needed],
                     timeout=210, **quiet)
        if result.returncode or missing():
            raise RuntimeError("依赖安装或复验失败。请核实 Python 版本和 pip 源。")
    ops = str(Path(__file__).resolve().parent)
    probe = "import sys;sys.path.insert(0,sys.argv[1]);import collect_ai_chats,team_portal.sync_client"
    if run(cmd + ["-c", probe, ops], timeout=25, **quiet).returncode:
        raise RuntimeError("AI 采集或普通同步模块无法加载。")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in ("Check", "Setup", "Update"):
            raise RuntimeError("请选择 Check、Setup 或 Update。")
        check(sys.argv[1])
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(str(exc) if isinstance(exc, RuntimeError) else "依赖检查超时或无法执行。")
        sys.exit(4)
