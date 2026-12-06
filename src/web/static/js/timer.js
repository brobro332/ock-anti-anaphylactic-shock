// Post-Meal Safety Timer, Target Completion Time & Inline Meal Editing

  const FIXED_BASE_SAFE_HOURS = 4.0;
  const FOOD_ALLERGEN_SET = new Set(['밀가루', '새우', '갑각류', '계란']);
  const ALCOHOL_TAG_SET = new Set(['알코올', '음주']);
  let activeTimerSnapshot = null;

  // ------------------ 날짜·시각 유틸리티 ------------------
  function getOffsetDateStr(offsetDays) {
    const d = new Date();
    d.setDate(d.getDate() + (offsetDays || 0));
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

  function parseMealDateTime(dateStr, timeStr) {
    const now = new Date();
    const [mealH, mealM] = (timeStr || '00:00').split(':').map(Number);
    if (dateStr && /^\d{4}-\d{2}-\d{2}$/.test(dateStr)) {
      const [y, mo, d] = dateStr.split('-').map(Number);
      return new Date(y, mo - 1, d, mealH || 0, mealM || 0, 0);
    }
    const dt = new Date(now.getFullYear(), now.getMonth(), now.getDate(), mealH || 0, mealM || 0, 0);
    if (dt.getTime() > now.getTime() + 6 * 3600 * 1000) {
      dt.setDate(dt.getDate() - 1);
    }
    return dt;
  }

  function formatTargetDateTime(targetDate, nowDate) {
    const targetDay = new Date(targetDate.getFullYear(), targetDate.getMonth(), targetDate.getDate());
    const nowDay = new Date(nowDate.getFullYear(), nowDate.getMonth(), nowDate.getDate());
    const diffDays = Math.round((targetDay - nowDay) / 86400000);
    const h = String(targetDate.getHours()).padStart(2, '0');
    const m = String(targetDate.getMinutes()).padStart(2, '0');
    if (diffDays === 0) return `오늘 ${h}:${m}`;
    if (diffDays === 1) return `익일 ${h}:${m}`;
    if (diffDays === -1) return `전날 ${h}:${m}`;
    const mo = String(targetDate.getMonth() + 1).padStart(2, '0');
    const d = String(targetDate.getDate()).padStart(2, '0');
    return `${mo}-${d} ${h}:${m}`;
  }

  function formatMealStartDisplay(dateStr, timeStr) {
    const todayStr = getOffsetDateStr(0);
    const yesterdayStr = getOffsetDateStr(-1);
    if (!dateStr || dateStr === todayStr) return timeStr || '--:--';
    if (dateStr === yesterdayStr) return `어제 ${timeStr || '--:--'}`;
    return `${dateStr.slice(5)} ${timeStr || '--:--'}`;
  }

  function syncMealDateQuickButtons() {
    const dateVal = document.getElementById('mealDateInput')?.value || '';
    const todayBtn = document.getElementById('btnMealDateToday');
    const yestBtn = document.getElementById('btnMealDateYesterday');
    if (todayBtn) todayBtn.classList.toggle('active', dateVal === getOffsetDateStr(0));
    if (yestBtn) yestBtn.classList.toggle('active', dateVal === getOffsetDateStr(-1));
  }

  function showMealDateHint(text) {
    const el = document.getElementById('mealDateAutoHint');
    if (!el) return;
    if (text) {
      el.innerText = text;
      el.style.display = 'block';
    } else {
      el.innerText = '';
      el.style.display = 'none';
    }
  }

  function renderTriggerPills(tags) {
    if (!tags || !tags.length) return '<span style="color:var(--text-muted);">없음</span>';
    return tags.map(t => {
      const cls = ALCOHOL_TAG_SET.has(t) ? 'pill-alcohol' : 'pill-danger';
      return `<span class="pill ${cls}" style="margin-right:3px;">${escapeHtml(t)}</span>`;
    }).join('');
  }

  function computeTriggerBuffers(tags, cofactors) {
    const list = tags || [];
    const cofs = cofactors || [];
    const algBuf = list.some(t => FOOD_ALLERGEN_SET.has(t)) ? 1.0 : 0.0;
    const alcBuf = list.some(t => ALCOHOL_TAG_SET.has(t)) ? 1.0 : 0.0;
    const cofBuf = cofs.length > 0 ? 0.5 : 0.0;
    return { algBuf, alcBuf, cofBuf, totalBuf: algBuf + alcBuf + cofBuf };
  }

  function getFormTimerConfig() {
    const mealDateEl = document.getElementById('mealDateInput');
    const mealDate = (mealDateEl && mealDateEl.value) ? mealDateEl.value : getOffsetDateStr(0);
    return {
      meal_date: mealDate,
      meal_time: document.getElementById('mealTimeInput')?.value || '',
      safe_hours: FIXED_BASE_SAFE_HOURS,
      allergen_tags: getSelectedAllergens(),
      cofactor_tags: getSelectedCofactors(),
      meal_type: document.getElementById('mealTypeSelect')?.value || '저녁',
      meal_desc: (document.getElementById('mealDescInput')?.value || '').trim()
    };
  }

  function applyTimerConfigToForm(cfg) {
    if (!cfg) return;
    const dateEl = document.getElementById('mealDateInput');
    if (dateEl) dateEl.value = cfg.meal_date || getOffsetDateStr(0);
    if (cfg.meal_time) document.getElementById('mealTimeInput').value = cfg.meal_time;
    if (cfg.meal_type) document.getElementById('mealTypeSelect').value = cfg.meal_type;
    if (cfg.meal_desc !== undefined) document.getElementById('mealDescInput').value = cfg.meal_desc;

    const tags = cfg.allergen_tags || [];
    document.getElementById('algWheat').checked = tags.includes('밀가루');
    document.getElementById('algShrimp').checked = tags.includes('새우') || tags.includes('갑각류');
    document.getElementById('algEgg').checked = tags.includes('계란');
    const alcEl = document.getElementById('algAlcohol');
    if (alcEl) alcEl.checked = tags.includes('알코올') || tags.includes('음주');

    const cofs = cfg.cofactor_tags || [];
    const cofColdEl = document.getElementById('cofCold');
    const cofPeriodEl = document.getElementById('cofPeriod');
    const cofNsaidsEl = document.getElementById('cofNsaids');
    const cofFatigueEl = document.getElementById('cofFatigue');
    if (cofColdEl) cofColdEl.checked = cofs.includes('감기');
    if (cofPeriodEl) cofPeriodEl.checked = cofs.includes('생리');
    if (cofNsaidsEl) cofNsaidsEl.checked = cofs.includes('NSAIDs');
    if (cofFatigueEl) cofFatigueEl.checked = cofs.includes('고피로');

    syncMealDateQuickButtons();
  }

  function isPastOnlyFormState() {
    const cfg = getFormTimerConfig();
    if (!cfg.meal_time) return false;
    const now = new Date();
    const todayStr = getOffsetDateStr(0);
    const formDt = parseMealDateTime(cfg.meal_date, cfg.meal_time);
    const { totalBuf } = computeTriggerBuffers(cfg.allergen_tags, cfg.cofactor_tags);
    const effHours = FIXED_BASE_SAFE_HOURS + totalBuf;
    const elapsedHours = (now.getTime() - formDt.getTime()) / 3600000;

    // 1. 현재 활성 타이머가 가동 중이고, 입력한 식사가 활성 타이머보다 이전 식사인 경우
    if (isTimerActive && activeTimerSnapshot && activeTimerSnapshot.meal_time) {
      const actDt = parseMealDateTime(activeTimerSnapshot.meal_date, activeTimerSnapshot.meal_time);
      if (formDt.getTime() < actDt.getTime() - 60 * 1000) {
        return true;
      }
    }

    // 2. 과거 날짜(< 오늘)이면서 이미 안전 시간이 모두 경과한 식사인 경우
    if (cfg.meal_date < todayStr && elapsedHours >= effHours) {
      return true;
    }

    return false;
  }

  function refreshPastMealModeUI() {
    const pastOnly = isPastOnlyFormState();
    const noticeEl = document.getElementById('pastMealModeNotice');
    const primaryBtn = document.getElementById('btnStartTimerPrimary');
    const updateOnlyBtn = document.getElementById('btnUpdateTimerOnly');
    if (noticeEl) noticeEl.style.display = pastOnly ? 'block' : 'none';
    if (primaryBtn) {
      primaryBtn.innerText = pastOnly ? '과거 식단 이력에 추가 (현재 타이머 유지)' : '타이머 가동 및 이력 저장';
    }
    if (updateOnlyBtn) {
      updateOnlyBtn.style.display = pastOnly ? 'none' : '';
    }
    return pastOnly;
  }

  // ------------------ 타이머 지속성 및 초기화 ------------------
  function initTimerState() {
    const savedDate = localStorage.getItem('sentinel_meal_date');
    const savedMeal = localStorage.getItem('sentinel_meal_time');
    const savedType = localStorage.getItem('sentinel_meal_type');
    const savedDesc = localStorage.getItem('sentinel_meal_desc');
    const savedWheat = localStorage.getItem('sentinel_alg_wheat') === 'true';
    const savedShrimp = localStorage.getItem('sentinel_alg_shrimp') === 'true';
    const savedEgg = localStorage.getItem('sentinel_alg_egg') === 'true';
    const savedAlcohol = localStorage.getItem('sentinel_alg_alcohol') === 'true';
    const savedCofCold = localStorage.getItem('sentinel_cof_cold') === 'true';
    const savedCofPeriod = localStorage.getItem('sentinel_cof_period') === 'true';
    const savedCofNsaids = localStorage.getItem('sentinel_cof_nsaids') === 'true';
    const savedCofFatigue = localStorage.getItem('sentinel_cof_fatigue') === 'true';
    const savedActive = localStorage.getItem('sentinel_timer_active');

    const dateEl = document.getElementById('mealDateInput');
    if (dateEl) dateEl.value = savedDate || getOffsetDateStr(0);
    if (savedMeal) document.getElementById('mealTimeInput').value = savedMeal;
    if (savedType) document.getElementById('mealTypeSelect').value = savedType;
    if (savedDesc) document.getElementById('mealDescInput').value = savedDesc;

    document.getElementById('algWheat').checked = savedWheat;
    document.getElementById('algShrimp').checked = savedShrimp;
    document.getElementById('algEgg').checked = savedEgg;
    const alcEl = document.getElementById('algAlcohol');
    if (alcEl) alcEl.checked = savedAlcohol;

    const cofColdEl = document.getElementById('cofCold');
    const cofPeriodEl = document.getElementById('cofPeriod');
    const cofNsaidsEl = document.getElementById('cofNsaids');
    const cofFatigueEl = document.getElementById('cofFatigue');
    if (cofColdEl) cofColdEl.checked = savedCofCold;
    if (cofPeriodEl) cofPeriodEl.checked = savedCofPeriod;
    if (cofNsaidsEl) cofNsaidsEl.checked = savedCofNsaids;
    if (cofFatigueEl) cofFatigueEl.checked = savedCofFatigue;

    syncMealDateQuickButtons();

    isTimerActive = (savedActive !== 'false');
    if (isTimerActive && savedMeal) {
      activeTimerSnapshot = getFormTimerConfig();
    } else {
      activeTimerSnapshot = null;
    }

    refreshPastMealModeUI();
    if (!isTimerActive) renderStoppedTimer();
    else calcTimer();
    updateMealBadge();
    if (typeof syncPlannerCofactorFromTracker === 'function') syncPlannerCofactorFromTracker();

    fetch('/api/timer/active')
      .then(r => r.json())
      .then(data => {
        if (data && data.meal_time) {
          const loadedCfg = {
            meal_date: data.meal_date || getOffsetDateStr(0),
            meal_time: data.meal_time,
            safe_hours: FIXED_BASE_SAFE_HOURS,
            allergen_tags: data.allergen_tags || [],
            cofactor_tags: data.cofactor_tags || [],
            meal_type: data.meal_type || '저녁',
            meal_desc: data.meal_desc || ''
          };
          activeTimerSnapshot = loadedCfg;
          applyTimerConfigToForm(loadedCfg);
          isTimerActive = true;
          saveTimerToLocalStorage(loadedCfg);
          showMealDateHint('');
          refreshPastMealModeUI();
          updateMealBadge();
          calcTimer();
          if (typeof syncPlannerCofactorFromTracker === 'function') syncPlannerCofactorFromTracker();
        } else {
          isTimerActive = false;
          activeTimerSnapshot = null;
          localStorage.setItem('sentinel_timer_active', 'false');
          refreshPastMealModeUI();
          renderStoppedTimer();
        }
      }).catch(() => {});
  }

  function saveTimerToLocalStorage(cfgOverride) {
    const cfg = cfgOverride || getFormTimerConfig();
    const tags = cfg.allergen_tags || [];
    const cofs = cfg.cofactor_tags || [];
    localStorage.setItem('sentinel_meal_date', cfg.meal_date || getOffsetDateStr(0));
    localStorage.setItem('sentinel_meal_time', cfg.meal_time || '');
    localStorage.setItem('sentinel_meal_type', cfg.meal_type || '저녁');
    localStorage.setItem('sentinel_meal_desc', cfg.meal_desc || '');
    localStorage.setItem('sentinel_alg_wheat', tags.includes('밀가루'));
    localStorage.setItem('sentinel_alg_shrimp', tags.includes('새우') || tags.includes('갑각류'));
    localStorage.setItem('sentinel_alg_egg', tags.includes('계란'));
    localStorage.setItem('sentinel_alg_alcohol', tags.includes('알코올') || tags.includes('음주'));
    localStorage.setItem('sentinel_cof_cold', cofs.includes('감기'));
    localStorage.setItem('sentinel_cof_period', cofs.includes('생리'));
    localStorage.setItem('sentinel_cof_nsaids', cofs.includes('NSAIDs'));
    localStorage.setItem('sentinel_cof_fatigue', cofs.includes('고피로'));
    localStorage.setItem('sentinel_timer_active', isTimerActive ? 'true' : 'false');
  }

  function getSelectedAllergens() {
    const arr = [];
    if (document.getElementById('algWheat')?.checked) arr.push('밀가루');
    if (document.getElementById('algShrimp')?.checked) arr.push('새우');
    if (document.getElementById('algEgg')?.checked) arr.push('계란');
    if (document.getElementById('algAlcohol')?.checked) arr.push('알코올');
    return arr;
  }

  function getSelectedCofactors() {
    const arr = [];
    if (document.getElementById('cofCold')?.checked) arr.push('감기');
    if (document.getElementById('cofPeriod')?.checked) arr.push('생리');
    if (document.getElementById('cofNsaids')?.checked) arr.push('NSAIDs');
    if (document.getElementById('cofFatigue')?.checked) arr.push('고피로');
    return arr;
  }

  function updateMealBadge(cfgOverride) {
    const row = document.getElementById('timerMealRow');
    const badge = document.getElementById('timerMealInfo');
    if (!row || !badge) return;
    if (!isTimerActive) {
      row.style.display = 'none';
      return;
    }
    const cfg = cfgOverride || (isPastOnlyFormState() && activeTimerSnapshot ? activeTimerSnapshot : getFormTimerConfig());
    row.style.display = 'flex';
    const tags = cfg.allergen_tags || [];
    const cofs = cfg.cofactor_tags || [];
    const tagSuffix = tags.length ? ` | 주의: ${tags.join(', ')}` : '';
    const cofSuffix = cofs.length ? ` | 컨디션: ${cofs.join(', ')}` : '';
    badge.innerText = cfg.meal_desc ? `[${cfg.meal_type}] ${cfg.meal_desc}${tagSuffix}${cofSuffix}` : `[${cfg.meal_type}] 메뉴 미기재${tagSuffix}${cofSuffix}`;
  }

  // Requirement #1: 활성 타이머 식단 인라인 수정
  function openActiveMealEdit() {
    const src = (isPastOnlyFormState() && activeTimerSnapshot) ? activeTimerSnapshot : getFormTimerConfig();
    const tags = src.allergen_tags || [];
    const cofs = src.cofactor_tags || [];
    document.getElementById('editActiveMealType').value = src.meal_type || '저녁';
    document.getElementById('editActiveMealDesc').value = src.meal_desc || '';
    const edDate = document.getElementById('editActiveMealDate');
    const edTime = document.getElementById('editActiveMealTime');
    if (edDate) edDate.value = src.meal_date || getOffsetDateStr(0);
    if (edTime) edTime.value = src.meal_time || '20:00';
    document.getElementById('editActiveAlgWheat').checked = tags.includes('밀가루');
    document.getElementById('editActiveAlgShrimp').checked = tags.includes('새우') || tags.includes('갑각류');
    document.getElementById('editActiveAlgEgg').checked = tags.includes('계란');
    const edAlc = document.getElementById('editActiveAlgAlcohol');
    if (edAlc) edAlc.checked = tags.includes('알코올') || tags.includes('음주');
    const edCold = document.getElementById('editActiveCofCold');
    const edPeriod = document.getElementById('editActiveCofPeriod');
    const edNsaids = document.getElementById('editActiveCofNsaids');
    const edFatigue = document.getElementById('editActiveCofFatigue');
    if (edCold) edCold.checked = cofs.includes('감기');
    if (edPeriod) edPeriod.checked = cofs.includes('생리');
    if (edNsaids) edNsaids.checked = cofs.includes('NSAIDs');
    if (edFatigue) edFatigue.checked = cofs.includes('고피로');
    document.getElementById('activeMealEditPanel').style.display = 'block';
    document.getElementById('editActiveMealDesc').focus();
  }

  function closeActiveMealEdit() {
    document.getElementById('activeMealEditPanel').style.display = 'none';
  }

  function saveActiveMealEdit() {
    const updatedTags = [];
    if (document.getElementById('editActiveAlgWheat').checked) updatedTags.push('밀가루');
    if (document.getElementById('editActiveAlgShrimp').checked) updatedTags.push('새우');
    if (document.getElementById('editActiveAlgEgg').checked) updatedTags.push('계란');
    if (document.getElementById('editActiveAlgAlcohol')?.checked) updatedTags.push('알코올');

    const updatedCofs = [];
    if (document.getElementById('editActiveCofCold')?.checked) updatedCofs.push('감기');
    if (document.getElementById('editActiveCofPeriod')?.checked) updatedCofs.push('생리');
    if (document.getElementById('editActiveCofNsaids')?.checked) updatedCofs.push('NSAIDs');
    if (document.getElementById('editActiveCofFatigue')?.checked) updatedCofs.push('고피로');

    const updatedCfg = {
      meal_date: document.getElementById('editActiveMealDate')?.value || getOffsetDateStr(0),
      meal_time: document.getElementById('editActiveMealTime')?.value || document.getElementById('mealTimeInput').value,
      safe_hours: FIXED_BASE_SAFE_HOURS,
      allergen_tags: updatedTags,
      cofactor_tags: updatedCofs,
      meal_type: document.getElementById('editActiveMealType').value,
      meal_desc: document.getElementById('editActiveMealDesc').value.trim()
    };

    applyTimerConfigToForm(updatedCfg);
    activeTimerSnapshot = updatedCfg;
    closeActiveMealEdit();
    updateCurrentTimerOnly();
  }

  function updateCurrentTimerOnly() {
    const cfg = getFormTimerConfig();
    if (!cfg.meal_time) {
      alert('식사 종료 시각을 입력해 주세요.');
      return;
    }
    isTimerActive = true;
    activeTimerSnapshot = cfg;
    saveTimerToLocalStorage(cfg);
    refreshPastMealModeUI();
    updateMealBadge(cfg);
    calcTimer();
    if (typeof syncPlannerCofactorFromTracker === 'function') syncPlannerCofactorFromTracker();

    const payload = {
      meal_date: cfg.meal_date,
      meal_time: cfg.meal_time,
      safe_hours: FIXED_BASE_SAFE_HOURS,
      allergen_tags: cfg.allergen_tags,
      cofactor_tags: cfg.cofactor_tags,
      meal_type: cfg.meal_type,
      meal_desc: cfg.meal_desc,
      sync_history: true
    };
    fetch('/api/timer/active', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(() => {
      loadTimerHistory();
      if (typeof loadMealAnalytics === 'function') loadMealAnalytics();
    }).catch(() => {});
  }

  function setMealDateQuick(offsetDays) {
    const dateEl = document.getElementById('mealDateInput');
    if (!dateEl) return;
    dateEl.value = getOffsetDateStr(offsetDays);
    syncMealDateQuickButtons();
    showMealDateHint('');
    refreshPastMealModeUI();
    if (!isPastOnlyFormState()) {
      isTimerActive = true;
      saveTimerToLocalStorage();
    }
    calcTimer();
  }

  function onMealDateChange() {
    syncMealDateQuickButtons();
    showMealDateHint('');
    refreshPastMealModeUI();
    if (!isPastOnlyFormState()) {
      isTimerActive = true;
      saveTimerToLocalStorage();
    }
    calcTimer();
  }

  function onMealTimeChange() {
    const dateEl = document.getElementById('mealDateInput');
    const timeVal = document.getElementById('mealTimeInput')?.value || '';
    const todayStr = getOffsetDateStr(0);

    if (dateEl && (!dateEl.value || dateEl.value === todayStr) && timeVal) {
      const now = new Date();
      const [h, m] = timeVal.split(':').map(Number);
      const sameDayDt = new Date(now.getFullYear(), now.getMonth(), now.getDate(), h || 0, m || 0, 0);
      if (sameDayDt.getTime() > now.getTime() + 6 * 3600 * 1000) {
        const yestStr = getOffsetDateStr(-1);
        dateEl.value = yestStr;
        syncMealDateQuickButtons();
        showMealDateHint(`현재 시각보다 6시간 이상 늦은 시간이어서 '어제(${yestStr.slice(5)})' 식사로 자동 설정되었습니다.`);
      } else {
        showMealDateHint('');
      }
    } else {
      showMealDateHint('');
    }

    const pastOnly = refreshPastMealModeUI();
    if (!pastOnly) {
      isTimerActive = true;
      saveTimerToLocalStorage();
    }
    calcTimer();
  }

  function onTimerFormChange() {
    if (!isPastOnlyFormState()) {
      saveTimerToLocalStorage();
      updateMealBadge();
    }
  }

  function onAllergenChange() {
    const pastOnly = refreshPastMealModeUI();
    if (!pastOnly) {
      saveTimerToLocalStorage();
      updateMealBadge();
    }
    calcTimer();
  }

  function onCofactorChange() {
    const pastOnly = refreshPastMealModeUI();
    if (!pastOnly) {
      saveTimerToLocalStorage();
      updateMealBadge();
    }
    calcTimer();
    if (typeof syncPlannerCofactorFromTracker === 'function') syncPlannerCofactorFromTracker();
  }

  function setNowMeal() {
    const now = new Date();
    const h = String(now.getHours()).padStart(2, '0');
    const m = String(now.getMinutes()).padStart(2, '0');
    const dateEl = document.getElementById('mealDateInput');
    if (dateEl) dateEl.value = getOffsetDateStr(0);
    document.getElementById('mealTimeInput').value = `${h}:${m}`;
    syncMealDateQuickButtons();
    showMealDateHint('');
    isTimerActive = true;
    activeTimerSnapshot = getFormTimerConfig();
    saveTimerToLocalStorage(activeTimerSnapshot);
    refreshPastMealModeUI();
    calcTimer();
    startTimerManual();
  }

  function startTimerManual() {
    const cfg = getFormTimerConfig();
    if (!cfg.meal_time) {
      alert('식사 종료 시각(필수)을 입력해 주세요.');
      document.getElementById('mealTimeInput').focus();
      return;
    }

    const cofactors = getSelectedCofactors();
    const pastOnly = isPastOnlyFormState();

    // 과거 식사 단독 기록 모드: 현재 활성 타이머를 덮어쓰지 않고 이력에만 저장
    if (pastOnly) {
      const now = new Date();
      const mealDt = parseMealDateTime(cfg.meal_date, cfg.meal_time);
      const { totalBuf } = computeTriggerBuffers(cfg.allergen_tags, cofactors);
      const effHours = cfg.safe_hours + totalBuf;
      const elapsedHours = Math.max(0, (now.getTime() - mealDt.getTime()) / 3600000);
      let zoneText = '안전 구간 (SAFE)';
      let msgText = '권장 소화 안전 시간이 경과했습니다. 정상적인 활동이 가능합니다.';
      if (elapsedHours < 2.0) {
        zoneText = '극위험 구간 (DANGER) - 절대 운동 금지';
        msgText = '소화 초기 단계입니다. 댄스, 러닝 등 땀이 나는 활동을 절대 금지하세요.';
      } else if (elapsedHours < effHours) {
        zoneText = '운동 주의 구간 (CAUTION)';
        msgText = '가벼운 보행만 가능합니다. 심박수 상승 및 유산소 운동은 목표 시각까지 피하세요.';
      }

      fetch('/api/timer/history', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          meal_date: cfg.meal_date,
          meal_time: cfg.meal_time,
          safe_hours: cfg.safe_hours,
          allergen_tags: cfg.allergen_tags,
          cofactor_tags: cofactors,
          meal_type: cfg.meal_type,
          meal_desc: cfg.meal_desc,
          zone: zoneText,
          message: msgText,
          link_active_timer: false
        })
      }).then(r => r.json()).then(() => {
        if (isTimerActive && activeTimerSnapshot) {
          applyTimerConfigToForm(activeTimerSnapshot);
        } else {
          const dateEl = document.getElementById('mealDateInput');
          if (dateEl) dateEl.value = getOffsetDateStr(0);
          syncMealDateQuickButtons();
        }
        refreshPastMealModeUI();
        showMealDateHint(`과거 식단(${cfg.meal_date.slice(5)} ${cfg.meal_time})이 이력에 저장되었습니다. 현재 타이머는 유지됩니다.`);
        calcTimer();
        loadTimerHistory();
        if (typeof loadMealAnalytics === 'function') loadMealAnalytics();
      }).catch(() => {});
      return;
    }

    isTimerActive = true;
    activeTimerSnapshot = cfg;
    saveTimerToLocalStorage(cfg);
    refreshPastMealModeUI();
    updateMealBadge(cfg);
    calcTimer();

    const payload = {
      meal_date: cfg.meal_date,
      meal_time: cfg.meal_time,
      safe_hours: cfg.safe_hours,
      allergen_tags: cfg.allergen_tags,
      cofactor_tags: cofactors,
      meal_type: cfg.meal_type,
      meal_desc: cfg.meal_desc
    };

    fetch('/api/timer/active', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(() => {
      return fetch('/api/timer/history', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          meal_date: payload.meal_date,
          meal_time: payload.meal_time,
          safe_hours: payload.safe_hours,
          allergen_tags: payload.allergen_tags,
          cofactor_tags: cofactors,
          meal_type: payload.meal_type,
          meal_desc: payload.meal_desc,
          zone: document.getElementById('timerZone').innerText,
          message: document.getElementById('timerDesc').innerText,
          link_active_timer: true
        })
      });
    }).then(() => {
      showMealDateHint('');
      loadTimerHistory();
      if (typeof loadMealAnalytics === 'function') loadMealAnalytics();
    }).catch(() => {});
  }

  function resetTimerScreenOnly() {
    isTimerActive = false;
    activeTimerSnapshot = null;
    saveTimerToLocalStorage();
    refreshPastMealModeUI();
    renderStoppedTimer();
    fetch('/api/timer/reset', { method: 'POST' }).catch(() => {});
  }

  function renderStoppedTimer() {
    document.getElementById('timerCard').className = 'timer-display timer-stopped';
    document.getElementById('timerZone').innerText = '타이머 정지됨';
    document.getElementById('timerClock').innerText = '--:--:--';
    document.getElementById('timerMealStartLabel').innerText = '--:--';
    document.getElementById('timerDangerEndLabel').innerText = '--:--';
    document.getElementById('timerTargetEndLabel').innerText = '--:--';
    document.getElementById('timerTotalHoursLabel').innerText = '-';
    document.getElementById('timerProgressFill').style.width = '0%';
    document.getElementById('timerDesc').innerText = '식사 종료 시각을 입력하고 [타이머 가동 및 이력 저장]을 누르세요.';
    document.getElementById('timerMealRow').style.display = 'none';
    document.getElementById('allergenAlert').style.display = 'none';
    const badge = document.getElementById('navTimerBadge');
    badge.className = 'nav-badge';
    badge.innerText = 'OFF';
  }

  function updateTriggerAlertBanner(tags, cofactors) {
    const alertEl = document.getElementById('allergenAlert');
    if (!alertEl) return;
    const { algBuf, alcBuf, cofBuf, totalBuf } = computeTriggerBuffers(tags, cofactors);
    if (totalBuf <= 0) {
      alertEl.style.display = 'none';
      return;
    }
    const reasons = [];
    if (algBuf > 0) reasons.push('고위험 알레르겐(+1.0h)');
    if (alcBuf > 0) reasons.push('알코올/음주(+1.0h)');
    if (cofBuf > 0) {
      const cofNames = (cofactors || []).join(', ');
      reasons.push(`컨디션 보조인자${cofNames ? `(${cofNames})` : ''}(+0.5h)`);
    }
    const isHigh = (algBuf > 0 && alcBuf > 0) || (algBuf > 0 && cofBuf > 0) || (alcBuf > 0 && cofBuf > 0);
    alertEl.style.display = 'block';
    alertEl.innerHTML = `<strong>[${isHigh ? '복합 주의' : '안전 시간 연장'}] ${reasons.join(' + ')} 적용:</strong> 기본 4.0시간에 <strong>총 +${totalBuf.toFixed(1)}시간</strong>이 자동 가산되어 <strong>${(FIXED_BASE_SAFE_HOURS + totalBuf).toFixed(1)}시간</strong>이 적용됩니다.`;
  }

  function calcTimer() {
    if (!window.currentUser || !(window.currentUser.allowed_modes || []).includes("patient")) return;
    const pastOnly = refreshPastMealModeUI();

    if (!isTimerActive) {
      renderStoppedTimer();
      updateTriggerAlertBanner(getSelectedAllergens(), getSelectedCofactors());
      return;
    }

    const cfg = (pastOnly && activeTimerSnapshot) ? activeTimerSnapshot : getFormTimerConfig();
    if (!cfg || !cfg.meal_time) return;

    const safeHours = FIXED_BASE_SAFE_HOURS;
    const cofs = cfg.cofactor_tags || [];
    const { algBuf, alcBuf, cofBuf, totalBuf } = computeTriggerBuffers(cfg.allergen_tags, cofs);

    updateTriggerAlertBanner(
      pastOnly ? getSelectedAllergens() : cfg.allergen_tags,
      pastOnly ? getSelectedCofactors() : cofs
    );

    const now = new Date();
    const mealTime = parseMealDateTime(cfg.meal_date, cfg.meal_time);
    const elapsedSeconds = Math.max(0, (now.getTime() - mealTime.getTime()) / 1000);
    const elapsedHours = elapsedSeconds / 3600;
    const effectiveSafeHours = safeHours + totalBuf;
    const totalTargetSeconds = effectiveSafeHours * 3600;
    const remainingSeconds = Math.max(0, totalTargetSeconds - elapsedSeconds);

    const remH = String(Math.floor(remainingSeconds / 3600)).padStart(2, '0');
    const remM = String(Math.floor((remainingSeconds % 3600) / 60)).padStart(2, '0');
    const remS = String(Math.floor(remainingSeconds % 60)).padStart(2, '0');
    document.getElementById('timerClock').innerText = `${remH}:${remM}:${remS}`;

    // 목표 완료 시각 및 2시간 극위험 종료 시각 표시
    const dangerEndTime = new Date(mealTime.getTime() + 2 * 3600 * 1000);
    const targetSafeTime = new Date(mealTime.getTime() + effectiveSafeHours * 3600 * 1000);

    document.getElementById('timerMealStartLabel').innerText = formatMealStartDisplay(cfg.meal_date, cfg.meal_time);
    document.getElementById('timerDangerEndLabel').innerText = formatTargetDateTime(dangerEndTime, now);
    document.getElementById('timerTargetEndLabel').innerText = formatTargetDateTime(targetSafeTime, now);

    const bufParts = [];
    if (algBuf > 0) bufParts.push(`알레르겐 +${algBuf.toFixed(1)}`);
    if (alcBuf > 0) bufParts.push(`알코올 +${alcBuf.toFixed(1)}`);
    if (cofBuf > 0) bufParts.push(`컨디션 +${cofBuf.toFixed(1)}`);
    document.getElementById('timerTotalHoursLabel').innerText =
      bufParts.length > 0
        ? `${effectiveSafeHours.toFixed(1)}h (기본 ${safeHours.toFixed(1)} + ${bufParts.join(', ')})`
        : `${effectiveSafeHours.toFixed(1)}시간`;
    document.getElementById('timerProgressEndLabel').innerText = `목표 ${formatTargetDateTime(targetSafeTime, now)}`;

    const pct = Math.min(100, Math.max(0, (elapsedSeconds / totalTargetSeconds) * 100));
    document.getElementById('timerProgressFill').style.width = pct.toFixed(1) + '%';

    const card = document.getElementById('timerCard');
    const zoneEl = document.getElementById('timerZone');
    const descEl = document.getElementById('timerDesc');
    const navBadge = document.getElementById('navTimerBadge');

    if (elapsedHours < 2.0) {
      card.className = 'timer-display timer-danger';
      zoneEl.innerText = '극위험 구간 (DANGER) - 절대 운동 금지';
      descEl.innerText = '소화 초기 단계입니다. 댄스, 러닝 등 땀이 나는 활동을 절대 금지하세요.';
      navBadge.className = 'nav-badge badge-danger';
      navBadge.innerText = 'DANGER';
    } else if (elapsedHours < effectiveSafeHours) {
      card.className = 'timer-display timer-caution';
      zoneEl.innerText = '운동 주의 구간 (CAUTION)';
      descEl.innerText = '가벼운 보행만 가능합니다. 심박수 상승 및 유산소 운동은 목표 시각까지 피하세요.';
      navBadge.className = 'nav-badge badge-warning';
      navBadge.innerText = 'CAUTION';
    } else {
      card.className = 'timer-display timer-safe';
      zoneEl.innerText = '안전 구간 (SAFE)';
      descEl.innerText = '권장 소화 안전 시간이 경과했습니다. 정상적인 활동이 가능합니다.';
      navBadge.className = 'nav-badge badge-safe';
      navBadge.innerText = 'SAFE';
    }
    updateMealBadge(cfg);
  }

  // ------------------ 타이머 및 식단 이력 (조회 / 인라인 수정 / 삭제 / 페이징) ------------------
  const timerHistoryPageState = { page: 1, pageSize: 10 };

  function toggleTimerHistory() {
    const el = document.getElementById('historyTableContainer');
    const pg = document.getElementById('timerHistoryPagination');
    const nextVisible = (el.style.display === 'none');
    el.style.display = nextVisible ? 'block' : 'none';
    if (pg) pg.style.display = (nextVisible && cachedTimerHistory.length > 0) ? 'flex' : 'none';
  }

  function loadTimerHistory() {
    fetch('/api/timer/history?limit=500')
      .then(r => r.json())
      .then(logs => {
        cachedTimerHistory = logs || [];
        document.getElementById('historyCount').innerText = cachedTimerHistory.length;
        document.getElementById('navMealsBadge').innerText = cachedTimerHistory.length;
        renderTimerHistoryTable();
      }).catch(() => {});
  }

  function formatSafetyHoursCell(l) {
    const baseHrs = Number(l.safe_hours || 4.0);
    const algBuf = Number(l.allergen_buffer_hours || 0);
    const alcBuf = Number(l.alcohol_buffer_hours || 0);
    const cofBuf = Number(l.cofactor_buffer_hours || 0);
    const effHrs = (l.effective_safe_hours !== undefined && l.effective_safe_hours !== null)
      ? Number(l.effective_safe_hours)
      : (baseHrs + algBuf + alcBuf + cofBuf);
    const cofTags = l.cofactor_tags || [];
    const parts = [`기본 ${baseHrs.toFixed(1)}`];
    if (algBuf > 0) parts.push(`알레르겐 +${algBuf.toFixed(1)}`);
    if (alcBuf > 0) parts.push(`알코올 +${alcBuf.toFixed(1)}`);
    if (cofBuf > 0) parts.push(`컨디션 +${cofBuf.toFixed(1)}${cofTags.length ? `(${cofTags.join(',')})` : ''}`);

    if (algBuf > 0 || alcBuf > 0 || cofBuf > 0) {
      return `
        <div><strong style="color: var(--primary);">${effHrs.toFixed(1)}시간</strong></div>
        <div style="font-size: 0.7rem; color: var(--text-muted); white-space: nowrap;">${escapeHtml(parts.join(' / '))}</div>
      `;
    }
    return `<strong>${effHrs.toFixed(1)}시간</strong>`;
  }

  function formatMealDateCell(mealDateStr, recordedAtStr) {
    const todayStr = getOffsetDateStr(0);
    const yestStr = getOffsetDateStr(-1);
    const dStr = (mealDateStr || String(recordedAtStr || '').slice(0, 10) || '').trim();
    const shortDate = dStr.length >= 10 ? dStr.slice(5, 10) : (dStr || '-');
    let relTag = '';
    if (dStr === todayStr) relTag = ' <span style="font-size:0.68rem; color:var(--primary); font-weight:700;">오늘</span>';
    else if (dStr === yestStr) relTag = ' <span style="font-size:0.68rem; color:#64748b; font-weight:700;">어제</span>';

    const recShort = recordedAtStr ? String(recordedAtStr).slice(5, 16).replace('T', ' ') : '';
    const recDateOnly = recordedAtStr ? String(recordedAtStr).slice(0, 10) : '';
    const subNote = (recDateOnly && dStr && recDateOnly !== dStr)
      ? `<div style="font-size:0.67rem; color:var(--text-muted);">기록 ${escapeHtml(recShort)}</div>`
      : '';
    return `<div title="기록 시각: ${escapeHtml(recShort || '-')}">${escapeHtml(shortDate)}${relTag}</div>${subNote}`;
  }

  function renderMealHistoryRow(l, tablePrefix) {
    const tags = l.allergen_tags || [];
    const cofTags = l.cofactor_tags || [];
    const mealDateVal = (l.meal_date || String(l.recorded_at || '').slice(0, 10) || getOffsetDateStr(0)).slice(0, 10);

    if (editingHistoryId === `${tablePrefix}_${l.id}`) {
      return `
        <tr style="background: #eff6ff;">
          <td data-label="식사일">
            <input type="date" id="edDate_${tablePrefix}_${l.id}" value="${escapeHtml(mealDateVal)}" style="width:128px; padding:4px; font-size:0.78rem;">
          </td>
          <td data-label="끼니 / 메뉴">
            <div style="display:flex; gap:4px; width:100%;">
              <select id="edType_${tablePrefix}_${l.id}" style="width:88px; padding:4px; font-size:0.78rem; flex-shrink:0;">
                ${['아침','점심','저녁','간식/야식'].map(t => `<option value="${t}" ${l.meal_type===t?'selected':''}>${t}</option>`).join('')}
              </select>
              <input type="text" id="edDesc_${tablePrefix}_${l.id}" value="${escapeHtml(l.meal_desc || '')}" placeholder="식단 메뉴" style="padding:4px 6px; font-size:0.78rem;">
            </div>
          </td>
          <td data-label="식사 시각"><input type="time" id="edTime_${tablePrefix}_${l.id}" value="${escapeHtml(l.meal_time || '12:00')}" style="width:110px; padding:4px; font-size:0.78rem;"></td>
          <td data-label="안전 시간">
            <div style="font-size:0.74rem; font-weight:700; color:var(--primary); margin-bottom:2px;">기본 4.0h 고정</div>
            <div style="display:flex; flex-wrap:wrap; gap:4px;">
              <label style="display:inline-flex; font-size:0.72rem;"><input type="checkbox" id="edCold_${tablePrefix}_${l.id}" ${cofTags.includes('감기')?'checked':''}>감기</label>
              <label style="display:inline-flex; font-size:0.72rem;"><input type="checkbox" id="edPeriod_${tablePrefix}_${l.id}" ${cofTags.includes('생리')?'checked':''}>생리</label>
              <label style="display:inline-flex; font-size:0.72rem;"><input type="checkbox" id="edNsaids_${tablePrefix}_${l.id}" ${cofTags.includes('NSAIDs')?'checked':''}>NSAIDs</label>
              <label style="display:inline-flex; font-size:0.72rem;"><input type="checkbox" id="edFatigue_${tablePrefix}_${l.id}" ${cofTags.includes('고피로')?'checked':''}>고피로</label>
            </div>
          </td>
          <td data-label="알레르겐 · 음주">
            <div style="display:flex; flex-wrap:wrap; gap:6px;">
              <label style="display:inline-flex; font-size:0.75rem;"><input type="checkbox" id="edW_${tablePrefix}_${l.id}" ${tags.includes('밀가루')?'checked':''}>밀</label>
              <label style="display:inline-flex; font-size:0.75rem;"><input type="checkbox" id="edS_${tablePrefix}_${l.id}" ${tags.includes('새우') || tags.includes('갑각류')?'checked':''}>새우</label>
              <label style="display:inline-flex; font-size:0.75rem;"><input type="checkbox" id="edE_${tablePrefix}_${l.id}" ${tags.includes('계란')?'checked':''}>계란</label>
              <label style="display:inline-flex; font-size:0.75rem; color:#5b21b6;"><input type="checkbox" id="edA_${tablePrefix}_${l.id}" ${tags.includes('알코올') || tags.includes('음주')?'checked':''}>알코올</label>
            </div>
          </td>
          <td data-label="관리" class="td-actions">
            <button class="btn-sm-edit" style="background:#059669; color:#fff;" onclick="saveHistoryRowEdit(${l.id}, '${tablePrefix}')">저장</button>
            <button class="btn-sm-del" style="background:#e2e8f0; color:#334155;" onclick="cancelHistoryRowEdit()">취소</button>
          </td>
        </tr>
      `;
    }

    const algHtml = renderTriggerPills(tags);
    const safetyHtml = formatSafetyHoursCell(l);
    const dateHtml = formatMealDateCell(l.meal_date, l.recorded_at);

    return `
      <tr>
        <td data-label="식사일" style="white-space:nowrap;">${dateHtml}</td>
        <td data-label="끼니 / 식단"><strong>[${escapeHtml(l.meal_type || '식사')}]</strong> ${escapeHtml(l.meal_desc || '-')}</td>
        <td data-label="식사 시각" style="white-space:nowrap;">${escapeHtml(l.meal_time)}</td>
        <td data-label="안전 시간">${safetyHtml}</td>
        <td data-label="알레르겐 · 음주">${algHtml}</td>
        <td data-label="관리" class="td-actions" style="white-space:nowrap;">
          <button class="btn-sm-edit" onclick="startHistoryRowEdit(${l.id}, 'timer')">수정</button>
          <button class="btn-sm-del" onclick="deleteTimerHistory(${l.id})">삭제</button>
        </td>
      </tr>
    `;
  }

  function renderTimerHistoryTable() {
    const tbody = document.getElementById('historyTableBody');
    if (!cachedTimerHistory.length) {
      tbody.innerHTML = '<tr><td colspan="6" style="text-align: center; color: var(--text-muted);">이력이 없습니다.</td></tr>';
      renderPaginationBar('timerHistoryPagination', timerHistoryPageState, 0, renderTimerHistoryTable);
      return;
    }
    const { slice, total } = paginateList(cachedTimerHistory, timerHistoryPageState);
    tbody.innerHTML = slice.map(l => renderMealHistoryRow(l, 'timer')).join('');
    renderPaginationBar('timerHistoryPagination', timerHistoryPageState, total, renderTimerHistoryTable, [10, 20, 50]);
    const tableWrap = document.getElementById('historyTableContainer');
    const pg = document.getElementById('timerHistoryPagination');
    if (tableWrap && pg && tableWrap.style.display === 'none') {
      pg.style.display = 'none';
    }
  }

  function startHistoryRowEdit(id, prefix) {
    editingHistoryId = `${prefix}_${id}`;
    renderTimerHistoryTable();
  }

  function cancelHistoryRowEdit() {
    editingHistoryId = null;
    renderTimerHistoryTable();
  }

  function saveHistoryRowEdit(id, prefix) {
    const tags = [];
    if (document.getElementById(`edW_${prefix}_${id}`).checked) tags.push('밀가루');
    if (document.getElementById(`edS_${prefix}_${id}`).checked) tags.push('새우');
    if (document.getElementById(`edE_${prefix}_${id}`).checked) tags.push('계란');
    if (document.getElementById(`edA_${prefix}_${id}`)?.checked) tags.push('알코올');

    const cofTags = [];
    if (document.getElementById(`edCold_${prefix}_${id}`)?.checked) cofTags.push('감기');
    if (document.getElementById(`edPeriod_${prefix}_${id}`)?.checked) cofTags.push('생리');
    if (document.getElementById(`edNsaids_${prefix}_${id}`)?.checked) cofTags.push('NSAIDs');
    if (document.getElementById(`edFatigue_${prefix}_${id}`)?.checked) cofTags.push('고피로');

    const payload = {
      id: id,
      meal_date: document.getElementById(`edDate_${prefix}_${id}`)?.value || undefined,
      meal_type: document.getElementById(`edType_${prefix}_${id}`).value,
      meal_desc: document.getElementById(`edDesc_${prefix}_${id}`).value.trim(),
      meal_time: document.getElementById(`edTime_${prefix}_${id}`).value,
      safe_hours: FIXED_BASE_SAFE_HOURS,
      allergen_tags: tags,
      cofactor_tags: cofTags
    };

    fetch('/api/timer/history/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
    .then(r => r.json())
    .then(res => {
      if (res.status === 'updated') {
        editingHistoryId = null;
        loadTimerHistory();
        if (typeof loadMealAnalytics === 'function') loadMealAnalytics();
        initTimerState();
      } else {
        alert('수정에 실패했습니다.');
      }
    }).catch(err => alert('수정 오류: ' + err));
  }

  function deleteTimerHistory(id) {
    if (!confirm('이 식단/타이머 기록을 삭제하시겠습니까?')) return;
    fetch('/api/timer/history/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: id })
    })
    .then(r => r.json())
    .then(res => {
      if (res.status === 'deleted') {
        loadTimerHistory();
        if (typeof loadMealAnalytics === 'function') loadMealAnalytics();
      } else {
        alert('삭제 실패');
      }
    }).catch(err => alert('삭제 오류: ' + err));
  }
