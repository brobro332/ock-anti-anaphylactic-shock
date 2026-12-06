// Meal Analytics, 14-Day Trend & Pre-Meal Cutoff Planner

  // ------------------ 식단 데이터 분석 (Requirement #9) ------------------
  // ------------------ 식단 기록 및 분석 (UX 간소화: 한눈에 보기 + 상세 분석) ------------------
  function switchMealsSubTab(mode) {
    document.getElementById('mealsSubTabOverview')?.classList.toggle('active', mode === 'overview');
    document.getElementById('mealsSubTabDetail')?.classList.toggle('active', mode === 'detail');
    const ov = document.getElementById('mealsPaneOverview');
    const dt = document.getElementById('mealsPaneDetail');
    if (ov) ov.style.display = (mode === 'overview') ? 'block' : 'none';
    if (dt) dt.style.display = (mode === 'detail') ? 'block' : 'none';
  }

  function loadMealAnalytics() {
    fetch('/api/meals/analytics')
      .then(r => r.json())
      .then(data => {
        const total = data.total_meals || 0;
        const exposed = data.allergen_exposed_count || 0;
        const safe = data.allergen_free_count || 0;
        const corr = data.correlated_meals || [];
        const algCounts = data.allergen_counts || {};
        const rp = data.risk_patterns || {};

        // 1. 한눈에 보기 Hero 요약
        const safePct = total ? Math.round((safe / total) * 100) : 0;
        const heroPctEl = document.getElementById('mealHeroPct');
        const heroSubEl = document.getElementById('mealHeroSub');
        const heroBarEl = document.getElementById('mealHeroBarFill');
        const heroTopAlgEl = document.getElementById('mealHeroTopAlg');
        const heroTipEl = document.getElementById('mealHeroTip');

        if (heroPctEl) {
          if (total > 0) {
            heroPctEl.classList.remove('meal-hero-empty');
            heroPctEl.innerText = `${safePct}%`;
            heroPctEl.style.color = safePct >= 70 ? 'var(--safe)' : (safePct >= 40 ? 'var(--warning)' : 'var(--danger)');
          } else {
            heroPctEl.classList.add('meal-hero-empty');
            heroPctEl.innerText = '기록 없음';
            heroPctEl.style.color = '';
          }
        }
        if (heroSubEl) {
          heroSubEl.innerText = total
            ? `전체 ${total}끼 중 안심 ${safe}끼 · 주의 재료 포함 ${exposed}끼`
            : '식후 안전 타이머에 식사를 기록하면 여기에 안전 비율이 자동으로 계산됩니다.';
        }
        if (heroBarEl) {
          heroBarEl.style.width = `${safePct}%`;
          heroBarEl.style.background = safePct >= 70 ? 'linear-gradient(90deg, #10b981, #059669)' : (safePct >= 40 ? 'linear-gradient(90deg, #f59e0b, #d97706)' : 'linear-gradient(90deg, #ef4444, #dc2626)');
        }

        // 가장 잦은 주의 재료/음주 배지
        const algPairs = [
          ['밀가루', algCounts['밀가루'] || 0],
          ['새우·갑각류', (algCounts['새우'] || 0) + (algCounts['갑각류'] || 0)],
          ['계란', algCounts['계란'] || 0],
          ['알코올·음주', (algCounts['알코올'] || 0) + (algCounts['음주'] || 0)]
        ].filter(p => p[1] > 0).sort((a, b) => b[1] - a[1]);
        if (heroTopAlgEl) {
          if (algPairs.length) {
            heroTopAlgEl.className = 'pill pill-warning';
            heroTopAlgEl.innerText = `잦은 주의 요인: ${algPairs[0][0]} ${algPairs[0][1]}회`;
          } else {
            heroTopAlgEl.className = 'pill pill-neutral';
            heroTopAlgEl.innerText = '주의 요인 기록 없음';
          }
        }

        // 한 줄 가이드 (가장 중요한 인사이트 1개만 깔끔하게)
        const insights = data.insights || [];
        if (heroTipEl) {
          heroTipEl.innerText = insights.length ? insights[0] : '식후 안전 타이머에 식사를 기록하면 맞춤형 한 줄 가이드가 여기에 표시됩니다.';
        }

        // 상세 탭 요약 배지
        const detailPill = document.getElementById('detailSummaryPill');
        if (detailPill) {
          detailPill.innerText = `총 ${total}끼 (안심 ${safe} · 주의 ${exposed}${corr.length ? ` · 과거연관 ${corr.length}` : ''})`;
        }

        // 2. 상세 탭: 주의 재료·음주별 횟수
        const algItems = [
          { label: '밀가루', count: algCounts['밀가루'] || 0, cls: 'warning' },
          { label: '새우·갑각류', count: (algCounts['새우'] || 0) + (algCounts['갑각류'] || 0), cls: 'danger' },
          { label: '계란', count: algCounts['계란'] || 0, cls: 'warning' },
          { label: '알코올·음주', count: (algCounts['알코올'] || 0) + (algCounts['음주'] || 0), cls: 'alcohol' },
          { label: '안심 식사 (미포함)', count: safe, cls: 'safe' }
        ];
        const maxAlg = Math.max(1, ...algItems.map(i => i.count));
        const algBox = document.getElementById('allergenChartBox');
        if (algBox) {
          algBox.innerHTML = algItems.map(item => `
            <div class="bar-row">
              <div class="bar-header"><span>${item.label}</span><span>${item.count}회</span></div>
              <div class="bar-track"><div class="bar-fill ${item.cls}" style="width:${(item.count / maxAlg) * 100}%"></div></div>
            </div>
          `).join('');
        }

        // 3. 상세 탭: 끼니별 주의 재료 비율 + 평균 간격 (중복 차트 통합)
        const mtRisk = rp.meal_type_risk || [];
        const mtRiskBox = document.getElementById('mealTypeRiskChartBox');
        if (mtRiskBox) {
          const activeMts = mtRisk.filter(m => m.total_count > 0);
          if (!activeMts.length) {
            mtRiskBox.innerHTML = '<div style="color:var(--text-muted);">식사 기록이 쌓이면 끼니별 패턴이 표시됩니다.</div>';
          } else {
            mtRiskBox.innerHTML = activeMts.map(m => {
              const barCls = m.allergen_ratio >= 60 ? 'danger' : (m.allergen_ratio >= 30 ? 'warning' : 'safe');
              return `
                <div class="bar-row">
                  <div class="bar-header">
                    <span>${escapeHtml(m.meal_type)} (총 ${m.total_count}회 · 주의 ${m.allergen_count}회)</span>
                    <span>주의 ${m.allergen_ratio}% · 평균 ${Number(m.avg_effective_hours || 0).toFixed(1)}h</span>
                  </div>
                  <div class="bar-track"><div class="bar-fill ${barCls}" style="width:${m.allergen_ratio}%"></div></div>
                </div>
              `;
            }).join('');
          }
        }

        // 4. 상세 탭: 컨디션 저하 + 주의 재료 겹친 식사
        const rpBox = document.getElementById('riskPatternBox');
        if (rpBox) {
          if (!total) {
            rpBox.innerHTML = '<div style="color:var(--text-muted);">식단 기록이 쌓이면 컨디션과 겹친 주의 식사를 자동으로 모아 보여줍니다.</div>';
          } else {
            const avgH = Number(rp.avg_effective_safe_hours || 0).toFixed(1);
            const compCnt = rp.compound_risk_count || 0;
            const r7Tot = rp.recent_7d_total || 0;
            const r7Alg = rp.recent_7d_allergen || 0;
            const compMeals = rp.compound_risk_meals || [];

            const summaryHtml = `
              <div class="grid-3" style="gap: 8px; margin-bottom: 10px;">
                <div class="stat-box" style="padding: 8px 10px;">
                  <div class="stat-label">평균 안전 간격</div>
                  <div class="stat-value" style="font-size: 1.02rem; color: var(--primary);">${avgH}시간</div>
                </div>
                <div class="stat-box" style="padding: 8px 10px;">
                  <div class="stat-label">컨디션 겹침</div>
                  <div class="stat-value" style="font-size: 1.02rem; color: ${compCnt > 0 ? 'var(--danger)' : 'var(--safe)'};">${compCnt}건</div>
                </div>
                <div class="stat-box" style="padding: 8px 10px;">
                  <div class="stat-label">최근 7일 주의</div>
                  <div class="stat-value" style="font-size: 1.02rem;">${r7Alg} / ${r7Tot}끼</div>
                </div>
              </div>
            `;

            const compListHtml = compMeals.length ? compMeals.map(cm => `
              <div style="padding: 7px 10px; background: #fffbeb; border: 1px solid #fde68a; border-radius: 7px; margin-bottom: 6px; font-size: 0.81rem;">
                <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                  <strong>[${escapeHtml(cm.meal_type)}] ${escapeHtml(cm.meal_desc)}</strong>
                  <span class="pill pill-danger">${Number(cm.effective_safe_hours).toFixed(1)}시간</span>
                </div>
                <div style="color:#64748b; font-size:0.74rem; margin-top:2px;">
                  식사일: ${escapeHtml(cm.meal_date || String(cm.recorded_at || '').slice(0, 10))} ${escapeHtml(cm.meal_time || '')} · 요인: ${escapeHtml((cm.allergen_tags || []).join(', ') || '없음')}${(cm.cofactor_tags || []).length ? ` · 컨디션: ${escapeHtml((cm.cofactor_tags || []).join(', '))}` : ''}
                </div>
              </div>
            `).join('') : '<div style="font-size:0.8rem; color:var(--safe); background:#f0fdf4; border:1px solid #bbf7d0; padding:8px 10px; border-radius:7px;">컨디션·음주와 주의 재료가 동시에 겹친 식사 기록이 없습니다.</div>';

            rpBox.innerHTML = summaryHtml + compListHtml;
          }
        }

        // 5. 상세 탭: 과거 증상 발생과 겹치는 식단
        const corrEl = document.getElementById('correlatedMealsList');
        if (corrEl) {
          if (!corr.length) {
            corrEl.innerHTML = '<div style="color:var(--text-muted);">과거 증상 발생과 직접 겹치는 식단 기록이 없습니다.</div>';
          } else {
            corrEl.innerHTML = corr.map(c => `
              <div style="padding:7px 10px; background:#fff1f2; border:1px solid #fecaca; border-radius:7px; margin-bottom:6px; font-size:0.82rem;">
                <div style="display:flex; justify-content:space-between; align-items:center;">
                  <strong>[${escapeHtml(c.meal_type)}] ${escapeHtml(c.meal_desc)}</strong>
                  <span class="pill pill-danger">${escapeHtml(c.reason)}</span>
                </div>
                <div style="color:#64748b; font-size:0.75rem; margin-top:2px;">식사일: ${escapeHtml(c.meal_date || String(c.recorded_at || '').slice(0, 10))} ${escapeHtml(c.meal_time || '')} · 요인: ${(c.allergen_tags || []).join(', ') || '없음'}</div>
              </div>
            `).join('');
          }
        }

        // 6. 최근 2주 달력 + 안전/주의 메뉴
        cachedDailyTrend14d = data.daily_trend_14d || [];
        const recDays = data.recorded_days_14d || 0;
        const streakSafe = data.streak_safe_meals || 0;
        const recBadge = document.getElementById('trendRecordedBadge');
        const streakBadge = document.getElementById('trendStreakBadge');
        if (recBadge) recBadge.innerText = `최근 2주 ${recDays}일 기록`;
        if (streakBadge) streakBadge.innerText = `연속 안심 ${streakSafe}끼`;

        if (!selectedTrendDate || !cachedDailyTrend14d.some(d => d.date === selectedTrendDate)) {
          const lastRecorded = [...cachedDailyTrend14d].reverse().find(d => d.total_count > 0);
          selectedTrendDate = lastRecorded ? lastRecorded.date : (cachedDailyTrend14d.length ? cachedDailyTrend14d[cachedDailyTrend14d.length - 1].date : null);
        }
        renderDailyTrend14d();

        const safeMenus = data.safe_menus || [];
        const safeBox = document.getElementById('safeMenusBox');
        if (safeBox) {
          safeBox.innerHTML = safeMenus.length
            ? safeMenus.map(m => `<span class="menu-tag menu-tag-safe">${escapeHtml(m.meal_desc)} <strong>${m.count}회</strong></span>`).join('')
            : '<span style="font-size: 0.8rem; color: var(--text-muted);">아직 기록된 안심 메뉴가 없습니다.</span>';
        }

        const cautionMenus = data.caution_menus || [];
        const cautionBox = document.getElementById('cautionMenusBox');
        if (cautionBox) {
          cautionBox.innerHTML = cautionMenus.length
            ? cautionMenus.map(m => {
                const algTxt = (m.allergen_tags || []).length ? ` (${m.allergen_tags.join(', ')})` : '';
                return `<span class="menu-tag menu-tag-caution">${escapeHtml(m.meal_desc)}${escapeHtml(algTxt)} <strong>${m.count}회</strong></span>`;
              }).join('')
            : '<span style="font-size: 0.8rem; color: var(--text-muted);">주의 재료 포함 기록이 없습니다.</span>';
        }
      }).catch(() => {});
  }

  function renderDailyTrend14d() {
    const grid = document.getElementById('trend14dGrid');
    if (!grid) return;
    if (!cachedDailyTrend14d.length) {
      grid.innerHTML = '';
      return;
    }
    grid.innerHTML = cachedDailyTrend14d.map(d => {
      const cls = `trend-${d.status || 'none'}`;
      const selCls = (d.date === selectedTrendDate) ? 'selected' : '';
      const cntTxt = d.total_count > 0 ? `${d.total_count}식` : '-';
      return `
        <div class="trend-day-tile ${cls} ${selCls}" onclick="selectTrendDay('${d.date}')" title="${escapeHtml(d.date)} (${escapeHtml(d.weekday)})">
          <div class="trend-day-date">${escapeHtml(d.label)}</div>
          <div class="trend-day-wd">${escapeHtml(d.weekday)}${d.is_today ? '·오늘' : ''}</div>
          <div class="trend-day-cnt">${cntTxt}</div>
        </div>
      `;
    }).join('');
    renderSelectedTrendDetail();
  }

  function selectTrendDay(dateStr) {
    selectedTrendDate = dateStr;
    renderDailyTrend14d();
  }

  function renderSelectedTrendDetail() {
    const panel = document.getElementById('trendDayDetailPanel');
    if (!panel) return;
    const day = cachedDailyTrend14d.find(d => d.date === selectedTrendDate);
    if (!day) {
      panel.innerHTML = '<span style="color: var(--text-muted);">날짜를 클릭하면 해당 날짜의 식단 요약이 표시됩니다.</span>';
      return;
    }
    const header = `<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:6px;">
      <strong style="color:#0f172a;">${escapeHtml(day.date)} (${escapeHtml(day.weekday)}요일) 식단 요약</strong>
      <span style="font-size:0.75rem; color:var(--text-muted);">총 ${day.total_count}식 · 알레르겐 포함 ${day.allergen_count}식${day.compound_count > 0 ? ` · 복합위험 ${day.compound_count}식` : ''}${day.has_episode ? ' · 발작 기록일' : ''}</span>
    </div>`;
    if (!day.meals || !day.meals.length) {
      panel.innerHTML = header + '<div style="color:var(--text-muted);">이 날짜에 기록된 식단이 없습니다.</div>';
      return;
    }
    const itemsHtml = day.meals.map(m => {
      const algPills = (m.allergen_tags || []).length
        ? m.allergen_tags.map(t => `<span class="pill ${(t === '알코올' || t === '음주') ? 'pill-alcohol' : 'pill-danger'}" style="margin-left:3px;">${escapeHtml(t)}</span>`).join('')
        : '<span class="pill pill-safe" style="margin-left:3px;">안전</span>';
      const cofTxt = (m.cofactor_tags || []).length ? ` · 컨디션(${m.cofactor_tags.join(', ')})` : '';
      return `
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; padding:4px 0; border-top:1px dashed #e2e8f0;">
          <div>
            <strong>[${escapeHtml(m.meal_type)}]</strong> ${escapeHtml(m.meal_desc)}
            <span style="color:var(--text-muted); font-size:0.76rem; margin-left:4px;">(${escapeHtml(m.meal_time || '-')})</span>
            ${algPills}
          </div>
          <span style="font-size:0.75rem; color:#334155;">적용 안전시간 <strong>${Number(m.effective_safe_hours).toFixed(1)}h</strong>${escapeHtml(cofTxt)}</span>
        </div>
      `;
    }).join('');
    panel.innerHTML = header + itemsHtml;
  }

  // ------------------ 운동 전 식사 시간 계산기 ------------------
  function highlightPlannerPreset(timeStr) {
    document.querySelectorAll('.preset-time-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.time === timeStr);
    });
  }

  function onPlannerTimeInput() {
    const val = document.getElementById('plannerExerciseTime')?.value || '21:00';
    highlightPlannerPreset(val);
    updateMealCutoffPlanner();
  }

  function setPlannerPreset(timeStr) {
    const input = document.getElementById('plannerExerciseTime');
    if (input) {
      input.value = timeStr;
      highlightPlannerPreset(timeStr);
      updateMealCutoffPlanner();
    }
  }

  function togglePlannerChip(btn, activeClass) {
    btn.classList.toggle(activeClass);
    updateMealCutoffPlanner();
  }

  function syncPlannerCofactorFromTracker() {
    const cofs = getSelectedCofactors();
    const chip = document.getElementById('planCofactorChip');
    if (chip) {
      chip.classList.toggle('active', cofs.length > 0);
      chip.innerText = cofs.length ? `컨디션 저하: ${cofs.join(', ')} (+30분)` : '컨디션 저하 (+30분)';
    }
    updateMealCutoffPlanner();
  }

  function formatMinutesAsClock(totalMins) {
    let dayPrefix = '';
    let mins = Math.round(totalMins);
    while (mins < 0) {
      mins += 1440;
      dayPrefix = '전날 ';
    }
    mins = mins % 1440;
    const h = String(Math.floor(mins / 60)).padStart(2, '0');
    const m = String(mins % 60).padStart(2, '0');
    return `${dayPrefix}${h}:${m}`;
  }

  function updateMealCutoffPlanner() {
    const timeVal = document.getElementById('plannerExerciseTime')?.value || '21:00';
    const baseHours = parseFloat(document.getElementById('plannerBaseHours')?.value || '4.0');

    const hasWheat = document.getElementById('planAlgWheat')?.classList.contains('active-warning');
    const hasShrimp = document.getElementById('planAlgShrimp')?.classList.contains('active-danger');
    const hasEgg = document.getElementById('planAlgEgg')?.classList.contains('active-warning');
    const hasAlcohol = document.getElementById('planAlgAlcohol')?.classList.contains('active-danger');
    const hasAllergen = hasWheat || hasShrimp || hasEgg;
    const hasCof = !!document.getElementById('planCofactorChip')?.classList.contains('active');

    const algBuf = hasAllergen ? 1.0 : 0.0;
    const alcBuf = hasAlcohol ? 1.0 : 0.0;
    const cofBuf = hasCof ? 0.5 : 0.0;
    const effGap = baseHours + algBuf + alcBuf + cofBuf;

    const [exH, exM] = timeVal.split(':').map(Number);
    const exTotalMins = (exH || 0) * 60 + (exM || 0);
    const cutoffStr = formatMinutesAsClock(exTotalMins - effGap * 60);
    const dangerStartStr = formatMinutesAsClock(exTotalMins - 120);

    const parts = [`기본 ${baseHours.toFixed(1)}h`];
    if (algBuf > 0) parts.push('주의 재료 +1.0h');
    if (alcBuf > 0) parts.push('알코올 +1.0h');
    if (cofBuf > 0) parts.push('컨디션 +0.5h');

    const cutoffEl = document.getElementById('plannerCutoffTime');
    const cutoffSubEl = document.getElementById('plannerCutoffSub');
    const dangerEl = document.getElementById('plannerDangerStart');
    if (cutoffEl) cutoffEl.innerText = `${cutoffStr} 전까지 식사를 마치세요`;
    if (cutoffSubEl) cutoffSubEl.innerText = `${timeVal} 운동 기준 · 총 ${effGap.toFixed(1)}시간 간격 (${parts.join(' + ')})`;
    if (dangerEl) dangerEl.innerHTML = `${dangerStartStr} 이후 식사는 위험<br><span style="font-weight: 500; font-size: 0.72rem;">(운동 직전 2시간 절대 금지)</span>`;

    const tipsBox = document.getElementById('plannerHiddenTipsBox');
    if (tipsBox) {
      const tips = [];
      if (hasWheat) tips.push('<strong>밀가루 숨은 성분:</strong> 튀김옷·돈까스, 어묵, 카레/짜장 루, 일부 간장·소스류에도 들어갈 수 있어요.');
      if (hasShrimp) tips.push('<strong>새우·갑각류 숨은 성분:</strong> 김치 새우젓, 해물 육수, 게맛살·어묵, 굴소스를 확인하세요.');
      if (hasEgg) tips.push('<strong>계란 숨은 성분:</strong> 마요네즈·소스, 튀김 반죽, 빵·생면류에 들어갈 수 있어요.');
      if (hasAlcohol) tips.push('<strong>알코올(음주) 주의:</strong> 음주는 위장관 점막 투과성을 높여 FDEIA 반응 임계값을 크게 낮춥니다. 알레르겐 음식과 함께 섭취한 경우 특히 위험합니다.');
      if (hasCof) tips.push('<strong>컨디션 저하 중:</strong> 평소 괜찮던 소량에도 반응할 수 있으니 시간 간격을 꼭 지켜주세요.');
      if (tips.length) {
        tipsBox.style.display = 'block';
        tipsBox.innerHTML = tips.join('<br>');
      } else {
        tipsBox.style.display = 'none';
        tipsBox.innerHTML = '';
      }
    }
  }

