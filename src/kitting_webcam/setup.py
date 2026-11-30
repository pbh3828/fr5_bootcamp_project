# 공용 webcam.yaml을 설치해 colcon 실행에서도 동일한 설정을 사용한다.
from setuptools import setup
setup(name='kitting_webcam', version='0.1.0', packages=['kitting_webcam'],
      data_files=[('share/ament_index/resource_index/packages', ['resource/kitting_webcam']),
                  ('share/kitting_webcam', ['package.xml']),
                  ('share/kitting_webcam/launch', ['launch/webcam.launch.py']),
                  ('share/kitting_webcam/config', ['../kitting_bringup/config/webcam.yaml'])],
      install_requires=['setuptools'], maintainer='박봉현', maintainer_email='pbh3828@mju.ac.kr',
      description='C922 고정 웹캠 영상 발행', license='TODO',
      entry_points={'console_scripts': ['webcam = kitting_webcam.node:main']})
