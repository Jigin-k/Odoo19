/** @odoo-module **/
/**
 * AI Accounting — Token Usage Dashboard Client Action
 *
 * Displays aggregated AI token statistics as a clean dashboard:
 *  - Summary KPI cards (total tokens, calls, avg latency, token split)
 *  - Feature breakdown table
 *  - Top users list
 *  - 7-day daily trend bar chart (drawn on <canvas>)
 */

import { Component, useState, onMounted, onWillStart, useRef } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { rpc } from "@web/core/network/rpc";

// ---------------------------------------------------------------------------
// Tiny canvas bar chart (no external deps)
// ---------------------------------------------------------------------------

/**
 * Draw a minimalist bar chart on a <canvas> element.
 * @param {HTMLCanvasElement} canvas
 * @param {Array<{date: string, tokens_total: number, calls: number}>} data
 */
function drawBarChart(canvas, data) {
    if (!canvas || !data || !data.length) return;

    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    const W = canvas.clientWidth;
    const H = canvas.clientHeight;
    canvas.width = W * dpr;
    canvas.height = H * dpr;
    ctx.scale(dpr, dpr);

    const pad = { top: 16, right: 12, bottom: 36, left: 48 };
    const chartW = W - pad.left - pad.right;
    const chartH = H - pad.top - pad.bottom;
    const maxVal = Math.max(...data.map((d) => d.tokens_total), 1);
    const barGap = 6;
    const barW = Math.max(4, (chartW - barGap * (data.length - 1)) / data.length);

    // Background
    ctx.clearRect(0, 0, W, H);

    // Grid lines (3)
    ctx.strokeStyle = "rgba(124,58,237,0.08)";
    ctx.lineWidth = 1;
    for (let i = 0; i <= 3; i++) {
        const y = pad.top + (chartH * (3 - i)) / 3;
        ctx.beginPath();
        ctx.moveTo(pad.left, y);
        ctx.lineTo(pad.left + chartW, y);
        ctx.stroke();
        // Y label
        ctx.fillStyle = "#9ca3af";
        ctx.font = `${10 * dpr / dpr}px Inter, sans-serif`;
        ctx.textAlign = "right";
        const label = Math.round((maxVal * i) / 3);
        ctx.fillText(label >= 1000 ? `${(label / 1000).toFixed(1)}k` : label, pad.left - 4, y + 4);
    }

    // Bars
    data.forEach((d, idx) => {
        const x = pad.left + idx * (barW + barGap);
        const barH = Math.max(2, (d.tokens_total / maxVal) * chartH);
        const y = pad.top + chartH - barH;

        // Gradient fill
        const grad = ctx.createLinearGradient(0, y, 0, y + barH);
        grad.addColorStop(0, "rgba(124,58,237,0.90)");
        grad.addColorStop(1, "rgba(167,139,250,0.55)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.roundRect(x, y, barW, barH, [4, 4, 0, 0]);
        ctx.fill();

        // X label — short date
        ctx.fillStyle = "#6b7280";
        ctx.font = `10px Inter, sans-serif`;
        ctx.textAlign = "center";
        const parts = d.date.split("-");
        ctx.fillText(`${parts[1]}/${parts[2]}`, x + barW / 2, pad.top + chartH + 18);
    });
}

// ---------------------------------------------------------------------------
// Dashboard Component
// ---------------------------------------------------------------------------

class UsageDashboard extends Component {
    static template = "accounting_ai.UsageDashboard";
    static props = ["*"];

    setup() {
        this.notification = useService("notification");
        this.chartRef = useRef("trendChart");

        this.state = useState({
            loading: true,
            totals: null,
            by_feature: [],
            top_users: [],
            daily_trend: [],
        });

        onWillStart(async () => {
            await this._loadStats();
        });

        onMounted(() => {
            this._drawChart();
        });
    }

    // -----------------------------------------------------------------------
    // Data loading
    // -----------------------------------------------------------------------

    async _loadStats() {
        try {
            const data = await rpc("/web/dataset/call_kw", {
                model: "ai.usage.log",
                method: "get_dashboard_stats",
                args: [],
                kwargs: {},
            });
            this.state.totals = data.totals;
            this.state.by_feature = data.by_feature || [];
            this.state.top_users = data.top_users || [];
            this.state.daily_trend = data.daily_trend || [];
        } catch (e) {
            this.notification.add("Could not load usage statistics.", { type: "warning" });
        } finally {
            this.state.loading = false;
        }
    }

    // -----------------------------------------------------------------------
    // Chart
    // -----------------------------------------------------------------------

    _drawChart() {
        const canvas = this.chartRef.el;
        if (canvas && this.state.daily_trend.length) {
            drawBarChart(canvas, this.state.daily_trend);
        }
    }

    // -----------------------------------------------------------------------
    // Refresh (called from template button)
    // -----------------------------------------------------------------------

    async refresh() {
        this.state.loading = true;
        await this._loadStats();
        this._drawChart();
    }

    // -----------------------------------------------------------------------
    // Helpers
    // -----------------------------------------------------------------------

    fmtNum(n) {
        if (!n) return "0";
        if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
        if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
        return String(n);
    }

    /** Percentage of total for a feature row. */
    featurePct(featureTokens) {
        const total = this.state.totals?.tokens_total || 1;
        return Math.round((featureTokens / total) * 100);
    }

    /** Bar-width percent for the top-users mini chart. */
    userBarPct(userTokens) {
        const max = this.state.top_users[0]?.tokens_total || 1;
        return Math.max(4, Math.round((userTokens / max) * 100));
    }

    /** Short label for a feature key. */
    featureIcon(key) {
        const icons = {
            explain: "fa-lightbulb-o",
            label: "fa-tag",
            bill_capture: "fa-file-text-o",
            receipt: "fa-camera",
            chat: "fa-comments",
        };
        return icons[key] || "fa-circle";
    }
}

registry.category("actions").add("accounting_ai.UsageDashboard", UsageDashboard);
