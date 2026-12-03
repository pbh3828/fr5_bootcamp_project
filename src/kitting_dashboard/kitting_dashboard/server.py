"""HTTP로 정적 자산을 제공하고 WebSocket으로 표시용 관절 상태를 보낸다 (D06).

작업 연동 (D11 4·5·9절):
  POST /api/orders            화면에서 고른 구성 → /order/submit (C 작업관리자)
  POST /api/operator-command  관리자 버튼 → /operator/command
  GET  /api/task              /task/state, /task/prompt, /task/event, /inventory/state 마지막 값
  GET  /api/order-config      상자 구멍 크기와 품목 표 (boxes.yaml, products.yaml)
  GET  /api/realsense-config  D435 컬러·실시간 검출·판정 그림 토픽 (web_video_server 로 보는 영상,
                              D11 5절. 실시간 검출 live_topic 은 12-02 추가. 화면은 12-02 부터
                              color_topic, live_topic 만 쓴다)
  GET  /api/robot-model.urdf  화면 모델: 순정 URDF + 그리퍼·카메라·셀 물건
                              (cell_model.py, 12-02 추가)
작업 기록 (record 페이지, 12-03 추가, record_store.py):
  GET  /api/records             kitting_recorder SQLite 의 주문 목록과 요약
  GET  /api/records/{order_id}  주문 하나의 구멍별 결과, 시도 기록, 이벤트, 저장한 영상
  GET  /api/record-images/{path}  저장한 영상 파일 (<기록 폴더>/images 안의 .jpg 만)
  GET  /api/record-reports/{path} 주문 보고서 JSON·CSV 내려받기 (<기록 폴더>/reports 안만)
  기록 폴더: 환경 변수 KITTING_RECORD_DIR → dashboard.yaml record_data_dir → ~/kitting_data
[!] 대시보드는 로봇을 직접 움직이지 않는다. 집기·놓기는 C 가 B 에 시킨다.
[!] 정적 파일(html, js, css)에는 Cache-Control: no-cache 를 붙인다 (FreshStaticFiles, 12-02 추가).
    붙이지 않으면 브라우저가 예전 camera.html·js 를 몇 시간씩 재검사 없이 다시 써서, 파일을 바꾸고
    대시보드를 다시 켜도 새 화면이 안 나온다 (12-02 문강호 확인: 새로 넣은 [실시간 검출] 버튼이 안 보임).
"""
import argparse
import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Dict

import yaml
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .cell_model import build_kitting_urdf, load_model_sources
from .joint_state import JointStateStore
from .record_store import RecordStore, record_dir
from .ros_bridge import RosBridge
from .task_link import (NO_REPLY_MESSAGE, SET_TO_BOX, OrderError, TaskStore,
                        build_order_items, order_message)
from .webcam_state import CameraInfoState, WebcamState

# dashboard.yaml 에 키가 없을 때 쓰는 D435 기본값. 토픽 이름은 vision.yaml(11-26 실물 확인)과 같다.
REALSENSE_DEFAULTS = dict(
    realsense_color_topic='/camera/camera/color/image_raw',
    realsense_info_topic='/camera/camera/color/camera_info',
    realsense_debug_topic='/vision/debug_image',
    realsense_live_topic='/vision/live_image',
    realsense_timeout_s=2.0,
    realsense_jpeg_quality=70,
)


def resource_paths():
    package = Path(__file__).resolve().parents[1]
    if (package / 'static').is_dir():
        return package / 'static', package.parent / 'kitting_bringup/config/dashboard.yaml'
    from ament_index_python.packages import get_package_share_directory
    share = Path(get_package_share_directory('kitting_dashboard'))
    return share / 'static', share / 'config/dashboard.yaml'


def load_config(path=None):
    _, default = resource_paths()
    config_path = Path(path or os.environ.get('KITTING_DASHBOARD_CONFIG', default))
    with config_path.open() as stream:
        config = yaml.safe_load(stream)
    if config['broadcast_hz'] <= 0 or config['stale_timeout_s'] <= 0:
        raise ValueError('broadcast_hz와 stale_timeout_s는 양수여야 한다.')
    if len(config['joint_names']) != len(set(config['joint_names'])):
        raise ValueError('joint_names는 중복될 수 없다.')
    config.setdefault('_config_dir', str(config_path.parent))
    for key, value in REALSENSE_DEFAULTS.items():
        config.setdefault(key, value)
    return config


