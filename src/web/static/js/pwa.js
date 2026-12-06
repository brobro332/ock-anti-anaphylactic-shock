// PWA Service Worker Registration, Install Prompt & Web Push (iOS 16.4+ PWA / Android / Desktop)

let _swRegistration = null;
let _deferredInstallPrompt = null;
let _pushPublicKey = null;
let _pushServerEnabled = false;
let _currentPushSubscription = null;

function _isIosDevice() {
  const ua = navigator.userAgent || '';
  return /iPhone|iPad|iPod/i.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
}

function _isStandalonePwa() {
  return (
    (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
    window.navigator.standalone === true
  );
}

function _urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

async function registerSentinelServiceWorker() {
  if (!('serviceWorker' in navigator)) return null;
  try {
    const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/' });
    _swRegistration = reg;
    return reg;
  } catch (err) {
    console.warn('SW registration failed:', err);
    return null;
  }
}

window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  _deferredInstallPrompt = e;
  const installBtn = document.getElementById('btnPwaInstall');
  if (installBtn && !_isStandalonePwa()) {
    installBtn.style.display = 'inline-flex';
  }
});

window.addEventListener('appinstalled', () => {
  _deferredInstallPrompt = null;
  const installBtn = document.getElementById('btnPwaInstall');
  if (installBtn) installBtn.style.display = 'none';
});

async function promptPwaInstall() {
  if (!_deferredInstallPrompt) return;
  _deferredInstallPrompt.prompt();
  try {
    await _deferredInstallPrompt.userChoice;
  } catch (_e) {}
  _deferredInstallPrompt = null;
  const installBtn = document.getElementById('btnPwaInstall');
  if (installBtn) installBtn.style.display = 'none';
}

function _renderPushBarState(opts) {
  const bar = document.getElementById('pushNotifyBar');
  const badge = document.getElementById('pushStatusBadge');
  const desc = document.getElementById('pushStatusDesc');
  const btnToggle = document.getElementById('btnPushToggle');
  const btnTest = document.getElementById('btnPushTest');
  const btnInstall = document.getElementById('btnPwaInstall');
  if (!bar || !badge || !desc || !btnToggle || !btnTest) return;

  bar.style.display = opts.visible === false ? 'none' : 'flex';
  badge.className = 'pill ' + (opts.badgeClass || 'pill-neutral');
  badge.innerText = opts.badgeText || '확인 중';
  desc.innerText = opts.descText || '';

  if (opts.showToggle) {
    btnToggle.style.display = 'inline-flex';
    btnToggle.disabled = !!opts.busy;
    btnToggle.innerText = opts.toggleText || '알림 켜기';
    btnToggle.className = opts.toggleClass || 'btn btn-sm';
  } else {
    btnToggle.style.display = 'none';
  }

  btnTest.style.display = opts.showTest ? 'inline-flex' : 'none';
  btnTest.disabled = !!opts.busy;

  if (btnInstall) {
    btnInstall.style.display = (_deferredInstallPrompt && !_isStandalonePwa()) ? 'inline-flex' : 'none';
  }
}

async function _syncSubscriptionToServer(sub) {
  if (!sub) return false;
  const subJson = sub.toJSON ? sub.toJSON() : null;
  if (!subJson || !subJson.endpoint || !subJson.keys) return false;
  const res = await fetch('/api/push/subscribe', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      endpoint: subJson.endpoint,
      keys: subJson.keys
    })
  });
  return res.ok;
}

