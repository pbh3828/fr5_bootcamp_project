// 화면 E-stop 버튼 (12-03 박봉현, 문서 밖 추가).
// 누르면 확인 창 없이 /api/estop → B /motion/emergency_stop (소프트 잠금 + StopMotion).
// 해제는 관리자 확인 칸의 [정지 해제] 버튼으로 한다 (C → /motion/reset_stop).
// [!] 네트워크·서버·cmd 서버를 거치므로 안전용이 아니다. 비상시에는 본체 비상정지를 누른다.
(() => {
  const buttons = [...document.querySelectorAll('.estop')];
  if (!buttons.length) return;
  let busy = false;

  function show(text, state) {
    buttons.forEach(button => {
      button.dataset.state = state;
      button.title = text;
    });
    let toast = document.getElementById('estop-toast');
    if (!toast) {
      toast = document.createElement('div');
      toast.id = 'estop-toast';
      toast.className = 'estop-toast';
      toast.setAttribute('role', 'alert');
      document.body.append(toast);
    }
    toast.textContent = text;
    toast.dataset.state = state;
    toast.hidden = false;
    clearTimeout(show.timer);
    show.timer = setTimeout(() => { toast.hidden = true; }, state === 'fail' ? 10000 : 5000);
  }

  async function press() {
    if (busy) return;
    busy = true;
    show('정지 명령을 보내는 중…', 'sending');
    try {
      const response = await fetch('/api/estop', {method: 'POST'});
      const reply = await response.json();
      if (reply.ok) {
        show('로봇 정지 명령을 보냈습니다. 다시 움직이려면 관리자 확인 칸의 [정지 해제]를 누르세요.', 'ok');
      } else {
        show(`정지 실패: ${reply.message || '알 수 없는 오류'}`, 'fail');
      }
    } catch {
      show('대시보드 서버가 응답하지 않습니다. 본체 비상정지를 누르세요.', 'fail');
    } finally {
      busy = false;
    }
  }

  buttons.forEach(button => {
    button.disabled = false;
    button.title = '로봇 정지 (화면 E-stop). 비상시에는 본체 비상정지를 누르세요';
    button.addEventListener('click', press);
  });
})();
