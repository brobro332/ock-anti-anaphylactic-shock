// Lightweight Template Memo & Gemini AI Clinical Converter

  // ------------------ 카톡 메모 AI 기록기 (간편 템플릿 기본 + 자유 자연어) ------------------
  function switchMemoMode(mode) {
    currentMemoMode = mode;
    document.getElementById('memoModeBtnTemplate')?.classList.toggle('active', mode === 'template');
    document.getElementById('memoModeBtnFree')?.classList.toggle('active', mode === 'free');
    const tplPane = document.getElementById('memoTemplatePane');
    const freePane = document.getElementById('memoFreePane');
    if (tplPane) tplPane.style.display = (mode === 'template') ? 'block' : 'none';
    if (freePane) freePane.style.display = (mode === 'free') ? 'block' : 'none';
  }

  function toggleTplChip(btn, activeClass) {
    btn.classList.toggle(activeClass || 'active');
  }

  function toggleSymptomChip(btn) {
    btn.classList.toggle('active-danger');
    updateTemplateSymptomCount();
  }

  function updateTemplateSymptomCount() {
    const cnt = document.querySelectorAll('#memoTemplatePane [data-sym].active-danger').length;
    const badge = document.getElementById('tplSymptomCountBadge');
    if (badge) {
      badge.innerText = `${cnt}개 선택`;
      badge.className = 'pill ' + (cnt >= 2 ? 'pill-danger' : (cnt === 1 ? 'pill-warning' : 'pill-neutral'));
    }
  }

  function toggleEmergencyChip(kind) {
    if (kind === 'epi') {
      const btn = document.getElementById('tplBtnEpi');
      const inp = document.getElementById('tplEpiTime');
      const on = btn.classList.toggle('active-danger');
      inp.style.display = on ? 'inline-block' : 'none';
      if (!on) inp.value = '';
    } else if (kind === 'inhaler') {
      const btn = document.getElementById('tplBtnInhaler');
      const inp = document.getElementById('tplInhalerTime');
      const on = btn.classList.toggle('active-warning');
      inp.style.display = on ? 'inline-block' : 'none';
      if (!on) inp.value = '';
    }
  }

  function addTemplateTimelineRow(timeVal = '', symVal = '', respVal = '') {
    const container = document.getElementById('tplTimelineContainer');
    if (!container) return;
    const row = document.createElement('div');
    row.className = 'tpl-timeline-row';
    row.innerHTML = `
      <input type="text" class="tpl-tl-time" placeholder="시각 (예: 21:10)" value="${escapeHtml(timeVal)}">
      <input type="text" class="tpl-tl-sym" placeholder="증상 / 상태 (예: 얼굴 발진, 숨 거칠어짐)" value="${escapeHtml(symVal)}">
      <input type="text" class="tpl-tl-resp" placeholder="대처 / 경과 (예: 에피니온 복용, 소파 휴식)" value="${escapeHtml(respVal)}">
      <button type="button" class="btn-sm-del" style="background:#e2e8f0; color:#475569; padding:6px 9px;" onclick="removeTemplateTimelineRow(this)" title="행 삭제">삭제</button>
    `;
    container.appendChild(row);
  }

  function removeTemplateTimelineRow(btn) {
    const container = document.getElementById('tplTimelineContainer');
    if (!container) return;
    const row = btn.closest('.tpl-timeline-row');
    if (row) row.remove();
    if (container.children.length === 0) {
      addTemplateTimelineRow();
    }
  }

  function prefillTemplateFromTimer() {
    const mealTime = document.getElementById('mealTimeInput')?.value || '';
    const mealDesc = (document.getElementById('mealDescInput')?.value || '').trim();
    const algs = getSelectedAllergens();

    let srcTime = mealTime;
    let srcDesc = mealDesc;
    let srcAlgs = algs;

    if (!srcDesc && cachedTimerHistory && cachedTimerHistory.length > 0) {
      const latest = cachedTimerHistory[0];
      srcTime = latest.meal_time || srcTime;
      srcDesc = latest.meal_desc || '';
      srcAlgs = latest.allergen_tags || [];
    }

    if (!srcTime && !srcDesc && !srcAlgs.length) {
      alert('불러올 식후 타이머 식단 기록이 없습니다.');
      return;
    }

    if (srcTime) document.getElementById('tplMealTime').value = srcTime;
    if (srcDesc) document.getElementById('tplMealDesc').value = srcDesc;

    document.querySelectorAll('#tplAllergenChips .chip-btn').forEach(btn => {
      const v = btn.dataset.val || '';
      const matched = srcAlgs.some(a => v.includes(a) || a.includes(v));
      btn.classList.remove('active', 'active-warning', 'active-danger');
      if (matched) {
        btn.classList.add(v.includes('새우') ? 'active-danger' : 'active-warning');
      }
    });

    if (srcAlgs.includes('알코올') || srcAlgs.includes('음주')) {
      document.querySelectorAll('#tplCofactorChips .chip-btn').forEach(btn => {
        if ((btn.dataset.val || '').includes('알코올')) {
          btn.classList.add('active-danger');
        }
      });
    }
  }

  function prefillTemplateFromCondition() {
    const cofs = getSelectedCofactors();
    if (!cofs.length) {
      alert('현재 일일 컨디션 트래커에 활성화된 보조인자가 없습니다.');
      return;
    }
    document.querySelectorAll('#tplCofactorChips .chip-btn').forEach(btn => {
      const v = btn.dataset.val || '';
      if (
        (cofs.includes('감기') && v.includes('감기')) ||
        (cofs.includes('생리') && v.includes('생리')) ||
        (cofs.includes('NSAIDs') && v.includes('NSAIDs')) ||
        (cofs.includes('고피로') && v.includes('피로'))
      ) {
        btn.classList.add(v.includes('NSAIDs') ? 'active-danger' : 'active-warning');
      }
    });
  }

  function resetMemoTemplateForm() {
    ['tplOnsetTime', 'tplMealTime', 'tplActivityTime', 'tplMealDesc', 'tplActivityDesc', 'tplEpiTime', 'tplInhalerTime', 'tplOtherMeds', 'tplResolutionTime', 'tplSpecialNotes'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.value = '';
    });
    document.querySelectorAll('#memoTemplatePane .chip-btn').forEach(btn => {
      btn.classList.remove('active', 'active-danger', 'active-warning', 'active-safe');
    });
    const epiInp = document.getElementById('tplEpiTime');
    const inhInp = document.getElementById('tplInhalerTime');
    if (epiInp) epiInp.style.display = 'none';
    if (inhInp) inhInp.style.display = 'none';
    const tl = document.getElementById('tplTimelineContainer');
    if (tl) {
      tl.innerHTML = '';
      addTemplateTimelineRow();
    }
    updateTemplateSymptomCount();
  }

  function collectTemplatePayload() {
    const dateVal = document.getElementById('memoDateInput')?.value || '';
    let incidentDate = '';
    if (dateVal) {
      const parts = dateVal.split('-');
      incidentDate = `${parts[0]}년 ${parseInt(parts[1], 10)}월 ${parseInt(parts[2], 10)}일`;
    }

    const allergens = Array.from(document.querySelectorAll('#tplAllergenChips .chip-btn'))
      .filter(b => b.classList.contains('active') || b.classList.contains('active-warning') || b.classList.contains('active-danger'))
      .map(b => b.dataset.val);

    const cofactors = Array.from(document.querySelectorAll('#tplCofactorChips .chip-btn'))
      .filter(b => b.classList.contains('active') || b.classList.contains('active-warning') || b.classList.contains('active-danger'))
      .map(b => b.dataset.val);

    const symptoms = {};
    document.querySelectorAll('#memoTemplatePane [data-sym]').forEach(btn => {
      symptoms[btn.dataset.sym] = btn.classList.contains('active-danger');
    });

    const timeline = Array.from(document.querySelectorAll('#tplTimelineContainer .tpl-timeline-row')).map(row => ({
      time: row.querySelector('.tpl-tl-time')?.value.trim() || '',
      symptoms: row.querySelector('.tpl-tl-sym')?.value.trim() || '',
      response: row.querySelector('.tpl-tl-resp')?.value.trim() || ''
    })).filter(r => r.time || r.symptoms || r.response);

    return {
      incident_date: incidentDate,
      onset_time: document.getElementById('tplOnsetTime')?.value.trim() || '',
      meal_time: document.getElementById('tplMealTime')?.value.trim() || '',
      meal_desc: document.getElementById('tplMealDesc')?.value.trim() || '',
      allergens: allergens,
      activity_time: document.getElementById('tplActivityTime')?.value.trim() || '',
      activity_desc: document.getElementById('tplActivityDesc')?.value.trim() || '',
      cofactors: cofactors,
      symptoms: symptoms,
      timeline: timeline,
      epinephrine_used: document.getElementById('tplBtnEpi')?.classList.contains('active-danger') || false,
      epinephrine_time: document.getElementById('tplEpiTime')?.value.trim() || '',
      inhaler_used: document.getElementById('tplBtnInhaler')?.classList.contains('active-warning') || false,
      inhaler_time: document.getElementById('tplInhalerTime')?.value.trim() || '',
      photo_attached: document.getElementById('tplBtnPhoto')?.classList.contains('active-safe') || false,
      other_meds: document.getElementById('tplOtherMeds')?.value.trim() || '',
      resolution_time: document.getElementById('tplResolutionTime')?.value.trim() || '',
      special_notes: document.getElementById('tplSpecialNotes')?.value.trim() || ''
    };
  }

  function convertTemplateMemo(btn, useAi) {
    const tpl = collectTemplatePayload();
    const hasAnySymptom = Object.values(tpl.symptoms).some(Boolean);
    const hasAnyInput = !!(
      tpl.onset_time || tpl.meal_desc || tpl.allergens.length ||
      tpl.activity_desc || tpl.cofactors.length || hasAnySymptom ||
      tpl.timeline.length || tpl.other_meds || tpl.special_notes ||
      tpl.epinephrine_used || tpl.inhaler_used
    );
    if (!hasAnyInput) {
      alert('기억나는 항목을 하나 이상 가볍게 선택하거나 입력해 주세요.');
      return;
    }

    const origLabel = btn.innerText;
    btn.innerText = useAi ? 'AI 문장 다듬기 변환 중...' : '임상 기록 생성 중...';
    btn.disabled = true;

    fetch('/api/convert-template', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ template: tpl, use_ai: !!useAi })
    })
    .then(r => r.json())
    .then(data => {
      btn.innerText = origLabel;
      btn.disabled = false;
      if (data.markdown) {
        document.getElementById('memoResultArea').style.display = 'block';
        document.getElementById('convertedMarkdownPreview').value = data.markdown;
        const badge = document.getElementById('conversionSourceBadge');
        if (data.source === 'template_gemini_ai') {
          badge.innerText = '템플릿 + Gemini AI 다듬기 완료';
          badge.style.background = '#ede9fe';
          badge.style.color = '#5b21b6';
        } else {
          badge.innerText = '간편 템플릿 즉시 생성 완료';
          badge.style.background = '#dcfce7';
          badge.style.color = '#166534';
        }
        document.getElementById('memoResultArea').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      } else {
        alert('생성 실패: ' + (data.error || '알 수 없는 오류'));
      }
    })
    .catch(err => {
      btn.innerText = origLabel;
      btn.disabled = false;
      alert('통신 오류: ' + err);
    });
  }

  // ------------------ 자연어 메모 AI 변환 ------------------
  function convertMemo(btn) {
    const text = document.getElementById('memoTextInput').value.trim();
    if (!text) {
      alert('변환할 메모 내용을 입력해 주세요.');
      return;
    }
    const dateVal = document.getElementById('memoDateInput').value;
    let incidentDate = '';
    if (dateVal) {
      const parts = dateVal.split('-');
      incidentDate = `${parts[0]}년 ${parseInt(parts[1], 10)}월 ${parseInt(parts[2], 10)}일`;
    }
    btn.innerText = '임상 양식 변환 중...';
    btn.disabled = true;

    fetch('/api/convert-memo', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ memo_text: text, incident_date: incidentDate })
    })
    .then(r => r.json())
    .then(data => {
      btn.innerText = '표준 임상 템플릿으로 자동 변환';
      btn.disabled = false;
      if (data.markdown) {
        document.getElementById('memoResultArea').style.display = 'block';
        document.getElementById('convertedMarkdownPreview').value = data.markdown;
        const badge = document.getElementById('conversionSourceBadge');
        if (data.source === 'gemini_ai') {
          badge.innerText = 'Gemini AI 변환 완료';
          badge.style.background = '#ede9fe';
          badge.style.color = '#5b21b6';
        } else {
          badge.innerText = '로컬 규칙 엔진 변환 완료';
          badge.style.background = '#e2e8f0';
          badge.style.color = '#334155';
        }
      } else {
        alert('변환 실패: ' + (data.error || '알 수 없는 오류'));
      }
    })
    .catch(err => {
      btn.innerText = '표준 임상 템플릿으로 자동 변환';
      btn.disabled = false;
      alert('변환 통신 오류: ' + err);
    });
  }

  function saveConvertedEpisode() {
    const markdown = document.getElementById('convertedMarkdownPreview').value.trim();
    if (!markdown) { alert('저장할 마크다운 내용이 없습니다.'); return; }
    const dateVal = document.getElementById('memoDateInput').value;
    let dateKey = '';
    if (dateVal) dateKey = dateVal.replace(/-/g, '');
    else {
      const now = new Date();
      dateKey = `${now.getFullYear()}${String(now.getMonth()+1).padStart(2,'0')}${String(now.getDate()).padStart(2,'0')}`;
    }

    fetch('/api/save-episode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ markdown: markdown, date_key: dateKey })
    })
    .then(r => r.json())
    .then(res => {
      if (res.status === 'success') {
        alert(`[저장 완료] ${res.saved_file} 저장 및 DB 적재가 완료되었습니다.`);
        document.getElementById('memoTextInput').value = '';
        resetMemoTemplateForm();
        document.getElementById('memoResultArea').style.display = 'none';
        switchRole('caregiver');
      } else {
        alert('저장 실패: ' + (res.error || '알 수 없는 오류'));
      }
    }).catch(err => alert('저장 통신 오류: ' + err));
  }

