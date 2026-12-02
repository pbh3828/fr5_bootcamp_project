#!/usr/bin/env bash
# ROS Python 경로를 보존하고 전용 가상환경에서 웹 서버를 실행한다 (D06).
set -e
package_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_dir="$(cd -- "$package_dir/../.." && pwd)"
if [ -f /opt/ros/humble/setup.bash ]; then
  source /opt/ros/humble/setup.bash
fi
# 작업관리자 연동(/order/submit 등)에 kitting_interfaces 가 필요하다. 빌드된 저장소 install 을 불러온다.
if [ -f "$repo_dir/install/setup.bash" ]; then
  source "$repo_dir/install/setup.bash"
fi
runtime="$repo_dir/.venv-dashboard"
if [ ! -x "$runtime/bin/python" ]; then
  python3 -m venv --system-site-packages "$runtime"
fi
# 빈 폴더만 남은 깨진 설치도 다시 설치하도록 실제 이름까지 불러와 본다 (11-30 .venv-dashboard 손상 사례)
if ! "$runtime/bin/python" -c 'from fastapi import FastAPI; from uvicorn import run; import websockets, yaml' 2>/dev/null; then
  "$runtime/bin/python" -m pip install -r "$package_dir/requirements.txt"
fi
export PYTHONPATH="$package_dir${PYTHONPATH:+:$PYTHONPATH}"
exec "$runtime/bin/python" -m kitting_dashboard.server "$@"
