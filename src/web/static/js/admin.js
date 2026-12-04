// Admin Console: Signup Approval, Account Management, Password Reset & Active Session Control

const USER_STATUS_BADGES = {
  PENDING: '<span class="pill pill-warning">승인 대기</span>',
  APPROVED: '<span class="pill pill-safe">정상</span>',
  REJECTED: '<span class="pill pill-neutral">거절됨</span>',
  SUSPENDED: '<span class="pill pill-danger">정지됨</span>'
};

let cachedAdminPending = [];
let cachedAdminUsers = [];
let cachedAdminSessions = [];
const adminPendingPageState = { page: 1, pageSize: 10 };
const adminUsersPageState = { page: 1, pageSize: 10 };
const adminSessionsPageState = { page: 1, pageSize: 10 };

function loadAdminConsole() {
  loadAdminUsers();
  loadAdminSessions();
}

function renderAdminPendingTable() {
  const pBody = document.getElementById('adminPendingTableBody');
  if (!pBody) return;
  if (!cachedAdminPending.length) {
    pBody.innerHTML = '<tr><td colspan="5" style="text-align:center; color:var(--text-muted);">승인 대기 중인 가입 신청이 없습니다.</td></tr>';
    renderPaginationBar('adminPendingPagination', adminPendingPageState, 0, renderAdminPendingTable);
    return;
  }
  const { slice, total } = paginateList(cachedAdminPending, adminPendingPageState);
  pBody.innerHTML = slice.map(u => `
    <tr>
      <td data-label="아이디"><strong>${escapeHtml(u.username)}</strong></td>
      <td data-label="표시 이름">${escapeHtml(u.display_name)}</td>
      <td data-label="신청 일시" style="white-space:nowrap;">${escapeHtml(String(u.created_at || '').slice(0, 16).replace('T', ' '))}</td>
      <td data-label="승인 권한">
        <select id="approveRole_${u.id}" style="width:110px; padding:4px; font-size:0.78rem;">
          <option value="patient" selected>환자</option>
          <option value="caregiver">보호자</option>
          <option value="admin">관리자</option>
        </select>
      </td>
      <td data-label="처리" class="td-actions" style="white-space:nowrap;">
        <button class="btn-sm-edit" style="background:#059669; color:#fff;" onclick="adminApproveUser(${u.id})">승인</button>
        <button class="btn-sm-del" onclick="adminRejectUser(${u.id})">거절</button>
      </td>
    </tr>
  `).join('');
  renderPaginationBar('adminPendingPagination', adminPendingPageState, total, renderAdminPendingTable, [10, 20, 50]);
}

function renderAdminUsersTable() {
  const uBody = document.getElementById('adminUsersTableBody');
  if (!uBody) return;
  if (!cachedAdminUsers.length) {
    uBody.innerHTML = '<tr><td colspan="7" style="text-align:center; color:var(--text-muted);">등록된 계정이 없습니다.</td></tr>';
    renderPaginationBar('adminUsersPagination', adminUsersPageState, 0, renderAdminUsersTable);
    return;
  }
  const { slice, total } = paginateList(cachedAdminUsers, adminUsersPageState);
  uBody.innerHTML = slice.map(u => {
    const isSelf = currentUser && u.id === currentUser.id;
    const lastLogin = u.last_login_at ? String(u.last_login_at).slice(0, 16).replace('T', ' ') : '-';
    const toggleStatusBtn = u.status === 'SUSPENDED'
      ? `<button class="btn-sm-edit" style="background:#d1fae5; color:#065f46;" onclick="adminSetUserStatus(${u.id}, 'APPROVED')">정지 해제</button>`
      : (u.status === 'APPROVED' && !isSelf
          ? `<button class="btn-sm-del" onclick="adminSetUserStatus(${u.id}, 'SUSPENDED')">정지</button>`
          : '');
    return `
      <tr>
        <td data-label="아이디"><strong>${escapeHtml(u.username)}</strong> ${isSelf ? '<span class="pill pill-info">본인</span>' : ''}</td>
        <td data-label="이름">${escapeHtml(u.display_name)}</td>
        <td data-label="권한">
          <select onchange="adminChangeUserRole(${u.id}, this.value)" style="width:105px; padding:4px; font-size:0.78rem;">
            <option value="patient" ${u.role==='patient'?'selected':''}>환자</option>
            <option value="caregiver" ${u.role==='caregiver'?'selected':''}>보호자</option>
            <option value="admin" ${u.role==='admin'?'selected':''}>관리자</option>
          </select>
        </td>
        <td data-label="상태">${USER_STATUS_BADGES[u.status] || escapeHtml(u.status)}</td>
        <td data-label="활성 세션">${u.active_sessions || 0}개</td>
        <td data-label="최근 로그인" style="white-space:nowrap;">${escapeHtml(lastLogin)}</td>
        <td data-label="관리" class="td-actions" style="white-space:nowrap;">
          <button class="btn-sm-edit" onclick="adminResetPassword(${u.id}, '${escapeHtml(u.username)}')">비번 초기화</button>
          ${toggleStatusBtn}
        </td>
      </tr>
    `;
  }).join('');
  renderPaginationBar('adminUsersPagination', adminUsersPageState, total, renderAdminUsersTable, [10, 20, 50]);
}

