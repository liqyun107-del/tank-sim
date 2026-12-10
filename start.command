#!/bin/zsh
# Keep runtime, package cache and temporary files inside this project.
set -eu
cd -- "$(dirname -- "$0")"
PROJECT_DIR="$PWD"
mkdir -p "$PROJECT_DIR/.tmp" "$PROJECT_DIR/.cache/pip"
export TMPDIR="$PROJECT_DIR/.tmp"
export TANKSIM_TMPDIR="$PROJECT_DIR/.tmp"
export PIP_CACHE_DIR="$PROJECT_DIR/.cache/pip"
export PIP_DISABLE_PIP_VERSION_CHECK=1
export PYTHONDONTWRITEBYTECODE=1

if [[ ! -x "$PROJECT_DIR/.venv/bin/python" ]]; then
    PYTHON_BIN=""
    for candidate in python3 python3.14 python3.13 python3.12; do
        if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; raise SystemExit(sys.version_info < (3,12))' 2>/dev/null; then
            PYTHON_BIN="$(command -v "$candidate")"
            break
        fi
    done
    if [[ -z "$PYTHON_BIN" ]]; then
        print -u2 '需要 Python 3.12 或更新版本。请安装后重新双击 start.command。'
        exit 1
    fi
    "$PYTHON_BIN" -m venv "$PROJECT_DIR/.venv"
fi
PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"
"$PYTHON_BIN" -c 'import sys; assert sys.version_info >= (3,12), "项目 .venv 需要 Python 3.12 或更新版本"'

if ! "$PYTHON_BIN" - "$PROJECT_DIR/requirements.lock" <<'PY'
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import sys
missing=[]
for line in Path(sys.argv[1]).read_text().splitlines():
    line=line.strip()
    if not line or line.startswith('#'):
        continue
    name, expected=line.split('==',1)
    try:
        installed=version(name)
    except PackageNotFoundError:
        installed=None
    if installed!=expected:
        missing.append(f'{name}: {installed or "未安装"} → {expected}')
if missing:
    print('需要安装或校正锁定依赖：\n'+'\n'.join(missing))
raise SystemExit(bool(missing))
PY
then
    "$PYTHON_BIN" -m pip install -r "$PROJECT_DIR/requirements.lock"
fi
# Editable installation is entirely local; dependency resolution is already complete.
"$PYTHON_BIN" -m pip install --no-index --no-build-isolation --no-deps -e "$PROJECT_DIR"
print '启动水箱仿真：http://127.0.0.1:8000 ；关闭服务请在此窗口按 Ctrl+C。'
exec "$PYTHON_BIN" -m tanksim.launcher
