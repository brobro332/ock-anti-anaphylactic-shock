// Shared State, Navigation, Mobile Drawer/Bottom Nav & Bootstrap

  let currentAnaStatus = 'NORMAL';
  let currentAsthmaStatus = 'NORMAL';
  let selectedEpisodeId = null;
  let currentReportMode = 'summary'; // 'summary' | 'episode'
  let isTimerActive = true;
  let currentRole = localStorage.getItem('sentinel_user_role') || 'patient';
  let activeTabId = localStorage.getItem('sentinel_active_tab') || 'timer';
  let cachedTimerHistory = [];
  let showAllTimerHistory = false;
  let cachedDailyTrend14d = [];
  let selectedTrendDate = null;
  let currentMemoMode = 'template'; // 'template' (default) | 'free'
  let editingHistoryId = null;
  let uploadedBackupPayload = null;

  const STATUS_LABELS = {
    NORMAL: '정상',
    WARNING: '가려움/전조',
    ACUTE: '급성 발작',
    BIPHASIC_MONITOR: '이상성 관찰',
    COUGH: '기침/답답',
    WHEEZING: '쌕쌕거림',
    INHALER_USED: '흡입기 사용',
    CRITICAL: '호흡곤란'
  };

  function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  // ------------------ 공통 페이징 유틸리티 ------------------
  const _paginationHandlers = {};

  function paginateList(items, state) {
    const list = items || [];
    const total = list.length;
    const pageSize = Math.max(1, Number(state.pageSize) || 10);
    const totalPages = Math.max(1, Math.ceil(total / pageSize));
    if (state.page > totalPages) state.page = totalPages;
    if (state.page < 1) state.page = 1;
    const startIdx = (state.page - 1) * pageSize;
    const endIdx = Math.min(total, startIdx + pageSize);
    return {
      slice: list.slice(startIdx, endIdx),
      total,
      totalPages,
      startIdx,
      endIdx,
      page: state.page,
      pageSize
    };
  }

  function renderPaginationBar(containerId, state, totalItems, onChange, sizeOptions) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const sizes = sizeOptions || [10, 20, 50];
    const pageSize = Math.max(1, Number(state.pageSize) || sizes[0]);
    const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));
    if (state.page > totalPages) state.page = totalPages;
    if (state.page < 1) state.page = 1;

    if (totalItems === 0) {
      el.style.display = 'none';
      el.innerHTML = '';
      return;
    }

    _paginationHandlers[containerId] = { state, onChange };
    el.style.display = 'flex';

    const startNum = (state.page - 1) * pageSize + 1;
    const endNum = Math.min(totalItems, state.page * pageSize);

    const pages = [];
    if (totalPages <= 7) {
      for (let p = 1; p <= totalPages; p++) pages.push(p);
    } else {
      pages.push(1);
      if (state.page > 3) pages.push('...');
      const from = Math.max(2, state.page - 1);
      const to = Math.min(totalPages - 1, state.page + 1);
      for (let p = from; p <= to; p++) pages.push(p);
      if (state.page < totalPages - 2) pages.push('...');
      pages.push(totalPages);
    }

    const pageBtnsHtml = totalPages > 1 ? `
      <div class="pagination-pages">
        <button type="button" class="pg-btn" ${state.page <= 1 ? 'disabled' : ''} onclick="_onPaginationGo('${containerId}', ${state.page - 1})">이전</button>
        ${pages.map(p => p === '...'
          ? '<span class="pg-ellipsis">...</span>'
          : `<button type="button" class="pg-btn ${p === state.page ? 'active' : ''}" onclick="_onPaginationGo('${containerId}', ${p})">${p}</button>`
        ).join('')}
        <button type="button" class="pg-btn" ${state.page >= totalPages ? 'disabled' : ''} onclick="_onPaginationGo('${containerId}', ${state.page + 1})">다음</button>
      </div>
    ` : '';

    const sizeSelectHtml = totalItems > sizes[0] ? `
      <select class="pg-size-select" aria-label="페이지당 표시 건수" onchange="_onPaginationSize('${containerId}', this.value)">
        ${sizes.map(sz => `<option value="${sz}" ${sz === pageSize ? 'selected' : ''}>${sz}개씩</option>`).join('')}
      </select>
    ` : '';

    el.innerHTML = `
      <div class="pagination-info">총 <strong>${totalItems}</strong>건 (${startNum}~${endNum} 표시)</div>
      <div class="pagination-controls">
        ${sizeSelectHtml}
        ${pageBtnsHtml}
      </div>
    `;
  }

  function _onPaginationGo(containerId, nextPage) {
    const h = _paginationHandlers[containerId];
    if (!h) return;
    h.state.page = nextPage;
    h.onChange();
  }

  function _onPaginationSize(containerId, nextSize) {
    const h = _paginationHandlers[containerId];
    if (!h) return;
    h.state.pageSize = parseInt(nextSize, 10) || 10;
    h.state.page = 1;
    h.onChange();
  }

  // ------------------ 모바일 사이드바 드로어 제어 ------------------
  function toggleMobileSidebar() {
    const sb = document.getElementById('appSidebar');
    const bd = document.getElementById('sidebarBackdrop');
    const isOpen = sb.classList.toggle('mobile-open');
    bd.classList.toggle('open', isOpen);
  }
  function closeMobileSidebar() {
    document.getElementById('appSidebar').classList.remove('mobile-open');
    document.getElementById('sidebarBackdrop').classList.remove('open');
  }

  function renderMobileBottomNav(role) {
    const container = document.getElementById('mobileBottomNavInner');
    const items = Array.from(document.querySelectorAll(`.nav-item[data-role="${role}"]`));
    const shortLabels = {
      timer: '타이머',
      meals: '식단',
      condition: '컨디션',
      emergency: '응급',
      memo: 'AI메모',
      report: '진료보고서',
      admin: '계정/세션',
      system: '백업/검증'
    };
    container.innerHTML = items.map(item => {
      const tab = item.dataset.tab;
      const svg = item.querySelector('svg') ? item.querySelector('svg').outerHTML : '';
      const activeCls = (tab === activeTabId) ? 'active' : '';
      return `
        <button type="button" class="mobile-tab-btn ${activeCls}" onclick="switchTab('${tab}')">
          ${svg}
          <span>${shortLabels[tab] || tab}</span>
        </button>
      `;
    }).join('');
  }

  // ------------------ 역할 모드 전환 ------------------
  function switchRole(role) {
    if (window.currentUser && !(window.currentUser.allowed_modes || []).includes(role)) {
      alert("현재 계정 권한으로는 해당 모드에 접근할 수 없습니다.");
      return;
    }
    currentRole = role;
    localStorage.setItem('sentinel_user_role', role);

    document.getElementById('roleBtnPatient').className = 'role-btn' + (role === 'patient' ? ' active-patient' : '');
    document.getElementById('roleBtnCaregiver').className = 'role-btn' + (role === 'caregiver' ? ' active-caregiver' : '');
    document.getElementById('roleBtnDeveloper').className = 'role-btn' + (role === 'developer' ? ' active-developer' : '');

    document.getElementById('patientWelcomeBanner').style.display = (role === 'patient') ? 'flex' : 'none';
    document.getElementById('caregiverWelcomeBanner').style.display = (role === 'caregiver') ? 'flex' : 'none';
    document.getElementById('developerWelcomeBanner').style.display = (role === 'developer') ? 'flex' : 'none';

    const navItems = document.querySelectorAll('.nav-item');
    let firstVisibleTab = null;
    navItems.forEach(item => {
      if (item.dataset.role === role) {
        item.style.display = 'flex';
        if (!firstVisibleTab) firstVisibleTab = item.dataset.tab;
      } else {
        item.style.display = 'none';
      }
    });

    const sidebarBanner = document.getElementById('sidebarRoleBanner');
    const roleAvatar = document.getElementById('roleAvatar');
    const roleTitle = document.getElementById('roleTitle');
    const roleDesc = document.getElementById('roleDesc');

    if (role === 'patient') {
      sidebarBanner.className = 'sidebar-role-card patient';
      roleAvatar.innerText = 'PT';
      roleTitle.innerText = '환자 모드 (당사자)';
      roleDesc.innerText = '식후 타이머, 식단 분석, 컨디션 체크';
    } else if (role === 'caregiver') {
      sidebarBanner.className = 'sidebar-role-card caregiver';
      roleAvatar.innerText = 'CG';
      roleTitle.innerText = '보호자 모드 (전담 케어)';
      roleDesc.innerText = '추이 종합 보고서 및 에피소드 관리';
    } else {
      sidebarBanner.className = 'sidebar-role-card developer';
      roleAvatar.innerText = 'SYS';
      roleTitle.innerText = '개발자 모드 (시스템)';
      roleDesc.innerText = '무결성 검증, 백업 및 복원';
    }

    const currentTabItem = document.querySelector(`.nav-item[data-tab="${activeTabId}"][data-role="${role}"]`);
    if (!currentTabItem && firstVisibleTab) {
      switchTab(firstVisibleTab);
    } else if (currentTabItem) {
      switchTab(activeTabId);
    }
  }

  // ------------------ 사이드바 탭 전환 ------------------
  function switchTab(tabId) {
    activeTabId = tabId;
    localStorage.setItem('sentinel_active_tab', tabId);
    closeMobileSidebar();

    document.querySelectorAll('.nav-item').forEach(btn => {
      btn.classList.toggle('active', btn.getAttribute('data-tab') === tabId);
    });
    document.querySelectorAll('.view-pane').forEach(pane => {
      pane.classList.remove('active-view');
    });
    const targetPane = document.getElementById(`view-${tabId}`);
    if (targetPane) targetPane.classList.add('active-view');

    const mainEl = document.querySelector('main.app-main');
    if (mainEl) mainEl.scrollTop = 0;
    window.scrollTo(0, 0);

    renderMobileBottomNav(currentRole);

    if (tabId === 'report') {
      refreshCurrentReport();
    } else if (tabId === 'timer') {
      loadTimerHistory();
    } else if (tabId === 'meals') {
      loadTimerHistory();
      loadMealAnalytics();
      syncPlannerCofactorFromTracker();
    } else if (tabId === 'condition') {
      loadConditionHistory();
    } else if (tabId === 'admin') {
      if (typeof loadAdminConsole === 'function') loadAdminConsole();
    } else if (tabId === 'system') {
      runSystemVerify();
      loadBackupsList();
    }
  }

  // ------------------ 브리핑 대본 복사 ------------------
  function copyBriefingScript() {
    const text = document.getElementById('briefingScriptText').innerText.trim();
    navigator.clipboard.writeText(text).then(() => {
      alert('119 구급대원 브리핑 멘트가 복사되었습니다.');
    }).catch(() => {
      alert(text);
    });
  }


