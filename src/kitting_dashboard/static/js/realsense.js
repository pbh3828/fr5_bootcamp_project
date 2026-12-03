// D435 손목 카메라 영상 (D11 5절 'D435 영상', FR-603).
// 영상은 web_video_server(:8080)에서 MJPEG 로 받고, 연결 여부는 서버가 camera_info 수신 시각으로 판정한다.
// 보기 방식 버튼 두 개 (12-02 문강호, 전에는 [검출 표시 켜기] 하나로 /vision/debug_image 를 봤다.
// debug_image 는 서비스 요청 하나에 한 장이라 정지 화면처럼 보여 실시간 영상으로 바꿨다):
//   원본         D435 컬러 영상 그대로
//   실시간 검출  A 의 /vision/live_image. 컬러 영상(보통 15 장/s)마다 색 블록 상자, 상자 마커·구멍
//                경계, 기준 마커 표시를 얹은 영상. 표시는 vision.yaml live_view_hz(보통 2 Hz)로
//                새로 고쳐지고, 서비스가 판정하면 그 판정 그림이 2초 동안 나온다
// 페이지를 열면 [실시간 검출] 이 먼저 켜진다 (12-02 문강호 '기본 설정')
(() => {
  const image = document.querySelector('#realsense-image');
  if (!image) return;
  const placeholder = document.querySelector('#realsense-placeholder');
  const message = document.querySelector('#realsense-stream-status');
  const badge = document.querySelector('#realsense-connection');
  const modeButtons = [...document.querySelectorAll('#realsense-mode [data-mode]')];
  let config, timer, probe, stopped = false, shownUrl = '';
  // 처음 화면은 [실시간 검출] (12-02 문강호). camera.html 의 aria-pressed 와 같게 둔다
  let mode = 'live';  // 'color' | 'live'

  // 보기 방식마다 토픽, 상태 글, 영상이 없을 때 안내
  const MODES = {
    live: {
      topic: () => config.live_topic,
      shown: topic => `실시간 검출 · ${topic}`,
      waiting: ['실시간 검출 대기', 'kitting_vision 이 떠 있고 vision.yaml live_view_hz 가 0 이 아닌지 확인해 주세요'],
      missing: '실시간 검출 영상 없음 · kitting_vision 실행을 확인해 주세요',
    },
  };

  function urlFor(kind, topic) {
    // 다른 PC 에서 열어도 지금 접속한 호스트의 영상 서버로 요청한다
    const url = new URL(location.origin);
    url.port = String(config.video_port);
    url.pathname = kind === 'stream' ? '/stream' : '/snapshot';
    url.search = new URLSearchParams(kind === 'stream'
      ? {topic, type: 'mjpeg', quality: String(config.jpeg_quality), qos_profile: 'sensor_data'}
      : {topic, type: 'jpeg', _: String(Date.now())});
    // Humble 영상 서버는 토픽 경로를 URL 디코딩하지 않으므로 슬래시를 그대로 둔다
    return url.href.replace(/%2F/gi, '/');
  }

  // topic 이 있으면 그 영상을 띄우고, 없으면 안내 칸을 보인다
  function show(state, text, topic = null) {
    if (badge) badge.dataset.state = state;
    message.textContent = text;
    message.dataset.state = state;
    if (!topic) {
      shownUrl = '';
      image.hidden = true;
      image.removeAttribute('src');
      placeholder.hidden = false;
      return;
    }
    const url = urlFor('stream', topic);
    if (url !== shownUrl) {
      shownUrl = url;
      image.src = url;
    }
    image.hidden = false;
    placeholder.hidden = true;
  }

  function probeSnapshot(topic) {
    return new Promise(resolve => {
      probe = new Image();
      const timeout = setTimeout(() => finish(false), config.request_timeout_s * 1000);
      function finish(ok) {
        clearTimeout(timeout);
        probe.onload = probe.onerror = null;
        probe.removeAttribute('src');
        resolve(ok);
      }
      probe.onload = () => finish(probe.naturalWidth > 0);
      probe.onerror = () => finish(false);
      probe.src = urlFor('snapshot', topic);
    });
  }

  async function refresh() {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), config.request_timeout_s * 1000);
    try {
      const response = await fetch('/api/health', {cache: 'no-store', signal: controller.signal});
      if (!response.ok) throw new Error('서버 오류');
      const health = await response.json();
      const camera = health.realsense || {state: 'UNAVAILABLE'};
      if (camera.state !== 'RECEIVING') {
        show(camera.state, camera.state === 'STALE'
          ? 'D435 영상 수신 끊김 · USB 연결과 드라이버를 확인해 주세요'
          : 'D435 영상 대기 · realsense2_camera 실행을 확인해 주세요');
      } else if (MODES[mode]) {
        const view = MODES[mode];
        const topic = view.topic();
        // 이미 그 영상을 띄우고 있으면 다시 묻지 않는다 (다시 물으면 MJPEG 연결이 끊겼다 이어진다)
        if (shownUrl === urlFor('stream', topic) || await probeSnapshot(topic)) {
          show('RECEIVING', view.shown(topic), topic);
        } else if (await probeSnapshot(config.color_topic)) {
          // 검출 영상이 없으면(비전 노드 꺼짐 등) 원본 영상을 대신 보여 주고, 다음 확인 때 다시 묻는다
          show('RECEIVING', `${view.missing} · 원본 영상 표시 중`, config.color_topic);
        } else {
          placeholder.querySelector('strong').textContent = view.waiting[0];
          placeholder.querySelector('span').textContent = view.waiting[1];
          show('RECEIVING', view.missing);
        }
      } else if (await probeSnapshot(config.color_topic)) {
        show('RECEIVING', `D435 컬러 · ${camera.width} × ${camera.height}`, config.color_topic);
      } else {
        show('UNAVAILABLE', '영상 서버 연결 대기 · web_video_server(8080) 실행을 확인해 주세요');
      }
    } catch {
      show('UNAVAILABLE', '대시보드 서버 연결 끊김');
    } finally {
      clearTimeout(timeout);
      if (!stopped) timer = setTimeout(refresh, config.status_interval_s * 1000);
    }
  }

  function resetPlaceholder() {
    placeholder.querySelector('strong').textContent = 'D435 영상 대기';
    placeholder.querySelector('span').textContent = '리얼센스 카메라 드라이버 실행을 확인해 주세요';
  }

  async function start() {
    if (!['http:', 'https:'].includes(location.protocol)) throw new Error('HTTP 서버 주소로 열어 주세요');
    const response = await fetch('/api/realsense-config');
    if (!response.ok) throw new Error('D435 설정을 불러올 수 없습니다. 대시보드 서버를 재시작해 주세요');
    config = await response.json();
    image.addEventListener('error', () => {
      shownUrl = '';
      show('UNAVAILABLE', '영상 연결 끊김 · 재연결 중');
    });
    for (const button of modeButtons) {
      button.addEventListener('click', () => {
        if (button.dataset.mode === mode) return;
        mode = button.dataset.mode;
        for (const other of modeButtons) other.setAttribute('aria-pressed', String(other === button));
        resetPlaceholder();
        shownUrl = '';
        clearTimeout(timer);
        refresh();
      });
    }
    refresh();
  }

  window.addEventListener('pagehide', () => {
    stopped = true;
    clearTimeout(timer);
    image.removeAttribute('src');
    probe?.removeAttribute('src');
  });
  start().catch(error => show('UNAVAILABLE', error.message));
})();
