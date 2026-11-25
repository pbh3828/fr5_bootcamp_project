# 단일 웹 서버를 실행한다. ROS 인자는 HTTP 실행 인자와 섞지 않는다.
from launch import LaunchDescription
from launch.actions import ExecuteProcess
from launch.substitutions import PathJoinSubstitution
from launch_ros.substitutions import FindPackagePrefix


def generate_launch_description():
    executable = PathJoinSubstitution([FindPackagePrefix('kitting_dashboard'), 'lib', 'kitting_dashboard', 'dashboard'])
    return LaunchDescription([ExecuteProcess(cmd=[executable], output='screen')])