def config_folders(config):
    """설정 yaml 을 찾을 폴더: dashboard.yaml 옆, 그다음 kitting_bringup 설치 폴더."""
    candidates = [Path(config.get('_config_dir', '.'))]
    try:
        from ament_index_python.packages import get_package_share_directory
        candidates.append(Path(get_package_share_directory('kitting_bringup')) / 'config')
    except Exception:  # ament 가 없거나 kitting_bringup 이 설치되지 않음
        pass
    return candidates


# 12-02 추가: 화면 모델의 바탕이 되는 순정 URDF (dashboard.yaml base_model_url 이 없을 때)
STOCK_MODEL_URL = '/assets/robots/fr5/fairino_description/urdf/fairino5_v6.urdf'


def robot_model_text(config, static):
    """순정 URDF 에 cell.yaml·hand_eye.yaml 의 그리퍼·카메라·셀 물건을 붙인 URDF 문자열.

    [호출] GET /api/robot-model.urdf (요청마다 설정 파일을 다시 읽는다 → cell.yaml 값과 늘 같다)
    [주의] 설정을 읽지 못하거나 값이 틀리면 순정 URDF 를 그대로 돌려주어 화면이 멈추지 않게 한다.
           건너뛴 물건과 실패 이유는 URDF 끝 주석에 남는다.
    """
    stock_path = static / config.get('base_model_url', STOCK_MODEL_URL).lstrip('/')
    stock = stock_path.read_text(encoding='utf-8')
    try:
        text, _ = build_kitting_urdf(stock, load_model_sources(config_folders(config)))
        return text
    except Exception as exc:  # 화면 모델은 보조 표시라, 실패해도 순정 모델로 계속 보여 준다
        return stock.rstrip() + f'\n<!-- 셀 모델을 만들지 못해 순정 URDF 를 보냄: {exc} -->\n'


def load_order_tables(config):
    """boxes.yaml·products.yaml 을 읽는다. dashboard.yaml 옆에 없으면 kitting_bringup 설정 폴더."""
    for folder in config_folders(config):
        boxes, products = folder / 'boxes.yaml', folder / 'products.yaml'
        if boxes.is_file() and products.is_file():
            with boxes.open() as stream:
                box_table = yaml.safe_load(stream)['boxes']
            with products.open() as stream:
                product_table = yaml.safe_load(stream)['products']
            return box_table, product_table
    return None, None


def same_origin(headers):
    """같은 서버의 화면(또는 Origin 이 없는 명령줄 도구)에서 온 요청인지 본다."""
    origin = headers.get('origin')
    host = headers.get('host', '')
    return not origin or origin in ('http://' + host, 'https://' + host)


FOREIGN_ORIGIN = dict(ok=False, code=None, message='다른 사이트에서 보낸 요청은 받지 않습니다.')


class FreshStaticFiles(StaticFiles):
    """정적 파일마다 Cache-Control: no-cache 를 붙이는 StaticFiles (12-02 추가).

    [이유] 응답에 캐시 지시가 없으면 브라우저는 Last-Modified 로 '얼마 동안 그냥 써도 되는지'를
           스스로 어림한다 (보통 파일 나이의 10 %). 며칠 묵은 파일이면 몇 시간 동안 서버에 묻지 않고
           예전 파일을 쓴다.
    [동작] no-cache 는 '저장은 하되 쓸 때마다 서버에 바뀌었는지 묻기'다. 안 바뀌었으면 서버가
           304(본문 없음)로 답하므로 느려지지 않는다 (ETag, Last-Modified 는 StaticFiles 가 이미 붙임).
    [호출] create_app 의 app.mount('/', ...)
    """

    async def get_response(self, path, scope):
        """StaticFiles 가 만든 응답(200, 304, 404)에 Cache-Control 을 더한다."""
        response = await super().get_response(path, scope)
        response.headers.setdefault('Cache-Control', 'no-cache')
        return response


class OrderRequest(BaseModel):
    set: str
    quantities: Dict[str, int]


class OperatorRequest(BaseModel):
    prompt_id: str
    command: str
    area_clear_confirmed: bool = False


