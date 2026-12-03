# colcon 설치 후에도 웹 자산을 같은 경로로 제공하도록 전체 정적 파일을 설치한다.
from pathlib import Path
from setuptools import setup

root = Path(__file__).parent
assets = []
for folder in sorted((root / 'static').rglob('*')):
    if folder.is_dir():
        files = [str(p.relative_to(root)) for p in folder.iterdir() if p.is_file()]
        if files:
            assets.append(('share/kitting_dashboard/' + str(folder.relative_to(root)), files))
assets.append(('share/kitting_dashboard/static', [str(p.relative_to(root)) for p in (root/'static').iterdir() if p.is_file()]))
setup(name='kitting_dashboard', version='0.1.0', packages=['kitting_dashboard'],
      data_files=[('share/ament_index/resource_index/packages', ['resource/kitting_dashboard']),
                  ('share/kitting_dashboard', ['package.xml']),
                  ('share/kitting_dashboard/launch', ['launch/dashboard.launch.py']),
                  ('share/kitting_dashboard/config', ['../kitting_bringup/config/dashboard.yaml'])] + assets,
      install_requires=['setuptools', 'fastapi>=0.115,<1', 'uvicorn[standard]>=0.30,<1', 'PyYAML>=5.4'],
      maintainer='박봉현', maintainer_email='pbh3828@mju.ac.kr',
      description='FR5 웹 대시보드 및 읽기 전용 ROS 관절 상태 브리지', license='TODO',
      entry_points={'console_scripts': ['dashboard = kitting_dashboard.server:main']})