function loadAdminUsers() {
  apiJson('/api/admin/users')
    .then(data => {
      cachedAdminUsers = data.users || [];
      cachedAdminPending = cachedAdminUsers.filter(u => u.status === 'PENDING');
      const badge = document.getElementById('navAdminPendingBadge');
      if (badge) {
        badge.innerText = cachedAdminPending.length ? `대기 ${cachedAdminPending.length}` : 'OK';
        badge.className = 'nav-badge ' + (cachedAdminPending.length ? 'badge-warning' : 'badge-safe');
      }
      renderAdminPendingTable();
      renderAdminUsersTable();
    }).catch(err => alert('계정 목록 조회 실패: ' + err.message));
}

function adminApproveUser(userId) {
  const role = document.getElementById(`approveRole_${userId}`)?.value || 'patient';
  apiJson('/api/admin/users/approve', { method: 'POST', body: JSON.stringify({ user_id: userId, role }) })
    .then(() => { loadAdminUsers(); })
    .catch(err => alert('승인 실패: ' + err.message));
}

function adminRejectUser(userId) {
  if (!confirm('이 회원가입 신청을 거절하시겠습니까?')) return;
  apiJson('/api/admin/users/reject', { method: 'POST', body: JSON.stringify({ user_id: userId }) })
    .then(() => { loadAdminUsers(); })
    .catch(err => alert('거절 실패: ' + err.message));
}

function adminChangeUserRole(userId, role) {
  apiJson('/api/admin/users/role', { method: 'POST', body: JSON.stringify({ user_id: userId, role }) })
    .then(() => { loadAdminUsers(); })
    .catch(err => { alert('권한 변경 실패: ' + err.message); loadAdminUsers(); });
}

function adminSetUserStatus(userId, status) {
  const label = status === 'SUSPENDED' ? '계정을 정지하고 모든 활성 세션을 즉시 끊으시겠습니까?' : '계정 정지를 해제하시겠습니까?';
  if (!confirm(label)) return;
  apiJson('/api/admin/users/status', { method: 'POST', body: JSON.stringify({ user_id: userId, status }) })
    .then(() => { loadAdminConsole(); })
    .catch(err => alert('상태 변경 실패: ' + err.message));
}

function adminResetPassword(userId, username) {
  const customPw = prompt(
    `[${username}] 계정의 비밀번호를 초기화합니다.\n새 비밀번호(6자 이상)를 직접 입력하거나, 비워두고 [확인]을 누르면 임시 비밀번호를 자동 생성합니다.\n(초기화 즉시 해당 계정의 기존 세션이 모두 종료됩니다.)`,
    ''
  );
  if (customPw === null) return;
  apiJson('/api/admin/users/reset-password', {
    method: 'POST',
    body: JSON.stringify({ user_id: userId, new_password: customPw.trim() || null })
  })
  .then(res => {
    alert(`[비밀번호 초기화 완료]\n계정: ${res.username}\n새 비밀번호: ${res.temp_password}\n\n안전한 곳에 전달/보관해 주세요. 기존 세션은 모두 만료되었습니다.`);
    if (currentUser && currentUser.id === userId) {
      showAuthOverlay('본인 계정의 비밀번호가 초기화되어 로그아웃되었습니다. 새 비밀번호로 로그인해 주세요.');
    } else {
      loadAdminConsole();
    }
  })
  .catch(err => alert('비밀번호 초기화 실패: ' + err.message));
}

