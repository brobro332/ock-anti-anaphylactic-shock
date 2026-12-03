// Session Authentication, Signup, Password Change & RBAC Visibility

var currentUser = null;

const ROLE_DISPLAY_NAMES = {
  patient: '환자',
  caregiver: '보호자',
  admin: '관리자'
};

function showAuthTab(mode) {
  document.getElementById('authTabLogin').classList.toggle('active', mode === 'login');
  document.getElementById('authTabRegister').classList.toggle('active', mode === 'register');
  document.getElementById('loginFormPanel').style.display = (mode === 'login') ? 'block' : 'none';
  document.getElementById('registerFormPanel').style.display = (mode === 'register') ? 'block' : 'none';
  setAuthMessage('', '');
}

function setAuthMessage(text, type) {
  const el = document.getElementById('authMessageBox');
  if (!el) return;
  if (!text) {
    el.className = 'auth-msg';
    el.innerText = '';
  } else {
    el.className = 'auth-msg ' + (type || 'error');
    el.innerText = text;
  }
}

function showAuthOverlay(noticeMsg) {
  currentUser = null;
  document.getElementById('authOverlay').style.display = 'flex';
  document.getElementById('appShell').style.display = 'none';
  showAuthTab('login');
  if (noticeMsg) setAuthMessage(noticeMsg, 'error');
}

function hideAuthOverlay() {
  document.getElementById('authOverlay').style.display = 'none';
  document.getElementById('appShell').style.display = 'flex';
}

function applyUserRolePermissions(user) {
  currentUser = user;
  const allowed = user.allowed_modes || [];

  const btnPatient = document.getElementById('roleBtnPatient');
  const btnCaregiver = document.getElementById('roleBtnCaregiver');
  const btnDeveloper = document.getElementById('roleBtnDeveloper');

  btnPatient.style.display = allowed.includes('patient') ? 'inline-flex' : 'none';
  btnCaregiver.style.display = allowed.includes('caregiver') ? 'inline-flex' : 'none';
  btnDeveloper.style.display = allowed.includes('developer') ? 'inline-flex' : 'none';

  const roleLabel = ROLE_DISPLAY_NAMES[user.role] || user.role;
  const chip = document.getElementById('headerUserChip');
  if (chip) chip.innerText = `${user.username} (${roleLabel})`;

  const expEl = document.getElementById('sidebarSessionExpiry');
  if (expEl && user.expires_at) {
    expEl.innerText = '세션 만료: ' + String(user.expires_at).slice(0, 10) + ' (최대 ' + String(user.absolute_expires_at || '').slice(0, 10) + ')';
  }

  let initialMode = localStorage.getItem('sentinel_user_role') || allowed[0] || 'caregiver';
  if (!allowed.includes(initialMode)) {
    initialMode = allowed[0] || 'caregiver';
  }
  switchRole(initialMode);
}

async function checkAuthAndBoot() {
  try {
    const res = await fetch('/api/auth/me', { credentials: 'same-origin' });
    const data = await res.json();
    if (data && data.authenticated && data.user) {
      hideAuthOverlay();
      applyUserRolePermissions(data.user);
      bootAppData(data.user);
    } else {
      showAuthOverlay('');
    }
  } catch (err) {
    showAuthOverlay('서버 연결 확인 중 오류가 발생했습니다.');
  }
}

async function submitLogin(e) {
  if (e) e.preventDefault();
  const username = document.getElementById('loginUsername').value.trim();
  const password = document.getElementById('loginPassword').value;
  if (!username || !password) {
    setAuthMessage('아이디와 비밀번호를 입력해 주세요.', 'error');
    return;
  }
  const btn = document.getElementById('btnLoginSubmit');
  btn.disabled = true;
  btn.innerText = '로그인 중...';
  try {
    const data = await apiJson('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password })
    });
    document.getElementById('loginPassword').value = '';
    setAuthMessage('', '');
    hideAuthOverlay();
    applyUserRolePermissions(data.user);
    bootAppData(data.user);
  } catch (err) {
    setAuthMessage(err.message || '로그인에 실패했습니다.', 'error');
  } finally {
    btn.disabled = false;
    btn.innerText = '로그인';
  }
}

async function submitRegister(e) {
  if (e) e.preventDefault();
  const username = document.getElementById('regUsername').value.trim();
  const displayName = document.getElementById('regDisplayName').value.trim();
  const password = document.getElementById('regPassword').value;
  const password2 = document.getElementById('regPasswordConfirm').value;

  if (!username || !password) {
    setAuthMessage('아이디와 비밀번호를 입력해 주세요.', 'error');
    return;
  }
  if (password !== password2) {
    setAuthMessage('비밀번호 확인이 일치하지 않습니다.', 'error');
    return;
  }

  const btn = document.getElementById('btnRegisterSubmit');
  btn.disabled = true;
  btn.innerText = '신청 중...';
  try {
    const data = await apiJson('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify({ username, display_name: displayName, password })
    });
    document.getElementById('regUsername').value = '';
    document.getElementById('regDisplayName').value = '';
    document.getElementById('regPassword').value = '';
    document.getElementById('regPasswordConfirm').value = '';
    showAuthTab('login');
    setAuthMessage(data.message || '가입 신청이 완료되었습니다. 관리자 승인 후 로그인하세요.', 'success');
  } catch (err) {
    setAuthMessage(err.message || '회원가입 신청에 실패했습니다.', 'error');
  } finally {
    btn.disabled = false;
    btn.innerText = '회원가입 신청 (관리자 승인 필요)';
  }
}

async function logoutUser() {
  try {
    await apiJson('/api/auth/logout', { method: 'POST', body: JSON.stringify({}) });
  } catch (err) {
    console.error('Logout error:', err);
  }
  showAuthOverlay('로그아웃되었습니다.');
}

function openChangePasswordModal() {
  document.getElementById('chgCurrPw').value = '';
  document.getElementById('chgNewPw').value = '';
  document.getElementById('chgNewPw2').value = '';
  document.getElementById('changePwModal').classList.add('open');
}

function closeChangePasswordModal() {
  document.getElementById('changePwModal').classList.remove('open');
}

async function submitChangeOwnPassword(e) {
  if (e) e.preventDefault();
  const curr = document.getElementById('chgCurrPw').value;
  const npw = document.getElementById('chgNewPw').value;
  const npw2 = document.getElementById('chgNewPw2').value;
  if (npw !== npw2) {
    alert('새 비밀번호 확인이 일치하지 않습니다.');
    return;
  }
  try {
    await apiJson('/api/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ current_password: curr, new_password: npw })
    });
    closeChangePasswordModal();
    alert('비밀번호가 변경되었습니다. 다른 기기의 세션은 모두 자동 만료되었습니다.');
  } catch (err) {
    alert('비밀번호 변경 실패: ' + err.message);
  }
}
