# 단일 웹 서버를 실행한다. ROS 인자는 HTTP 실행 인자와 섞지 않는다.
#
# 대시보드는 FastAPI(>=0.115)가 필요하다. 시스템 Python(apt)에는 없거나 버전이 낮으므로
# 기본으로 run_dashboard.sh를 실행해 전용 가상환경(<저장소>/.venv-dashboard)에서 띄운다.
#   use_venv:=true  (기본) run_dashboard.sh → .venv-dashboard의 Python으로 실행
#   use_venv:=false        설치된 dashboard 실행 파일(시스템 Python)로 실행
#   record_data_dir:=<폴더> record 페이지가 읽을 kitting_recorder 기록 폴더 (default: ~/kitting_data).
#                           환경 변수 KITTING_RECORD_DIR 로 서버에 넘긴다 (12-03 추가).
#                           kitting.launch.py 는 recorder_data_dir 값을 그대로 넘긴다.
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, LogInfo, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.substitutions import FindPackagePrefix


def _find_run_script():
    """run_dashboard.sh 위치를 찾는다. 찾지 못하면 None."""
    here = Path(__file__)
    candidates = [
        # --symlink-install이면 이 파일은 src/kitting_dashboard/launch/의 심볼릭 링크다.
        here.resolve().parents[1] / 'run_dashboard.sh',
        # 일반 설치: <저장소>/install/kitting_dashboard/share/kitting_dashboard/launch/
        here.parents[5] / 'src' / 'kitting_dashboard' / 'run_dashboard.sh'
        if len(here.parents) > 5 else None,
    ]
    for path in candidates:
        if path is not None and path.is_file():
            return path
    return None


def _launch_setup(context):
    use_venv = LaunchConfiguration('use_venv').perform(context).lower() == 'true'
    # 12-03 추가: record 페이지가 recorder 와 같은 기록 폴더를 읽게 한다
    record_env = {'KITTING_RECORD_DIR': LaunchConfiguration('record_data_dir').perform(context)}
    if use_venv:
        script = _find_run_script()
        if script is not None:
            return [
                LogInfo(msg=f'[DASHBOARD] 전용 가상환경으로 실행: {script}'),
                ExecuteProcess(cmd=['bash', str(script)], output='screen',
                               additional_env=record_env),
            ]
        message = ('[DASHBOARD][경고] run_dashboard.sh를 찾지 못해 시스템 Python으로 실행합니다. '
                   'fastapi가 없으면 실패합니다.')
    else:
        message = '[DASHBOARD] use_venv:=false — 시스템 Python으로 실행합니다.'

    executable = Path(FindPackagePrefix('kitting_dashboard').perform(context)) / 'lib' / 'kitting_dashboard' / 'dashboard'
    return [LogInfo(msg=message),
            ExecuteProcess(cmd=[str(executable)], output='screen', additional_env=record_env)]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument(
            'use_venv', default_value='true',
            description='true면 run_dashboard.sh(.venv-dashboard)로, false면 시스템 Python으로 실행'),
        DeclareLaunchArgument(
            'record_data_dir', default_value='~/kitting_data',
            description='record 페이지가 읽을 kitting_recorder 기록 폴더 (12-03 추가)'),
        OpaqueFunction(function=_launch_setup),
    ])
