# 카메라와 영상 서버를 함께 실행한다. 영상 서버가 이미 있다면 start_video_server:=false를 쓴다.
# 이 webcam.launch.py는 웹캠 노드와 웹 영상 서버를 동시에 실행하고, 
#두 노드에 webcam.yaml의 설정값을 전달하는 파일이야.

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

#Launch 실행 함수
def generate_launch_description():
    default = PathJoinSubstitution([FindPackageShare('kitting_webcam'), 'config', 'webcam.yaml'])
    config = LaunchConfiguration('config')
    return LaunchDescription([
        DeclareLaunchArgument('config', default_value=default),
        DeclareLaunchArgument('start_video_server', default_value='true'),
        Node(package='kitting_webcam', executable='webcam', name='kitting_webcam', parameters=[config], output='screen'),
        Node(package='web_video_server', executable='web_video_server', name='web_video_server',
             parameters=[config], condition=IfCondition(LaunchConfiguration('start_video_server')), output='screen'),
    ])
