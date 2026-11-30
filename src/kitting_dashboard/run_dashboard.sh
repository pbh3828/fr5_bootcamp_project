#!/usr/bin/env bash
# ROS Python 경로를 보존하고 전용 가상환경에서 웹 서버를 실행한다 (D06).
set -e
package_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_dir="$(cd -- "$package_dir/../.." && pwd)"
if [ -f /opt/ros/humble/setup.bash ]; then
  source /opt/ros/humble/setup.bash
fi
runtime="$repo_dir/.venv-dashboard"
if [ ! -x "$runtime/bin/python" ]; then
  python3 -m venv --system-site-packages "$runtime"
fi
if ! "$runtime/bin/python" -c 'import fastapi, uvicorn, websockets, yaml' 2>/dev/null; then
  "$runtime/bin/python" -m pip install -r "$package_dir/requirements.txt"
fi
export PYTHONPATH="$package_dir${PYTHONPATH:+:$PYTHONPATH}"
exec "$runtime/bin/python" -m kitting_dashboard.server "$@"