// ------------------ 인증 완료 후 앱 데이터 초기화 ------------------
let _timerIntervalStarted = false;
let _templateRowInitialized = false;

function bootAppData(user) {
  const allowed = user.allowed_modes || [];
  if (allowed.includes('patient')) {
    if (!_templateRowInitialized) {
      if (typeof switchMemoMode === 'function') switchMemoMode('template');
      if (typeof addTemplateTimelineRow === 'function') addTemplateTimelineRow();
      if (typeof updateMealCutoffPlanner === 'function') updateMealCutoffPlanner();
      _templateRowInitialized = true;
    }
    initTimerState();
    loadLatestConditionStatus();
    loadTimerHistory();
    loadConditionHistory();
    if (typeof loadMealAnalytics === 'function') loadMealAnalytics();
  }
  if (allowed.includes('developer')) {
    if (typeof loadAdminUsers === 'function') loadAdminUsers();
  }
  if (!_timerIntervalStarted) {
    setInterval(calcTimer, 1000);
    _timerIntervalStarted = true;
  }
}

  function getLocalDateStr(d) {
    const dt = d || new Date();
    const y = dt.getFullYear();
    const m = String(dt.getMonth() + 1).padStart(2, '0');
    const day = String(dt.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

window.onload = function() {
  const todayStr = getLocalDateStr();
  const memoDateEl = document.getElementById('memoDateInput');
  if (memoDateEl) memoDateEl.value = todayStr;
  checkAuthAndBoot();
};
