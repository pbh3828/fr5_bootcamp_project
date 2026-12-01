// D435 손목 카메라 영상 (D11 5절 'D435 영상', FR-603).
// 영상은 web_video_server(:8080)에서 MJPEG 로 받고, 연결 여부는 서버가 camera_info 수신 시각으로 판정한다.
// [검출 표시 켜기]를 누르면 A 의 판정 그림(/vision/debug_image)으로 바꾼다.
(() => {
  const image = document.querySelector('#realsense-image');
  if (!image) return;
  const placeholder = document.querySelector('#realsense-placeholder');
  const message = document.querySelector('#realsense-stream-status');
  const badge = document.querySelector('#realsense-connection');
  const modeButton = document.querySelector('#realsense-mode');
  let config, timer, probe, stopped = false, shownUrl = '';
  let debugMode = false;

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
      } else if (debugMode) {
        if (await probeSnapshot(config.debug_topic)) {
          show('RECEIVING', `검출 표시 · ${config.debug_topic}`, config.debug_topic);
        } else {
          placeholder.querySelector('strong').textContent = '검출 영상 대기';
          placeholder.querySelector('span').textContent = 'kitting_vision 이 요청을 처리하면 판정 그림이 표시됩니다';
          show('RECEIVING', '검출 영상이 아직 없습니다 · 비전 노드가 판정한 뒤 나타납니다');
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
    modeButton?.addEventListener('click', () => {
      debugMode = !debugMode;
      modeButton.setAttribute('aria-pressed', String(debugMode));
      modeButton.textContent = debugMode ? '검출 표시 끄기' : '검출 표시 켜기';
      resetPlaceholder();
      shownUrl = '';
      clearTimeout(timer);
      refresh();
    });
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
