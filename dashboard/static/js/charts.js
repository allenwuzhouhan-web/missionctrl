const Charts = {
    instances: {},

    destroy(key) {
        if (this.instances[key]) {
            this.instances[key].destroy();
            delete this.instances[key];
        }
    },

    destroyAll() {
        Object.keys(this.instances).forEach(k => this.destroy(k));
    },

    createSparkline(canvas, dataPoints) {
        if (!canvas || dataPoints.length < 2) return null;

        const key = canvas.id || `spark-${Math.random()}`;
        this.destroy(key);

        const trend = dataPoints[dataPoints.length - 1] - dataPoints[0];
        const color = trend > 0 ? '#30d158' : trend < 0 ? '#ff453a' : '#0a84ff';

        const chart = new Chart(canvas, {
            type: 'line',
            data: {
                labels: dataPoints.map((_, i) => i),
                datasets: [{
                    data: dataPoints,
                    borderColor: color,
                    borderWidth: 1.5,
                    pointRadius: 0,
                    tension: 0.4,
                    fill: false,
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false }, tooltip: { enabled: false } },
                scales: { x: { display: false }, y: { display: false } },
                animation: { duration: 400 },
            }
        });

        this.instances[key] = chart;
        return chart;
    },

    createPerformanceChart(canvasId, perfData) {
        this.destroy('performance');
        const container = document.getElementById(canvasId)?.parentElement;
        if (!container) return;

        const filtered = perfData.filter(c => c.grade_count > 0);
        if (!filtered.length) {
            container.innerHTML = '<div class="chart-empty">No grade data yet. Run gradebot to pull grades.</div>';
            return;
        }

        container.innerHTML = `<canvas id="${canvasId}"></canvas>`;
        const canvas = document.getElementById(canvasId);

        const labels = filtered.map(c => c.class_name.replace('(G8)', '').replace('(Grade 8)', '').trim());
        const values = filtered.map(c => c.avg_percentage ?? 0);
        const colors = filtered.map(c =>
            c.avg_percentage == null ? 'rgba(255,255,255,0.1)'
            : c.avg_percentage >= 85 ? '#30d158'
            : c.avg_percentage >= 70 ? '#ff9f0a'
            : '#ff453a'
        );

        const chart = new Chart(canvas, {
            type: 'bar',
            data: {
                labels,
                datasets: [{
                    data: values,
                    backgroundColor: colors.map(c => c.replace(')', ', 0.7)').replace('rgb', 'rgba').replace('#', '')),
                    backgroundColor: colors,
                    borderRadius: 6,
                    barThickness: 20,
                }]
            },
            options: {
                indexAxis: 'y',
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        backgroundColor: '#2c2c2e',
                        titleColor: '#f5f5f7',
                        bodyColor: 'rgba(255,255,255,0.55)',
                        borderColor: 'rgba(255,255,255,0.08)',
                        borderWidth: 1,
                        cornerRadius: 10,
                        callbacks: {
                            label: ctx => ctx.parsed.x != null ? ctx.parsed.x + '%' : 'No data',
                        },
                    },
                },
                scales: {
                    x: {
                        min: 0, max: 100,
                        ticks: { color: 'rgba(255,255,255,0.3)', font: { size: 10, family: 'SF Mono, Menlo, monospace' }, callback: v => v + '%' },
                        grid: { color: 'rgba(255,255,255,0.04)' },
                    },
                    y: {
                        ticks: { color: 'rgba(255,255,255,0.55)', font: { size: 11 } },
                        grid: { display: false },
                    },
                },
                animation: { duration: 500 },
            },
            plugins: [{
                id: 'thresholdLine',
                beforeDraw(chart) {
                    const xScale = chart.scales.x;
                    const x = xScale.getPixelForValue(85);
                    const ctx = chart.ctx;
                    ctx.save();
                    ctx.strokeStyle = 'rgba(255, 159, 10, 0.35)';
                    ctx.lineWidth = 1;
                    ctx.setLineDash([4, 4]);
                    ctx.beginPath();
                    ctx.moveTo(x, chart.chartArea.top);
                    ctx.lineTo(x, chart.chartArea.bottom);
                    ctx.stroke();
                    ctx.restore();
                }
            }],
        });

        this.instances['performance'] = chart;
    },

    createTrendChart(canvasId, gradesByClass, selectedClass) {
        this.destroy('trend');
        const container = document.getElementById(canvasId)?.parentElement;
        if (!container) return;

        const classColors = [
            '#0a84ff', '#30d158', '#ff9f0a', '#ff453a', '#bf5af2',
            '#ff375f', '#64d2ff', '#ff6961', '#5ac8fa', '#ac8e68',
        ];

        const classes = selectedClass && selectedClass !== 'All'
            ? [selectedClass]
            : Object.keys(gradesByClass).slice(0, 6);

        let hasData = false;
        let datasets = [];
        const allDates = new Set();

        classes.forEach((cls, i) => {
            const grades = (gradesByClass[cls] || [])
                .filter(g => g.percentage != null && g.date)
                .map(g => ({ date: g.date, pct: g.percentage }))
                .sort((a, b) => a.date.localeCompare(b.date));

            if (!grades.length) return;
            hasData = true;
            grades.forEach(g => allDates.add(g.date));

            datasets.push({
                label: cls.replace('(G8)', '').trim(),
                data: grades.map(g => ({ x: g.date, y: g.pct })),
                borderColor: classColors[i % classColors.length],
                borderWidth: 2,
                pointRadius: 3,
                pointHoverRadius: 5,
                tension: 0.3,
                fill: false,
            });
        });

        if (!hasData) {
            container.innerHTML = '<div class="chart-empty">No scores yet. Run gradebot to pull grades.</div>';
            return;
        }

        container.innerHTML = `<canvas id="${canvasId}"></canvas>`;
        const canvas = document.getElementById(canvasId);

        const chart = new Chart(canvas, {
            type: 'line',
            data: { datasets },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: {
                        display: classes.length > 1,
                        labels: { color: 'rgba(255,255,255,0.55)', font: { size: 11 } },
                    },
                    tooltip: {
                        backgroundColor: '#2c2c2e',
                        titleColor: '#f5f5f7',
                        bodyColor: 'rgba(255,255,255,0.55)',
                        borderColor: 'rgba(255,255,255,0.08)',
                        borderWidth: 1,
                        cornerRadius: 10,
                        callbacks: { label: ctx => `${ctx.dataset.label}: ${ctx.parsed.y}%` },
                    },
                },
                scales: {
                    x: {
                        type: 'category',
                        labels: [...allDates].sort(),
                        ticks: { color: 'rgba(255,255,255,0.3)', font: { size: 10 }, maxTicksLimit: 10 },
                        grid: { color: 'rgba(255,255,255,0.04)' },
                    },
                    y: {
                        min: 0, max: 100,
                        ticks: { color: 'rgba(255,255,255,0.3)', font: { size: 10 }, callback: v => v + '%' },
                        grid: { color: 'rgba(255,255,255,0.04)' },
                    },
                },
                animation: { duration: 500 },
            },
            plugins: [{
                id: 'thresholdLine',
                beforeDraw(chart) {
                    const yScale = chart.scales.y;
                    const y = yScale.getPixelForValue(85);
                    const ctx = chart.ctx;
                    ctx.save();
                    ctx.strokeStyle = 'rgba(255, 159, 10, 0.35)';
                    ctx.lineWidth = 1;
                    ctx.setLineDash([4, 4]);
                    ctx.beginPath();
                    ctx.moveTo(chart.chartArea.left, y);
                    ctx.lineTo(chart.chartArea.right, y);
                    ctx.stroke();
                    ctx.restore();
                }
            }],
        });

        this.instances['trend'] = chart;
    },
};
