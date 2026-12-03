#!/usr/bin/env bash
# 별도 빌드 없이 수업용 Ubuntu에서 카메라와 영상 서버를 실행한다 (D06).
#run_webcam.sh는 colcon 빌드를 하지 않고도 웹캠 노드와 영상 서버를 실행할 수 있도록 만든 Bash 스크립트
set -e
package_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source /opt/ros/humble/setup.bash
config="$package_dir/../kitting_bringup/config/webcam.yaml"
if [ "${1:-}" = "--config" ]; then config="$2"; shift 2; fi
if ! ros2 pkg prefix web_video_server >/dev/null 2>&1; then
  echo '먼저 sudo apt install ros-humble-web-video-server 를 실행한다.' >&2
  exit 1
fi
export PYTHONPATH="$package_dir${PYTHONPATH:+:$PYTHONPATH}"
# launch의 Node 대신 Python 모듈 실행을 사용해 colcon 빌드 전에도 실행한다.
exec /usr/bin/python3 "$package_dir/launch_source.py" --config "$config" "$@"
