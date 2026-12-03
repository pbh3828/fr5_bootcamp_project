"""소스 실행용 launch이다. Ctrl+C 시 카메라와 영상 서버를 함께 종료한다."""
import argparse
import sys
from launch import LaunchDescription, LaunchService
from launch.actions import ExecuteProcess
from launch_ros.actions import Node

parser = argparse.ArgumentParser()
parser.add_argument('--config', required=True)
parser.add_argument('--no-video-server', action='store_true')
args = parser.parse_args()
processes = [ExecuteProcess(cmd=[sys.executable, '-m', 'kitting_webcam.node', '--ros-args', '--params-file', args.config], output='screen')]
if not args.no_video_server:
    processes.append(Node(package='web_video_server', executable='web_video_server', name='web_video_server', parameters=[args.config], output='screen'))
service = LaunchService()
service.include_launch_description(LaunchDescription(processes))
sys.exit(service.run())
