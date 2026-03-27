const MC = {
    currentView: 'home',
    cache: {},
    countdownInterval: null,
    clockInterval: null,
    autoRefreshInterval: null,
    gradeFilter: 'All',
    deadlineClassFilter: 'All',
    deadlineStatusFilter: 'all',
    screenshotFilter: null,
    _pendingGradeFilter: null,

    async init() {
        document.querySelectorAll('.tab').forEach(btn => {
            btn.addEventListener('click', () => this.switchView(btn.dataset.view));
        });
        document.getElementById('refresh-btn').addEventListener('click', () => this.refresh());

        document.addEventListener('keydown', e => {
            if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.tagName === 'SELECT') return;
            const map = { '1': 'home', '2': 'grades', '3': 'deadlines', '4': 'screenshots', '5': 'settings' };
            if (map[e.key]) this.switchView(map[e.key]);
            if (e.key === 'r' || e.key === 'R') this.refresh();
        });

        this.updateClock();
        this.clockInterval = setInterval(() => this.updateClock(), 1000);
        this.autoRefreshInterval = setInterval(() => this.silentRefresh(), 5 * 60 * 1000);

        await this.loadHome();
    },

    updateClock() {
        const now = new Date();
        document.getElementById('clock').textContent =
            now.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', hour12: false });
    },

    async switchView(view) {
        this.currentView = view;
        document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.view === view));
        document.querySelectorAll('.view').forEach(v => v.classList.toggle('active', v.id === `view-${view}`));

        if (view === 'home') {
            if (!this.cache.dashboard) await this.loadHome();
        } else if (view === 'grades') {
            await this.loadGrades();
            if (this._pendingGradeFilter) {
                this.gradeFilter = this._pendingGradeFilter;
                this._pendingGradeFilter = null;
                if (this.cache.grades) {
                    this.renderGradeFilters(Object.keys(this.cache.grades));
                    this.renderGradesView(this.cache.grades);
                }
            }
        } else if (view === 'deadlines') {
            await this.loadDeadlines();
        } else if (view === 'screenshots') {
            await this.loadScreenshots();
        } else if (view === 'settings') {
            await this.loadSettings();
        }
    },

    showLoading() { document.getElementById('loading-overlay').classList.remove('hidden'); },
    hideLoading() { document.getElementById('loading-overlay').classList.add('hidden'); },

    showToast(msg, type = 'error') {
        const container = document.getElementById('toast-container');
        const toast = document.createElement('div');
        toast.className = `toast toast-${type}`;
        toast.textContent = msg;
        container.appendChild(toast);
        setTimeout(() => { toast.classList.add('toast-fade'); setTimeout(() => toast.remove(), 300); }, 3000);
    },

    async fetchJSON(url) {
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 15000);
        try {
            const res = await fetch(url, { signal: controller.signal });
            clearTimeout(timeout);
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            return res.json();
        } catch (e) {
            clearTimeout(timeout);
            if (e.name === 'AbortError') throw new Error('Request timed out');
            throw e;
        }
    },

    // ===== HOME =====
    async loadHome() {
        this.showLoading();
        try {
            const [dashboard, perf] = await Promise.all([
                this.fetchJSON('/api/dashboard'),
                this.fetchJSON('/api/performance'),
            ]);
            this.cache.dashboard = dashboard;
            this.cache.performance = perf;
            this.renderAlerts(dashboard.alerts);
            this.renderQuickStats(dashboard.quick_stats);
            this.renderDueToday(dashboard.due_today, dashboard.overdue);
            this.renderDeadlineCountdown(dashboard.upcoming_deadlines);
            Charts.createPerformanceChart('perf-chart', perf);
            this.renderClassOverview(dashboard.class_summary);
            this.startCountdown();
        } catch (e) {
            console.error('Failed to load dashboard:', e);
            this.showToast('Failed to load: ' + e.message);
        }
        this.hideLoading();
    },

    renderAlerts(alerts) {
        const el = document.getElementById('alert-banner');
        if (!alerts || !alerts.length) { el.innerHTML = ''; return; }

        const priority = { missing_work: 0, grade_drop: 1, grade_context_warning: 2, deadline_warning: 3, positive_streak: 4 };
        alerts.sort((a, b) => (priority[a.alert_type] ?? 5) - (priority[b.alert_type] ?? 5));

        el.innerHTML = alerts.map(a => {
            const color = ['missing_work', 'grade_drop'].includes(a.alert_type) ? 'red'
                : a.alert_type === 'positive_streak' ? 'green' : 'orange';
            return `<div class="alert-item alert-${color}">
                <div class="alert-dot"></div>
                <div class="alert-text">
                    <span class="alert-title">${esc(a.title)}</span>
                    <span class="alert-message">${esc(a.message || '')}</span>
                </div>
                <button class="alert-dismiss" onclick="MC.dismissAlert(${a.id}, this)">&times;</button>
            </div>`;
        }).join('');
    },

    async dismissAlert(id, btn) {
        try {
            await fetch(`/api/alerts/${id}/read`, { method: 'POST' });
            btn.closest('.alert-item').remove();
            if (!document.querySelector('.alert-item')) document.getElementById('alert-banner').innerHTML = '';
        } catch (e) { this.showToast('Failed to dismiss'); }
    },

    renderQuickStats(s) {
        document.getElementById('quick-stats').innerHTML = `
            <div class="stat-card">
                <div class="stat-value ${s.overdue_count > 0 ? 'accent-red' : 'accent-blue'}">${s.overdue_count > 0 ? s.overdue_count : s.due_today}</div>
                <div class="stat-label">${s.overdue_count > 0 ? 'Overdue' : 'Due Today'}</div>
            </div>
            <div class="stat-card">
                <div class="stat-value accent-orange">${s.due_this_week}</div>
                <div class="stat-label">This Week</div>
            </div>
            <div class="stat-card">
                <div class="stat-value accent-green">${s.avg_grade != null ? s.avg_grade + '%' : '--'}</div>
                <div class="stat-label">Average</div>
            </div>
            <div class="stat-card">
                <div class="stat-value ${s.missing_work_count > 0 ? 'accent-red' : ''}">${s.missing_work_count}</div>
                <div class="stat-label">Missing</div>
            </div>`;
    },

    renderDueToday(dueToday, overdue) {
        const el = document.getElementById('due-today');
        const items = [...(overdue || []).map(d => ({ ...d, _overdue: true })), ...(dueToday || [])];

        if (!items.length) {
            el.innerHTML = '<div class="today-empty">Nothing due today</div>';
            return;
        }

        el.innerHTML = items.map(dl => {
            const timeText = dl._overdue ? 'OVERDUE' : this.formatCountdown(dl.hours_remaining);
            const colorClass = dl._overdue ? 'countdown-red' : 'countdown-orange';
            return `<div class="today-item ${dl._overdue ? 'today-overdue' : ''}">
                <div class="today-info">
                    <span class="today-title">${esc(dl.title)}</span>
                    <span class="today-class">${esc(dl.class_name || 'Unassigned')}</span>
                </div>
                <span class="today-time mono ${colorClass}">${timeText}</span>
            </div>`;
        }).join('');
    },

    renderDeadlineCountdown(deadlines) {
        const el = document.getElementById('deadline-countdown');
        if (!deadlines || !deadlines.length) {
            el.innerHTML = '<div class="empty-state"><div class="empty-state-text">No upcoming deadlines</div></div>';
            return;
        }

        el.innerHTML = deadlines.map(dl => {
            const hrs = dl.hours_remaining;
            const urgency = hrs == null ? 'green' : hrs < 0 ? 'overdue' : hrs < 24 ? 'red' : hrs < 72 ? 'orange' : 'green';
            const countdownColor = urgency === 'overdue' ? 'red' : urgency;
            return `<div class="deadline-card urgency-${urgency}" data-hours="${hrs ?? ''}" onclick="MC.toggleDeadlineExpand(this)">
                <div class="deadline-title" title="${esc(dl.title)}">${esc(dl.title)}</div>
                <div class="deadline-class">${esc(dl.class_name || 'Unassigned')}</div>
                <div class="deadline-countdown countdown-${countdownColor}">${this.formatCountdown(hrs)}</div>
                <div class="deadline-date">${dl.due_date ? dl.due_date.substring(0, 10) : '???'}</div>
                <div class="deadline-expand">
                    <div class="deadline-expand-label">Class</div>
                    <div class="deadline-expand-value">${esc(dl.class_name || 'Unassigned')}</div>
                    <div class="deadline-expand-label">Due</div>
                    <div class="deadline-expand-value">${dl.due_date ? dl.due_date.replace('T', ' ').substring(0, 16) : 'Unknown'}</div>
                    ${dl.description ? `<div class="deadline-expand-label">Notes</div><div class="deadline-expand-value">${esc(dl.description)}</div>` : ''}
                </div>
            </div>`;
        }).join('');
    },

    toggleDeadlineExpand(card) {
        card.classList.toggle('expanded');
    },

    formatCountdown(hours) {
        if (hours == null) return '--';
        if (hours < 0) return 'OVERDUE';
        if (hours < 1) return Math.floor(hours * 60) + 'm';
        if (hours < 24) return Math.floor(hours) + 'h ' + Math.floor((hours % 1) * 60) + 'm';
        return Math.floor(hours / 24) + 'd ' + Math.floor(hours % 24) + 'h';
    },

    startCountdown() {
        if (this.countdownInterval) clearInterval(this.countdownInterval);
        this.countdownInterval = setInterval(() => {
            document.querySelectorAll('.deadline-card').forEach(card => {
                let hrs = parseFloat(card.dataset.hours);
                if (isNaN(hrs)) return;
                hrs -= 1 / 60;
                card.dataset.hours = hrs;
                const el = card.querySelector('.deadline-countdown');
                if (el) el.textContent = this.formatCountdown(hrs);
            });
        }, 60000);
    },

    renderClassOverview(classes) {
        const el = document.getElementById('class-overview');
        el.innerHTML = classes.map((c, i) => {
            const healthClass = c.avg_percentage == null ? ''
                : c.avg_percentage >= 85 ? 'health-green'
                : c.avg_percentage >= 70 ? 'health-orange' : 'health-red';
            const avgText = c.avg_percentage != null ? c.avg_percentage + '%' : '--';

            return `<div class="class-card" onclick="MC.goToClassGrades('${esc(c.class_name)}')">
                <div class="class-header">
                    <div class="class-name">${esc(c.class_name)}</div>
                    <div class="class-avg ${healthClass}">${avgText}</div>
                </div>
                <div class="class-meta">
                    <span>${c.grade_count} grades</span>
                    ${c.missing_count > 0 ? `<span class="badge-missing">${c.missing_count} missing</span>` : ''}
                </div>
                ${c.sparkline && c.sparkline.length >= 2
                    ? `<div class="sparkline-container"><canvas id="spark-${i}"></canvas></div>`
                    : ''}
            </div>`;
        }).join('');

        requestAnimationFrame(() => {
            classes.forEach((c, i) => {
                if (c.sparkline && c.sparkline.length >= 2) {
                    Charts.createSparkline(document.getElementById(`spark-${i}`), c.sparkline);
                }
            });
        });
    },

    async goToClassGrades(className) {
        this._pendingGradeFilter = className;
        this.gradeFilter = className;
        await this.switchView('grades');
    },

    // ===== GRADES =====
    async loadGrades() {
        this.showLoading();
        try {
            const data = await this.fetchJSON('/api/grades');
            this.cache.grades = data;
            this.renderGradeFilters(Object.keys(data));
            this.renderGradesView(data);
        } catch (e) {
            console.error('Grades failed:', e);
            this.showToast('Failed to load grades');
        }
        this.hideLoading();
    },

    renderGradeFilters(classes) {
        const el = document.getElementById('grade-class-filter');
        el.innerHTML = ['All', ...classes.sort()].map(c =>
            `<button class="filter-pill ${c === this.gradeFilter ? 'active' : ''}" onclick="MC.filterGrades('${esc(c)}')">${esc(c)}</button>`
        ).join('');
    },

    filterGrades(cls) {
        this.gradeFilter = cls;
        if (this.cache.grades) {
            this.renderGradeFilters(Object.keys(this.cache.grades));
            this.renderGradesView(this.cache.grades);
        }
    },

    renderGradesView(data) {
        const container = document.getElementById('grade-cards');
        const filtered = this.gradeFilter === 'All' ? data : { [this.gradeFilter]: data[this.gradeFilter] || [] };

        Charts.createTrendChart('grade-trend-chart', data, this.gradeFilter === 'All' ? null : this.gradeFilter);

        if (!Object.keys(filtered).length) {
            container.innerHTML = '<div class="empty-state"><div class="empty-state-text">No grades yet</div><div class="empty-state-hint">python3 missionctrl.py gradebot</div></div>';
            return;
        }

        container.innerHTML = '';
        Object.entries(filtered).sort(([a], [b]) => a.localeCompare(b)).forEach(([cls, grades]) => {
            if (!grades) return;
            const pcts = grades.filter(g => g.percentage != null).map(g => g.percentage);
            const avg = pcts.length ? (pcts.reduce((a, b) => a + b, 0) / pcts.length).toFixed(1) + '%' : '--';

            const card = document.createElement('div');
            card.className = 'grade-class-card';
            card.innerHTML = `
                <div class="grade-class-header" onclick="this.nextElementSibling.classList.toggle('open')">
                    <span class="grade-class-name">${esc(cls)} <span style="color:var(--text-muted);font-weight:400">(${grades.length})</span></span>
                    <span class="grade-class-avg">${avg}</span>
                </div>
                <div class="grade-class-body ${this.gradeFilter !== 'All' ? 'open' : ''}">
                    <table class="grade-table">
                        <thead><tr><th>Date</th><th>Assignment</th><th>Category</th><th>Score</th><th>%</th></tr></thead>
                        <tbody>${grades.map(g => {
                            const pctClass = g.is_missing ? 'grade-missing'
                                : g.percentage == null ? ''
                                : g.percentage >= 90 ? 'grade-excellent'
                                : g.percentage >= 85 ? 'grade-good'
                                : g.percentage >= 70 ? 'grade-ok'
                                : 'grade-low';
                            return `<tr class="${pctClass}">
                            <td class="mono">${esc(g.date || '--')}</td>
                            <td>${esc(g.assignment_name)}</td>
                            <td>${esc(g.category || '--')}</td>
                            <td class="mono">${g.score != null ? g.score + '/' + (g.points_possible || '?') : '--'}</td>
                            <td class="mono grade-pct">${g.percentage != null ? g.percentage + '%' : '--'}</td>
                        </tr>`;
                        }).join('')}</tbody>
                    </table>
                </div>`;
            container.appendChild(card);
        });
    },

    // ===== DEADLINES =====
    async loadDeadlines() {
        this.showLoading();
        try {
            // Populate class dropdown for task form
            const classes = await this.fetchJSON('/api/classes');
            const sel = document.getElementById('task-class');
            if (sel && sel.options.length <= 1) {
                classes.forEach(c => { const o = new Option(c, c); sel.add(o); });
            }

            const data = await this.fetchJSON('/api/deadlines');
            this.cache.deadlines = data;
            this.renderDeadlineFilters(data);
            this.renderDeadlinesView(data);
        } catch (e) {
            console.error('Deadlines failed:', e);
            this.showToast('Failed to load deadlines');
        }
        this.hideLoading();
    },

    renderDeadlineFilters(data) {
        const classes = [...new Set(data.map(r => r.deadline.class_name).filter(Boolean))].sort();
        document.getElementById('deadline-class-filter').innerHTML = ['All', ...classes].map(c =>
            `<button class="filter-pill ${c === this.deadlineClassFilter ? 'active' : ''}" onclick="MC.filterDeadlineClass('${esc(c)}')">${esc(c)}</button>`
        ).join('');

        document.getElementById('deadline-status-filter').innerHTML = [['all','All'],['matched','Matched'],['unmatched','Unmatched'],['events','Events']].map(([v, l]) =>
            `<button class="filter-pill ${v === this.deadlineStatusFilter ? 'active' : ''}" onclick="MC.filterDeadlineStatus('${v}')">${l}</button>`
        ).join('');
    },

    filterDeadlineClass(cls) {
        this.deadlineClassFilter = cls;
        if (this.cache.deadlines) { this.renderDeadlineFilters(this.cache.deadlines); this.renderDeadlinesView(this.cache.deadlines); }
    },

    filterDeadlineStatus(status) {
        this.deadlineStatusFilter = status;
        if (this.cache.deadlines) { this.renderDeadlineFilters(this.cache.deadlines); this.renderDeadlinesView(this.cache.deadlines); }
    },

    renderDeadlinesView(data) {
        let filtered = data;
        if (this.deadlineClassFilter !== 'All') filtered = filtered.filter(r => r.deadline.class_name === this.deadlineClassFilter);
        if (this.deadlineStatusFilter !== 'all') {
            if (this.deadlineStatusFilter === 'matched') filtered = filtered.filter(r => r.grade);
            else if (this.deadlineStatusFilter === 'unmatched') filtered = filtered.filter(r => !r.grade && r.match_method !== 'event_filtered');
            else if (this.deadlineStatusFilter === 'events') filtered = filtered.filter(r => r.match_method === 'event_filtered');
        }

        const el = document.getElementById('deadline-list');
        if (!filtered.length) { el.innerHTML = '<div class="empty-state"><div class="empty-state-text">No deadlines match filters</div></div>'; return; }

        el.innerHTML = filtered.map(r => {
            const dl = r.deadline;
            const method = r.match_method;
            const isEvent = method === 'event_filtered';

            let badgeClass, badgeText;
            if (isEvent) { badgeClass = 'badge-event'; badgeText = 'event'; }
            else if (method === 'class+date') { badgeClass = 'badge-matched'; badgeText = 'matched'; }
            else if (method === 'inferred') { badgeClass = 'badge-inferred'; badgeText = 'inferred'; }
            else if (method === 'ai') { badgeClass = 'badge-ai'; badgeText = 'ai'; }
            else { badgeClass = 'badge-unmatched'; badgeText = 'unmatched'; }

            const hrs = dl.hours_remaining;
            const timeText = hrs == null ? '--' : hrs < 0 ? 'OVERDUE' : hrs < 24 ? Math.floor(hrs) + 'h' : Math.floor(hrs / 24) + 'd';
            const timeColor = hrs == null ? '' : hrs < 0 ? 'countdown-red' : hrs < 24 ? 'countdown-red' : hrs < 72 ? 'countdown-orange' : 'countdown-green';

            const gradeInfo = r.grade ? `${esc(r.grade.assignment_name)} ${r.grade.percentage != null ? r.grade.percentage + '%' : '--'}` : '';

            return `<div class="deadline-list-item ${isEvent ? 'event-row' : ''}">
                <span class="match-badge ${badgeClass}">${badgeText}</span>
                <div class="dl-info">
                    <div class="dl-title" title="${esc(dl.title)}">${esc(dl.title)}</div>
                    <div class="dl-meta">${esc(dl.class_name || 'Unassigned')} &middot; ${(dl.due_date || '???').substring(0, 10)}</div>
                </div>
                ${gradeInfo ? `<div class="dl-grade-info">${gradeInfo}</div>` : ''}
                <div class="dl-time ${timeColor}">${timeText}</div>
            </div>`;
        }).join('');
    },

    // ===== TASK CREATION =====
    toggleTaskForm() {
        document.getElementById('task-form-area').classList.toggle('open');
    },

    async createTask() {
        const title = document.getElementById('task-title').value.trim();
        const cls = document.getElementById('task-class').value;
        const due = document.getElementById('task-due').value;

        if (!title) { this.showToast('Enter a task title'); return; }

        try {
            const res = await fetch('/api/deadlines/create', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ title, class_name: cls || null, due_date: due || null }),
            });
            if (!res.ok) throw new Error('Failed');
            document.getElementById('task-title').value = '';
            document.getElementById('task-due').value = '';
            this.toggleTaskForm();
            this.showToast('Task added', 'success');
            this.cache.deadlines = null;
            await this.loadDeadlines();
        } catch (e) {
            this.showToast('Failed to create task');
        }
    },

    // ===== SCREENSHOTS =====
    async loadScreenshots() {
        this.showLoading();
        try {
            const url = this.screenshotFilter ? `/api/screenshots?category=${encodeURIComponent(this.screenshotFilter)}` : '/api/screenshots';
            const data = await this.fetchJSON(url);
            this.cache.screenshots = data;
            this.renderScreenshotFilters();
            this.renderScreenshotsView(data);
        } catch (e) { console.error('Screenshots failed:', e); this.showToast('Failed to load screenshots'); }
        this.hideLoading();
    },

    renderScreenshotFilters() {
        document.getElementById('screenshot-filter').innerHTML = [null, 'School', 'Code', 'Gaming', 'Maker', 'Chat', 'Research'].map(c =>
            `<button class="filter-pill ${c === this.screenshotFilter ? 'active' : ''}" onclick="MC.filterScreenshots(${c ? "'" + c + "'" : 'null'})">${c || 'All'}</button>`
        ).join('');
    },

    filterScreenshots(cat) { this.screenshotFilter = cat; this.loadScreenshots(); },

    renderScreenshotsView(data) {
        const el = document.getElementById('screenshot-gallery');
        if (!data || !data.length) {
            el.innerHTML = '<div class="empty-state"><div class="empty-state-text">No screenshots</div><div class="empty-state-hint">python3 missionctrl.py screensort</div></div>';
            return;
        }
        el.innerHTML = data.map(s => `
            <div class="screenshot-card">
                <img class="screenshot-img" src="/api/screenshot-image/${s.id}" alt="${esc(s.new_name)}" loading="lazy" onerror="this.style.display='none'">
                <div class="screenshot-meta">
                    <div class="screenshot-name">${esc(s.new_name)}</div>
                    <div class="screenshot-desc">${esc(s.description || '')}</div>
                    <div class="screenshot-tags">
                        <span class="screenshot-tag cat">${esc(s.category)}</span>
                        ${s.subcategory ? `<span class="screenshot-tag">${esc(s.subcategory)}</span>` : ''}
                    </div>
                </div>
            </div>`).join('');
    },

    // ===== SETTINGS =====
    async loadSettings() {
        this.showLoading();
        try {
            const data = await this.fetchJSON('/api/settings');
            document.getElementById('settings-mb-user').value = data.managebac_username || '';
            document.getElementById('settings-mb-pass').value = '';
            document.getElementById('settings-mb-pass').placeholder = data.managebac_has_password ? 'Password saved in Keychain' : 'Enter password';
            document.getElementById('settings-mb-status').textContent = data.managebac_has_password ? 'Password stored in Keychain' : 'No password set';
            document.getElementById('settings-mb-status').className = 'settings-status ' + (data.managebac_has_password ? 'status-ok' : 'status-warn');

            document.getElementById('settings-ps-user').value = data.powerschool_username || '';
            document.getElementById('settings-ps-pass').value = '';
            document.getElementById('settings-ps-pass').placeholder = data.powerschool_has_password ? 'Password saved in Keychain' : 'Enter password';
            document.getElementById('settings-ps-status').textContent = data.powerschool_has_password ? 'Password stored in Keychain' : 'No password set';
            document.getElementById('settings-ps-status').className = 'settings-status ' + (data.powerschool_has_password ? 'status-ok' : 'status-warn');

            document.getElementById('settings-gemini-key').value = '';
            document.getElementById('settings-gemini-key').placeholder = data.gemini_api_key || 'Enter API key';
            document.getElementById('settings-ical-url').value = data.ical_url || '';
        } catch (e) {
            this.showToast('Failed to load settings');
        }
        this.hideLoading();
    },

    async saveSettings() {
        const payload = {};
        const mbUser = document.getElementById('settings-mb-user').value.trim();
        const mbPass = document.getElementById('settings-mb-pass').value;
        const psUser = document.getElementById('settings-ps-user').value.trim();
        const psPass = document.getElementById('settings-ps-pass').value;
        const gemini = document.getElementById('settings-gemini-key').value.trim();
        const ical = document.getElementById('settings-ical-url').value.trim();

        if (mbUser) payload.managebac_username = mbUser;
        if (mbPass) payload.managebac_password = mbPass;
        if (psUser) payload.powerschool_username = psUser;
        if (psPass) payload.powerschool_password = psPass;
        if (gemini) payload.gemini_api_key = gemini;
        if (ical) payload.ical_url = ical;

        try {
            const res = await fetch('/api/settings', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            if (!res.ok) throw new Error('Failed');
            this.showToast('Settings saved', 'success');
            await this.loadSettings();
        } catch (e) {
            this.showToast('Failed to save settings');
        }
    },

    // ===== REFRESH =====
    async refresh() {
        this.cache = {};
        Charts.destroyAll();
        this.showLoading();
        try {
            const [data, perf] = await Promise.all([
                this.fetchJSON('/api/refresh'),
                this.fetchJSON('/api/performance'),
            ]);
            this.cache.dashboard = data;
            this.cache.performance = perf;
            this.renderAlerts(data.alerts);
            this.renderQuickStats(data.quick_stats);
            this.renderDueToday(data.due_today, data.overdue);
            this.renderDeadlineCountdown(data.upcoming_deadlines);
            Charts.createPerformanceChart('perf-chart', perf);
            this.renderClassOverview(data.class_summary);
            this.startCountdown();
            this.showToast('Refreshed', 'success');
        } catch (e) { this.showToast('Refresh failed'); }
        this.hideLoading();
    },

    async silentRefresh() {
        try {
            const data = await this.fetchJSON('/api/dashboard');
            this.cache.dashboard = data;
            if (this.currentView === 'home') {
                this.renderAlerts(data.alerts);
                this.renderQuickStats(data.quick_stats);
                this.renderDueToday(data.due_today, data.overdue);
                this.renderDeadlineCountdown(data.upcoming_deadlines);
                this.startCountdown();
            }
        } catch (e) { /* silent */ }
    },
};

function esc(str) {
    if (!str) return '';
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

document.addEventListener('DOMContentLoaded', () => MC.init());
