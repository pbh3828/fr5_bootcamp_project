# kitting_recorder

`/task/order_report`, `/task/event`, `/inventory/state`를 구독해 작업 이력을 저장한다.
다른 노드는 SQLite에 직접 쓰지 않는다.

## 저장 위치

기본값은 `~/kitting_data`이며 recorder가 시작될 때 자동으로 만든다.

```text
~/kitting_data/
├── kitting.db
├── reports/YYYY-MM-DD/ORDER_ID.json
├── reports/YYYY-MM-DD/ORDER_ID.csv
└── images/
```

SQLite 시각은 UTC ISO 8601이고 JSON·CSV 보고서 시각은 한국 시간이다.
카메라 토픽 이름이 확정되면 `images/`에 검사·실패 시점 영상을 저장하는 구독을 추가한다.

## 실행

```bash
colcon build --symlink-install --packages-select kitting_interfaces kitting_recorder
source install/setup.bash
ros2 launch kitting_recorder recorder.launch.py
```

저장 위치를 바꾸려면 다음처럼 실행한다.

```bash
ros2 launch kitting_recorder recorder.launch.py data_dir:=/원하는/경로
```