function summarizeUserAgent(ua) {
  if (!ua) return '-';
  let os = '기타 OS';
  if (/iPhone|iPad/i.test(ua)) os = 'iOS';
  else if (/Android/i.test(ua)) os = 'Android';
  else if (/Windows/i.test(ua)) os = 'Windows';
  else if (/Mac OS X|Macintosh/i.test(ua)) os = 'macOS';
  else if (/Linux/i.test(ua)) os = 'Linux';

  let browser = '브라우저';
  if (/Edg\//i.test(ua)) browser = 'Edge';
  else if (/Whale\//i.test(ua)) browser = 'Whale';
  else if (/SamsungBrowser/i.test(ua)) browser = 'Samsung';
  else if (/Chrome\//i.test(ua)) browser = 'Chrome';
  else if (/Firefox\//i.test(ua)) browser = 'Firefox';
  else if (/Safari\//i.test(ua)) browser = 'Safari';

  return `${browser} / ${os}`;
}

function renderAdminSessionsTable() {
  const tbody = document.getElementById('adminSessionsTableBody');
  if (!tbody) return;
  if (!cachedAdminSessions.length) {
    tbody.innerHTML = '<tr><td colspan="7" style="text-align:center; color:var(--text-muted);">활성 세션이 없습니다.</td></tr>';
    renderPaginationBar('adminSessionsPagination', adminSessionsPageState, 0, renderAdminSessionsTable);
    return;
  }
  const { slice, total } = paginateList(cachedAdminSessions, adminSessionsPageState);
  tbody.innerHTML = slice.map(s => {
    const uaSummary = summarizeUserAgent(s.user_agent);
    const lastSeen = String(s.last_seen_at || '').slice(0, 16).replace('T', ' ');
    const exp = String(s.expires_at || '').slice(0, 10);
    const absExp = String(s.absolute_expires_at || '').slice(0, 10);
    return `
      <tr>
        <td data-label="계정"><strong>${escapeHtml(s.username)}</strong> ${s.is_current ? '<span class="pill pill-info">현재 세션</span>' : ''}</td>
        <td data-label="권한"><span class="pill pill-neutral">${escapeHtml(ROLE_DISPLAY_NAMES[s.role] || s.role)}</span></td>
        <td data-label="접속 IP" style="white-space:nowrap;">${escapeHtml(s.ip_address || '-')}</td>
        <td data-label="기기/브라우저" title="${escapeHtml(s.user_agent || '')}" style="white-space:nowrap;">${escapeHtml(uaSummary)}</td>
        <td data-label="최근 활동" style="white-space:nowrap;">${escapeHtml(lastSeen)}</td>
        <td data-label="만료 예정" style="white-space:nowrap;">${escapeHtml(exp)} (최대 ${escapeHtml(absExp)})</td>
        <td data-label="제어" class="td-actions" style="white-space:nowrap;">
          <button class="btn-sm-edit" style="background:#e2e8f0; color:#334155;" onclick="adminRevokeSession(${s.id}, ${s.is_current ? 'true' : 'false'})">세션 끊기</button>
          ${(!s.is_current && (!currentUser || s.user_id !== currentUser.id)) ? `<button class="btn-sm-del" style="background:#991b1b; color:#fff; margin-left:4px;" onclick="adminRevokeAndSuspend(${s.user_id}, '${escapeHtml(s.username)}')">전체끊기+정지</button>` : ''}
        </td>
      </tr>
    `;
  }).join('');
  renderPaginationBar('adminSessionsPagination', adminSessionsPageState, total, renderAdminSessionsTable, [10, 20, 50]);
}

function loadAdminSessions() {
  apiJson('/api/admin/sessions')
    .then(data => {
      cachedAdminSessions = data.sessions || [];
      document.getElementById('adminActiveSessionCount').innerText = cachedAdminSessions.length;
      renderAdminSessionsTable();
    }).catch(err => alert('세션 목록 조회 실패: ' + err.message));
}

function adminRevokeSession(sessionId, isCurrent) {
  const msg = isCurrent ? '현재 로그인 중인 본인 세션을 끊으시겠습니까? 즉시 로그아웃됩니다.' : '이 세션을 즉시 강제 종료하시겠습니까?';
  if (!confirm(msg)) return;
  apiJson('/api/admin/sessions/revoke', { method: 'POST', body: JSON.stringify({ session_id: sessionId }) })
    .then(() => {
      if (isCurrent) showAuthOverlay('세션이 종료되었습니다.');
      else loadAdminConsole();
    }).catch(err => alert('세션 종료 실패: ' + err.message));
}

function adminRevokeAndSuspend(userId, username) {
  if (!confirm(`[악성 유저 차단] '${username}' 계정의 모든 세션을 즉시 강제 종료하고 계정을 정지(SUSPENDED)하시겠습니까?`)) return;
  apiJson('/api/admin/sessions/revoke-user', {
    method: 'POST',
    body: JSON.stringify({ user_id: userId, suspend_user: true })
  })
  .then(res => {
    alert(`차단 완료: 세션 ${res.revoked_count}건 종료 및 계정 정지 처리됨.`);
    loadAdminConsole();
  }).catch(err => alert('차단 실패: ' + err.message));
}
