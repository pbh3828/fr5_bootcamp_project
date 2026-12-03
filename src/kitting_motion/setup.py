"""kitting_motion의 ament_python 설치 정보다."""

from setuptools import find_packages, setup


PACKAGE_NAME = "kitting_motion"


setup(
    name=PACKAGE_NAME,
    version="0.1.0",
    packages=find_packages(exclude=["test", "tests"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + PACKAGE_NAME]),
        ("share/" + PACKAGE_NAME, ["package.xml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="임현진",
    maintainer_email="todo@todo.todo",
    description="FR5 선물 세트 키팅 로봇의 모션·Command Server 연결 패키지",
    license="TODO: License declaration",
    entry_points={
        "console_scripts": [
            "motion_node = kitting_motion.node:main",
            # 고정 자세 Pick·Place 실행 명령 (motion_node 에 액션 요청만 보낸다)
            "pick_place = kitting_motion.pick_place_cli:main",
        ],
    },
)