async function initPwaPushUI(user) {
  const allowed = (user && user.allowed_modes) ? user.allowed_modes : [];
  if (!allowed.includes('patient')) {
    _renderPushBarState({ visible: false });
    return;
  }

  const reg = _swRegistration || await registerSentinelServiceWorker();

  // iOS Safari browser tab (not installed to Home Screen)
  if (_isIosDevice() && !_isStandalonePwa()) {
    _renderPushBarState({
      visible: true,
      badgeClass: 'pill-warning',
      badgeText: '홈 화면 추가 필요',
      descText: '아이폰 푸시 알림은 Safari 하단 공유(□↑) → "홈 화면에 추가" 후 홈 화면 앱 아이콘으로 실행해야 켤 수 있습니다.',
      showToggle: false,
      showTest: false
    });
    return;
  }

  if (!window.isSecureContext) {
    _renderPushBarState({
      visible: true,
      badgeClass: 'pill-neutral',
      badgeText: 'HTTPS 필요',
      descText: '푸시 알림은 HTTPS 주소(https://)에서만 사용할 수 있습니다.',
      showToggle: false,
      showTest: false
    });
    return;
  }

  if (!reg || !('PushManager' in window) || !('Notification' in window)) {
    _renderPushBarState({
      visible: true,
      badgeClass: 'pill-neutral',
      badgeText: '미지원 브라우저',
      descText: '현재 브라우저는 백그라운드 푸시 알림을 지원하지 않습니다.',
      showToggle: false,
      showTest: false
    });
    return;
  }

  try {
    const cfgRes = await fetch('/api/push/config');
    const cfg = await cfgRes.json();
    _pushServerEnabled = !!(cfg && cfg.enabled && cfg.public_key);
    _pushPublicKey = cfg ? cfg.public_key : null;
  } catch (_e) {
    _pushServerEnabled = false;
  }

  if (!_pushServerEnabled) {
    _renderPushBarState({
      visible: true,
      badgeClass: 'pill-neutral',
      badgeText: '서버 준비 필요',
      descText: '서버에 pywebpush 패키지가 설치되어 있지 않아 푸시 알림을 사용할 수 없습니다.',
      showToggle: false,
      showTest: false
    });
    return;
  }

  if (Notification.permission === 'denied') {
    _renderPushBarState({
      visible: true,
      badgeClass: 'pill-danger',
      badgeText: '권한 차단됨',
      descText: '기기/브라우저 설정에서 알림 권한이 차단되어 있습니다. 알림 허용 후 다시 열어주세요.',
      showToggle: false,
      showTest: false
    });
    return;
  }

  try {
    const existingSub = await reg.pushManager.getSubscription();
    _currentPushSubscription = existingSub;
    if (existingSub && Notification.permission === 'granted') {
      // 앱 실행 시마다 서버 구독 DB와 자동 동기화 (iOS/세션 유지 보강)
      await _syncSubscriptionToServer(existingSub);
      _renderPushBarState({
        visible: true,
        badgeClass: 'pill-safe',
        badgeText: '알림 켜짐',
        descText: '앱을 닫아둬도 +2시간(극위험 종료) 및 목표 안전 시각에 자동 푸시 알림이 울립니다.',
        showToggle: true,
        toggleText: '알림 끄기',
        toggleClass: 'btn btn-outline btn-sm',
        showTest: true
      });
      return;
    }
  } catch (err) {
    console.warn('getSubscription failed:', err);
  }

  _renderPushBarState({
    visible: true,
    badgeClass: 'pill-neutral',
    badgeText: '알림 꺼짐',
    descText: '+2시간(극위험 종료) · 목표 완료 시각 백그라운드 알림을 받을 수 있습니다.',
    showToggle: true,
    toggleText: '타이머 알림 켜기',
    toggleClass: 'btn btn-sm',
    showTest: false
  });
}

async function togglePushSubscription() {
  if (!_pushServerEnabled || !_pushPublicKey) return;
  const reg = _swRegistration || await registerSentinelServiceWorker();
  if (!reg || !reg.pushManager) {
    alert('Service Worker가 아직 준비되지 않았습니다. 잠시 후 다시 시도해 주세요.');
    return;
  }

  // 이미 구독 중이면 해제
  if (_currentPushSubscription) {
    _renderPushBarState({
      visible: true,
      badgeClass: 'pill-neutral',
      badgeText: '해제 중...',
      descText: '푸시 알림 구독을 해제하고 있습니다.',
      showToggle: true,
      toggleText: '처리 중...',
      toggleClass: 'btn btn-outline btn-sm',
      showTest: false,
      busy: true
    });
    try {
      const endpoint = _currentPushSubscription.endpoint;
      await _currentPushSubscription.unsubscribe();
      await fetch('/api/push/unsubscribe', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ endpoint })
      });
      _currentPushSubscription = null;
    } catch (err) {
      alert('알림 해제 중 오류가 발생했습니다: ' + err.message);
    }
    if (window.currentUser) await initPwaPushUI(window.currentUser);
    return;
  }

  // 신규 구독 (iOS Safari는 반드시 클릭 이벤트 내에서 requestPermission 호출 필요)
  try {
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') {
      if (window.currentUser) await initPwaPushUI(window.currentUser);
      alert('알림 권한이 허용되지 않았습니다.');
      return;
    }

    _renderPushBarState({
      visible: true,
      badgeClass: 'pill-info',
      badgeText: '등록 중...',
      descText: '이 기기를 푸시 알림 서버에 등록하고 있습니다.',
      showToggle: true,
      toggleText: '등록 중...',
      toggleClass: 'btn btn-sm',
      showTest: false,
      busy: true
    });

    const sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: _urlBase64ToUint8Array(_pushPublicKey)
    });
    const ok = await _syncSubscriptionToServer(sub);
    if (!ok) {
      throw new Error('서버 구독 저장에 실패했습니다.');
    }
    _currentPushSubscription = sub;
    if (window.currentUser) await initPwaPushUI(window.currentUser);
  } catch (err) {
    alert('알림 설정에 실패했습니다: ' + (err && err.message ? err.message : err));
    if (window.currentUser) await initPwaPushUI(window.currentUser);
  }
}

async function sendTestPushNotification() {
  const btn = document.getElementById('btnPushTest');
  if (btn) {
    btn.disabled = true;
    btn.innerText = '전송 중...';
  }
  try {
    const endpoint = _currentPushSubscription ? _currentPushSubscription.endpoint : null;
    const res = await fetch('/api/push/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ endpoint })
    });
    const data = await res.json();
    if (res.ok && data.sent > 0) {
      alert('테스트 알림을 전송했습니다. 잠시 후 기기 상단 알림을 확인해 주세요.');
    } else {
      alert('테스트 알림 전송 실패: ' + (data.error || (data.details && data.details.join(', ')) || '구독된 기기가 없습니다.'));
    }
  } catch (err) {
    alert('테스트 알림 통신 오류: ' + err.message);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerText = '테스트 알림';
    }
  }
}

// 페이지 로드 시 백그라운드에서 Service Worker 선등록
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    registerSentinelServiceWorker();
  });
}