def create_app(config=None, store=None, enable_ros=True, tasks=None, bridge=None,
               records=None):
    config = config or load_config()
    static, _ = resource_paths()
    store = store or JointStateStore(config['joint_names'], config['stale_timeout_s'])
    tasks = tasks or TaskStore()
    webcam = WebcamState(config['webcam_timeout_s'])
    realsense = CameraInfoState(config['realsense_timeout_s'])
    bridge = bridge or RosBridge(store, config['joint_topic'], webcam, config['webcam_topic'], tasks,
                                 realsense, config['realsense_info_topic'])
    boxes, products = load_order_tables(config)
    # 12-03 추가: record 페이지가 읽는 kitting_recorder 기록 (읽기 전용)
    records = records or RecordStore(
        record_dir(config),
        {p['item_code']: p.get('display_name', p['item_code']) for p in (products or [])})

    @asynccontextmanager
    async def lifespan(app):
        if enable_ros:
            bridge.start()
        try:
            yield
        finally:
            if enable_ros:
                await asyncio.to_thread(bridge.stop)

    app = FastAPI(title='Kitting Dashboard', lifespan=lifespan)
    app.state.joint_store = store
    app.state.task_store = tasks

    @app.get('/api/health')
    async def health():
        ros_ready = store.snapshot()['ros_status'] == 'SUBSCRIBED'
        return dict(server='READY', joint_topic=config['joint_topic'],
                    webcam=webcam.snapshot(ros_ready), realsense=realsense.snapshot(ros_ready),
                    **store.snapshot())

    @app.get('/api/webcam-config')
    async def webcam_config():
        return dict(image_topic=config['webcam_topic'], video_port=config['video_port'],
                    publish_fps=config['webcam_publish_fps'], jpeg_quality=config['webcam_jpeg_quality'],
                    request_timeout_s=config['webcam_request_timeout_s'], status_interval_s=config['webcam_status_interval_s'])

    @app.get('/api/realsense-config')
    async def realsense_config():
        return dict(color_topic=config['realsense_color_topic'],
                    debug_topic=config['realsense_debug_topic'],
                    live_topic=config['realsense_live_topic'],
                    video_port=config['video_port'], jpeg_quality=config['realsense_jpeg_quality'],
                    request_timeout_s=config['webcam_request_timeout_s'],
                    status_interval_s=config['webcam_status_interval_s'])

    @app.get('/api/robot-model.urdf')
    async def robot_model():
        return Response(robot_model_text(config, static), media_type='application/xml')

    @app.get('/api/viewer-config')
    async def viewer_config():
        return dict(model_url=config['model_url'], packages=config['model_packages'],
                    joint_names=config['joint_names'], joint_topic=config['joint_topic'],
                    stale_timeout_s=config['stale_timeout_s'])

    # ---------------- 작업 연동 ----------------
    @app.get('/api/order-config')
    async def order_config():
        if boxes is None:
            return dict(ready=False, reason='boxes.yaml·products.yaml 을 찾지 못했습니다.')
        return dict(ready=True,
                    boxes={name: [dict(hole_index=hole['hole_index'], hole_size=hole['hole_size'])
                                  for hole in box['holes']] for name, box in boxes.items()},
                    products=[dict(item_code=p['item_code'], size=p['size'],
                                   display_name=p.get('display_name', p['item_code']),
                                   slot_id=p.get('slot_id')) for p in products])

    @app.get('/api/task')
    async def task_snapshot():
        return tasks.snapshot()

    @app.post('/api/orders')
    async def submit_order(order: OrderRequest, request: Request):
        if not same_origin(request.headers):
            return FOREIGN_ORIGIN
        box_type = SET_TO_BOX.get(order.set.lower())
        if box_type is None:
            return dict(ok=False, code=None, message=f'알 수 없는 세트입니다: {order.set}')
        if boxes is None:
            return dict(ok=False, code=None, message='상자 설정(boxes.yaml)을 찾지 못했습니다.')
        try:
            items = build_order_items(box_type, order.quantities, boxes, products)
        except OrderError as exc:
            return dict(ok=False, code=None, message=str(exc))
        if not enable_ros:
            return dict(ok=False, code=None, items=items, message='ROS 연동이 꺼져 있습니다.')
        response, error = await asyncio.to_thread(bridge.submit_order, box_type, items)
        if response is None:
            message = NO_REPLY_MESSAGE if error == 'timeout' else error
            return dict(ok=False, code=None, items=items, message=message)
        return dict(ok=response.code == 0, code=int(response.code), order_id=response.order_id,
                    reason=response.reason, box_type=box_type, items=items,
                    message=order_message(response.code, response.order_id, response.reason))

    @app.post('/api/operator-command')
    async def operator_command(command: OperatorRequest, request: Request):
        if not same_origin(request.headers):
            return FOREIGN_ORIGIN
        if not enable_ros:
            return dict(ok=False, code=None, message='ROS 연동이 꺼져 있습니다.')
        response, error = await asyncio.to_thread(
            bridge.operator_command, command.prompt_id, command.command,
            command.area_clear_confirmed)
        if response is None:
            return dict(ok=False, code=None,
                        message=NO_REPLY_MESSAGE if error == 'timeout' else error)
        return dict(ok=response.code == 0, code=int(response.code), reason=response.reason,
                    message='버튼을 전달했습니다.' if response.code == 0
                    else f'버튼을 받을 수 없습니다: {response.reason or response.code}')

    @app.post('/api/estop')
    async def emergency_stop(request: Request):
        """화면 E-stop: B 의 /motion/emergency_stop 을 부른다 (12-03 박봉현, 문서 밖 추가).

        확인 창 없이 바로 보낸다. 해제는 정지 창의 [정지 해제] 버튼(C → /motion/reset_stop)으로 한다.
        """
        if not same_origin(request.headers):
            return FOREIGN_ORIGIN
        if not enable_ros:
            return dict(ok=False, message='ROS 연동이 꺼져 있습니다. 본체 비상정지를 누르세요.')
        response, error = await asyncio.to_thread(bridge.emergency_stop)
        if response is None:
            return dict(ok=False, message=('모션 노드가 2초 안에 답하지 않았습니다. 본체 비상정지를 누르세요.'
                                           if error == 'timeout' else error))
        return dict(ok=bool(response.success), message=response.message)

    # ---------------- 작업 기록 (record 페이지, 12-03 추가) ----------------
    # SQLite 읽기는 파일 입출력이라 asyncio.to_thread 로 따로 돌려 다른 요청을 막지 않는다.
    @app.get('/api/records')
    async def record_list(limit: int = 100):
        return await asyncio.to_thread(records.orders, max(1, min(int(limit), 500)))

    @app.get('/api/records/{order_id}')
    async def record_detail(order_id: str):
        return await asyncio.to_thread(records.order_detail, order_id)

    @app.get('/api/record-images/{path:path}')
    async def record_image(path: str):
        # path 는 images/2026-12-03/ORD-0005_..._webcam.jpg 처럼 기록 폴더 기준 상대 경로다
        file = records.image_file(path)
        if file is None:
            return Response(status_code=404)
        return FileResponse(file, media_type='image/jpeg')

    @app.get('/api/record-reports/{path:path}')
    async def record_report(path: str):
        # path 는 2026-12-03/ORD-0005.json 처럼 reports 폴더 기준 상대 경로다 (FR-606 내려받기)
        file = records.report_file(path)
        if file is None:
            return Response(status_code=404)
        media = 'application/json' if file.suffix == '.json' else 'text/csv'
        return FileResponse(file, media_type=media, filename=file.name)

    @app.websocket('/ws/joint-states')
    async def joint_states(socket: WebSocket):
        # 같은 서버의 화면과 Origin이 없는 ROS 검증 클라이언트만 허용한다.
        origin = socket.headers.get('origin')
        if origin and origin not in ('http://' + socket.headers.get('host', ''),
                                     'https://' + socket.headers.get('host', '')):
            await socket.close(code=1008)
            return
        await socket.accept()
        try:
            while True:
                await socket.send_json(store.snapshot())
                try:
                    await asyncio.wait_for(socket.receive_text(), timeout=1 / config['broadcast_hz'])
                except asyncio.TimeoutError:
                    pass
        except (WebSocketDisconnect, OSError):
            pass

    @app.get('/')
    async def home():
        return RedirectResponse('/index.html')

    app.mount('/', FreshStaticFiles(directory=static, html=True), name='static')
    return app


def main():
    import uvicorn
    parser = argparse.ArgumentParser(description='FR5 표시용 대시보드 서버')
    parser.add_argument('--config')
    parser.add_argument('--host')
    parser.add_argument('--port', type=int)
    args = parser.parse_args()
    config = load_config(args.config)
    uvicorn.run(create_app(config), host=args.host or config['host'],
                port=args.port if args.port is not None else config['port'])


if __name__ == '__main__':
    main()
