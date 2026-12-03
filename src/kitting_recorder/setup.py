from glob import glob

from setuptools import find_packages, setup


package_name = "kitting_recorder"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{package_name}"]),
        (f"share/{package_name}", ["package.xml"]),
        (f"share/{package_name}/launch", glob("launch/*.launch.py")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="박봉현",
    maintainer_email="pbh3828@mju.ac.kr",
    description="MakingRobot 작업 이력 SQLite 및 주문 보고서 recorder",
    license="TODO",
    entry_points={"console_scripts": ["recorder = kitting_recorder.node:main"]},
)
