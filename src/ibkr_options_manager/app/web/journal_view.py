"""Read-only dashboard and per-trade views in the workbench's visual system."""

# ruff: noqa: E501
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

from starhtml import (
    H2,
    Circle,
    Defs,
    Details,
    Div,
    Form,
    Icon,
    Input,
    Line,
    LinearGradient,
    Option,
    P,
    Polyline,
    Rect,
    Script,
    Select,
    Span,
    Stop,
    Summary,
    Svg,
    SvgPath,
    Table,
    Tbody,
    Td,
    Text,
    Th,
    Thead,
    Title,
    Tr,
)

from ...journal import JournalRow, entry_insights, summarize
from ...journal_trends import MetricTrend, weekly_metric_trends
from .components.ui.button import Button
from .components.ui.input import Input as StarInput
from .components.ui.label import Label
from .components.ui.tooltip import Tooltip, TooltipContent, TooltipTrigger

D = Decimal


def percent(value: Decimal | None) -> str:
    return "—" if value is None else f"{value:+.1f}%"


def money(value: Decimal | None, currency: str = "USD") -> str:
    if value is None:
        return "—"
    symbol = "$" if currency == "USD" else currency + " "
    return f"{'-' if value < 0 else ''}{symbol}{abs(value):,.2f}"


def stamp(value: int | None, *, full: bool = False) -> str:
    if value is None:
        return "Unknown"
    return datetime.fromtimestamp(value, UTC).strftime(
        "%d %b %Y · %H:%M UTC" if full else "%d %b"
    )


def trade_label(row: JournalRow) -> str:
    c = row.contract
    expiry = datetime.strptime(c.expiry, "%Y%m%d").strftime("%d %b %y")
    return f"{c.trading_class} {c.strike.normalize():f} {'Call' if c.right == 'C' else 'Put'} · {expiry}"


def _form(
    path: str, action: str, label: str, *, value: str = "", cls: str = "", **attrs: Any
) -> Any:
    return Form(
        Input(type="hidden", name="action", value=action),
        Input(type="hidden", name="trade_id", value=value),
        Button(label, type="submit", cls=cls, **attrs),
        action=path + "action",
        method="post",
        cls="journal-navigation",
    )


def app_navigation(path: str, active: str) -> Any:
    return Div(
        _form(
            path,
            "show-dashboard",
            "Dashboard",
            cls="journal-nav-tab" + (" is-active" if active == "dashboard" else ""),
            aria_current="page" if active == "dashboard" else None,
        ),
        _form(
            path,
            "show-positions",
            "Positions",
            cls="journal-nav-tab" + (" is-active" if active == "positions" else ""),
            aria_current="page" if active == "positions" else None,
        ),
        cls="journal-app-navigation",
        role="navigation",
        aria_label="Main navigation",
    )


def position_tabs(path: str, active: str, row: JournalRow | None = None) -> Any:
    return Div(
        _form(
            path,
            "show-management",
            "Management",
            cls="journal-position-tab"
            + (" is-active" if active == "management" else ""),
            disabled=row is not None and row.status.startswith("Closed"),
        ),
        _form(
            path,
            "show-analysis",
            "Analysis",
            cls="journal-position-tab" + (" is-active" if active == "analysis" else ""),
        ),
        cls="journal-position-tabs",
        role="navigation",
        aria_label="Position views",
    )


def _metric_help(label: str, *content: Any) -> Any:
    return Tooltip(
        TooltipTrigger(
            Button(
                Icon("lucide:info", cls="size-3.5", aria_hidden="true"),
                type="button",
                variant="ghost",
                size="icon",
                cls="size-4",
                aria_label=f"About {label}",
            ),
            delay_duration=250,
        ),
        TooltipContent(*content, align="end", cls="journal-metric-help-content"),
    )


def _metric_sparkline(series: tuple[MetricTrend, ...]) -> Any:
    charts = []
    for trend in series:
        known = [value for value in trend.values if value is not None]
        if len(known) < 2:
            continue
        # Trim empty edges so short histories still read as a tile background.
        # Internal missing weeks retain their actual spacing and breaks.
        first = next(i for i, value in enumerate(trend.values) if value is not None)
        last = max(i for i, value in enumerate(trend.values) if value is not None)
        low, high = min(known), max(known)
        spread = high - low or max(abs(high) * D(".1"), D(1))
        segments: list[list[tuple[float, float]]] = []
        segment: list[tuple[float, float]] = []
        for index, value in enumerate(trend.values):
            if value is None:
                if len(segment) >= 2:
                    segments.append(segment)
                segment = []
                continue
            y = 38.0 if high == low else 68 - float((value - low) / spread) * 60
            segment.append(((index - first) * 220 / (last - first), y))
        if len(segment) >= 2:
            segments.append(segment)
        if not segments:
            continue
        charts.append(
            Div(
                Svg(
                    *(
                        SvgPath(
                            d="M "
                            + " L ".join(f"{x:.2f} {y:.2f}" for x, y in points)
                            + f" L {points[-1][0]:.2f} 76 L {points[0][0]:.2f} 76 Z",
                            cls="journal-spark-fill",
                        )
                        for points in segments
                    ),
                    *(
                        Polyline(
                            points=" ".join(f"{x:.2f},{y:.2f}" for x, y in points),
                            fill="none",
                            cls="journal-spark-line",
                        )
                        for points in segments
                    ),
                    viewBox="0 0 220 76",
                    preserveAspectRatio="none",
                    aria_hidden="true",
                    focusable="false",
                ),
                Span(trend.currency, cls="journal-spark-currency")
                if len(series) > 1
                else None,
                cls="journal-spark-lane",
            )
        )
    return (
        Div(*charts, cls="journal-metric-sparkline", aria_hidden="true")
        if charts
        else None
    )


def _metric(
    label: str,
    value: str,
    detail: str = "",
    *,
    tone: str = "",
    help_text: str = "",
    unavailable: bool = False,
    trend: tuple[MetricTrend, ...] = (),
) -> Any:
    return Div(
        _metric_sparkline(trend) if trend else None,
        Div(
            Span(label),
            _metric_help(label, help_text) if help_text else None,
            cls="journal-metric-label journal-metric-label-with-help"
            if help_text
            else "journal-metric-label",
        ),
        P(
            value,
            cls="journal-metric-placeholder"
            if unavailable
            else f"journal-metric-value {tone}",
        ),
        P(detail, cls="journal-caption") if detail else None,
        cls="journal-metric",
    )


def _tone(value: Decimal | None) -> str:
    return (
        "journal-positive"
        if value is not None and value > 0
        else "journal-negative"
        if value is not None and value < 0
        else ""
    )


def _equity_chart(
    rows: tuple[JournalRow, ...], *, currency: str, as_of: int
) -> Any:
    seconds_per_day = 86400
    today = as_of // seconds_per_day * seconds_per_day
    days = list(range(today - 29 * seconds_per_day, today + 1, seconds_per_day))
    daily: dict[int, Decimal] = {}
    for row in rows:
        if row.exit_at is None or row.realized_pnl is None:
            continue
        day = row.exit_at // seconds_per_day * seconds_per_day
        if days[0] <= day <= today:
            daily[day] = daily.get(day, D(0)) + row.realized_pnl
    values = []
    labels = []
    total = D(0)
    for day in days:
        pnl = daily.get(day, D(0))
        total += pnl
        values.append(total)
        labels.append(
            f"{stamp(day)} · Day P&L {money(pnl, currency)} · Cumulative P&L {money(total, currency)}"
        )
    low, high = min(D(0), *values), max(D(0), *values)
    spread = max(high - low, D(1))
    fractions = [(value - low) / spread for value in values]
    x_fractions = [D(day - days[0]) / (days[-1] - days[0]) for day in days]

    def y(fraction: Decimal) -> float:
        return float(208 - fraction * 176)

    points = " ".join(
        f"{12 + float(x) * 746:.1f},{y(f):.1f}"
        for x, f in zip(x_fractions, fractions, strict=True)
    )
    return Div(
        Svg(
            Title(
                "30-day cumulative gross realised P&L by UTC close date; excludes fees and FX"
            ),
            Text(
                f"{high:,.0f}",
                x=12,
                y=18,
                cls="journal-chart-label",
                data_chart_high=True,
            ),
            Text(
                f"{low:,.0f}",
                x=12,
                y=235,
                cls="journal-chart-label",
                data_chart_low=True,
            ),
            Line(
                x1=12,
                y1=y((D(0) - low) / spread),
                x2=758,
                y2=y((D(0) - low) / spread),
                cls="journal-zero-line",
                data_zero_fraction=str((D(0) - low) / spread),
            ),
            Polyline(points=points, fill="none", cls="journal-equity-line"),
            *(
                Circle(
                    cx=12 + float(x_fraction) * 746,
                    cy=y(fraction),
                    r=3.5,
                    tabindex="0" if i == 0 else "-1",
                    role="button",
                    aria_label=label,
                    aria_pressed="false",
                    data_equity_point=True,
                    data_has_trades=str(days[i] in daily).lower(),
                    data_x_fraction=str(x_fraction),
                    data_day=str(days[i]),
                    data_y_fraction=str(fraction),
                    data_point_label=label,
                    data_day_label=stamp(days[i]),
                    data_day_pnl=("+" if daily.get(days[i], D(0)) > 0 else "")
                    + money(daily.get(days[i], D(0)), currency),
                    data_day_tone=_tone(daily.get(days[i], D(0))),
                    data_total_pnl=("+" if values[i] > 0 else "")
                    + money(values[i], currency),
                    data_total_tone=_tone(values[i]),
                    cls="journal-equity-point",
                )
                for i, (fraction, label, x_fraction) in enumerate(
                    zip(fractions, labels, x_fractions, strict=True)
                )
            ),
            viewBox="0 0 770 240",
            preserveAspectRatio="none",
            role="group",
            aria_label=f"30-day cumulative gross realised P&L in {currency}, by UTC close date. Inspect points with the pointer or keyboard.",
            cls="journal-equity-chart",
        ),
        Div(
            Span(stamp(days[0])),
            Span("Date · UTC"),
            Span(stamp(days[-1])),
            cls="journal-chart-axis",
        ),
        Div(
            Div(
                P(cls="journal-tooltip-date", data_equity_date=True),
                Div(
                    Span("Day P&L"),
                    Span(data_equity_day_value=True),
                    Span("Cumulative P&L"),
                    Span(data_equity_total_value=True),
                    cls="journal-tooltip-values",
                ),
                data_equity_details=True,
            ),
            Button(
                "View trades",
                type="button",
                variant="link",
                size="sm",
                data_day_trades=True,
            ),
            cls="journal-chart-tooltip",
            role="group",
            aria_label="Daily P&L",
            aria_live="polite",
            hidden=True,
            data_equity_tooltip=True,
        ),
        cls="journal-interactive-equity",
        data_interactive_equity=True,
        data_currency=currency,
    )


def _equity_script() -> str:
    return """(() => {
      document.querySelectorAll('[data-clear-history-day]').forEach(button => {
        button.addEventListener('click', () => {
          const dashboard = button.closest('[data-journal-dashboard]');
          const rows = [...dashboard.querySelectorAll('[data-history-day]')];
          rows.forEach(row => { row.hidden = false; });
          dashboard.querySelector('[data-history-caption]').textContent = `${rows.length} trades · all saved dates`;
          dashboard.querySelector('[data-history-heading]').focus();
          button.hidden = true;
        });
      });
      document.querySelectorAll('[data-interactive-equity]').forEach(root => {
        const svg = root.querySelector('svg');
        const points = [...svg.querySelectorAll('[data-equity-point]')];
        const tooltip = root.querySelector('[data-equity-tooltip]');
        let selected = -1;
        const positionTooltip = () => {
          if (selected < 0 || tooltip.hidden) return;
          const box = root.getBoundingClientRect();
          const point = points[selected].getBoundingClientRect();
          const x = point.left + point.width / 2 - box.left;
          const y = point.top + point.height / 2 - box.top;
          const width = tooltip.offsetWidth;
          const height = tooltip.offsetHeight;
          tooltip.style.left = `${Math.max(0, Math.min(box.width - width, x - width / 2))}px`;
          tooltip.style.top = `${y >= height + 12 ? y - height - 12 : y + 12}px`;
        };
        const hide = () => {
          tooltip.hidden = true;
          points.forEach(point => {
            point.classList.remove('is-selected');
            point.setAttribute('aria-pressed', 'false');
          });
        };
        const select = index => {
          selected = index;
          points.forEach((point, i) => {
            point.classList.toggle('is-selected', i === index);
            point.setAttribute('aria-pressed', String(i === index));
            point.setAttribute('tabindex', i === index ? '0' : '-1');
          });
          const data = points[index].dataset;
          tooltip.querySelector('[data-equity-date]').textContent = data.dayLabel;
          const dayValue = tooltip.querySelector('[data-equity-day-value]');
          dayValue.textContent = data.dayPnl;
          dayValue.className = data.dayTone;
          const totalValue = tooltip.querySelector('[data-equity-total-value]');
          totalValue.textContent = data.totalPnl;
          totalValue.className = data.totalTone;
          tooltip.querySelector('[data-day-trades]').disabled = data.hasTrades !== 'true';
          tooltip.hidden = false;
          positionTooltip();
        };
        const render = () => {
          const width = svg.getBoundingClientRect().width;
          const height = svg.getBoundingClientRect().height;
          if (!width || !height) return;
          svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
          points.forEach(point => {
            point.setAttribute('cx', 12 + Number(point.dataset.xFraction) * (width - 24));
            point.setAttribute('cy', height - 32 - Number(point.dataset.yFraction) * (height - 64));
          });
          svg.querySelector('polyline').setAttribute('points', points.map(p => `${p.getAttribute('cx')},${p.getAttribute('cy')}`).join(' '));
          const zero = svg.querySelector('[data-zero-fraction]');
          const baseline = height - 32 - Number(zero.dataset.zeroFraction) * (height - 64);
          zero.setAttribute('x2', width - 12); zero.setAttribute('y1', baseline); zero.setAttribute('y2', baseline);
          svg.querySelector('[data-chart-low]').setAttribute('y', height - 5);
          positionTooltip();
        };
        points.forEach((point, index) => {
          point.addEventListener('pointerenter', () => select(index));
          point.addEventListener('focus', () => select(index));
          point.addEventListener('click', () => select(index));
          point.addEventListener('keydown', event => {
            let next = index;
            if (event.key === 'Escape') { event.preventDefault(); hide(); return; }
            if (event.key === 'ArrowRight') next = Math.min(points.length - 1, index + 1);
            else if (event.key === 'ArrowLeft') next = Math.max(0, index - 1);
            else if (event.key === 'Home') next = 0;
            else if (event.key === 'End') next = points.length - 1;
            else if (!['Enter', ' '].includes(event.key)) return;
            event.preventDefault(); points[next].focus(); select(next);
          });
        });
        svg.addEventListener('pointermove', event => {
          const box = svg.getBoundingClientRect();
          const fraction = (event.clientX - box.left - 12) / Math.max(1, box.width - 24);
          const nearest = points.reduce((best, point, i) =>
            Math.abs(Number(point.dataset.xFraction) - fraction) < Math.abs(Number(points[best].dataset.xFraction) - fraction) ? i : best, 0);
          select(nearest);
        });
        root.addEventListener('pointerleave', () => {
          if (!root.contains(document.activeElement)) hide();
        });
        root.addEventListener('focusout', event => {
          if (!root.contains(event.relatedTarget)) hide();
        });
        tooltip.addEventListener('keydown', event => {
          if (event.key === 'Escape') { points[selected].focus(); hide(); }
        });
        tooltip.querySelector('[data-day-trades]').addEventListener('click', () => {
          const dashboard = root.closest('[data-journal-dashboard]');
          const day = points[selected].dataset.day;
          const rows = [...dashboard.querySelectorAll('[data-history-day]')];
          let count = 0;
          rows.forEach(row => {
            row.hidden = row.dataset.historyDay !== day || row.dataset.historyCurrency !== root.dataset.currency;
            if (!row.hidden) count++;
          });
          dashboard.querySelector('[data-history-caption]').textContent = `${count} trades · ${points[selected].dataset.pointLabel.split(' · ')[0]} · ${root.dataset.currency} · UTC`;
          const clear = dashboard.querySelector('[data-clear-history-day]');
          clear.hidden = false;
          hide();
          clear.focus({preventScroll:true});
          clear.scrollIntoView({behavior:'instant', block:'center'});
        });
        document.addEventListener('pointerdown', event => {
          if (!root.contains(event.target)) hide();
        });
        const observer = new ResizeObserver(render); observer.observe(svg); render();
        window.addEventListener('pagehide', () => observer.disconnect(), {once:true});
      });
    })();"""


def insight_settings(stop: Decimal, target: Decimal) -> Any:
    return Div(
        Div(
            Label("Stop (%)", fr="journal-stop"),
            StarInput(
                type="number",
                name="journal_stop",
                id="journal-stop",
                value=str(stop),
                min="0.1",
                max="99.9",
                step="0.1",
                required=True,
            ),
        ),
        Div(
            Label("Target (%)", fr="journal-target"),
            StarInput(
                type="number",
                name="journal_target",
                id="journal-target",
                value=str(target),
                min="0.1",
                max="10000",
                step="0.1",
                required=True,
            ),
        ),
        P(
            "",
            cls="journal-caption journal-move-status",
            role="status",
            data_entry_filter_status=True,
        ),
        cls="journal-move-controls",
    )


def entry_timing_results(
    rows: tuple[JournalRow, ...], *, stop: Decimal, target: Decimal
) -> Any:
    insight = entry_insights(rows, stop=stop, target=target)
    target_text = f"+{target.normalize():f}%"
    stop_text = f"-{stop.normalize():f}%"
    level = next(r for r in insight.recovery if r.stop_percent == stop)
    stop_first = level.touched - level.ambiguous
    definite_giveback = insight.gave_back + insight.retained
    noun = "trade" if stop_first == 1 else "trades"
    return Div(
        P(
            Span(
                f"{insight.reached_target} of {insight.eligible}",
                cls="journal-move-count",
            ),
            f" {'trade' if insight.eligible == 1 else 'trades'} reached {target_text}.",
            cls="journal-move-primary",
        )
        if insight.eligible
        else P(
            "No trades with complete entry and price history yet.", cls="journal-muted"
        ),
        P(
            Span(f"{stop_first} {noun}", cls="journal-move-count"),
            f" fell {stop_text} first. ",
            Span(str(level.recovered), cls="journal-move-count"),
            f" of those later reached {target_text}.",
            cls="journal-move-secondary",
        )
        if stop_first
        else P(
            f"No clear observations of a {stop_text} drop before {target_text}.",
            cls="journal-muted journal-move-secondary",
        )
        if insight.eligible
        else None,
        Details(
            Summary("More detail"),
            P(
                f"Among {insight.dip_count} {'trade' if insight.dip_count == 1 else 'trades'} with clear ordering, the median drop before reaching {target_text} was {percent(insight.median_dip)}."
                if insight.median_dip is not None
                else "There is not enough clearly ordered price history to calculate a typical pre-target dip.",
            ),
            P(
                f"Of {definite_giveback} {'trade' if definite_giveback == 1 else 'trades'} with clear follow-up after {target_text}, {insight.gave_back} later returned to their entry price."
                if definite_giveback
                else f"No clear follow-up after {target_text} yet.",
            ),
            P(
                f"{level.ambiguous} {'trade' if level.ambiguous == 1 else 'trades'} first touched both selected levels in the same minute; their order is unknown."
            )
            if level.ambiguous
            else None,
            P(
                f"{insight.giveback_ambiguous + insight.followup_missing} {'trade' if insight.giveback_ambiguous + insight.followup_missing == 1 else 'trades'} lacked clear follow-up and are excluded from the return-to-entry count."
            )
            if insight.giveback_ambiguous + insight.followup_missing
            else None,
            P(
                f"{len(rows) - insight.eligible} trades excluded because entry or price history is incomplete."
            )
            if len(rows) > insight.eligible
            else None,
            cls="journal-move-details",
        )
        if insight.eligible
        else None,
        cls="journal-entry-results",
    )


def _insight_script(path: str, generation: int) -> str:
    return """(() => {
      const root = document.querySelector('[data-entry-timing]');
      if (!root) return;
      const stop = root.querySelector('[name=journal_stop]');
      const target = root.querySelector('[name=journal_target]');
      const status = root.querySelector('[data-entry-filter-status]');
      const results = root.querySelector('[data-entry-results]');
      let timer, controller, revision = 0;
      const update = () => {
        const current = ++revision;
        clearTimeout(timer); controller?.abort();
        if (!stop.checkValidity() || !target.checkValidity()) {
          status.textContent = 'Enter a stop above 0 and below 100%, and a positive target.';
          results.removeAttribute('aria-busy'); return;
        }
        status.textContent = 'Updating…'; results.setAttribute('aria-busy', 'true');
        timer = setTimeout(async () => {
          controller = new AbortController();
          try {
            const response = await fetch(ENDPOINT, {
              method:'POST', signal:controller.signal,
              body:new URLSearchParams({journal_stop:stop.value, journal_target:target.value,
                generation:String(GENERATION), revision:String(current)})
            });
            if (!response.ok) throw Error('Update failed');
            const html = await response.text();
            if (current !== revision) return;
            const expanded=results.querySelector('details')?.open;
            results.innerHTML = html;
            if(expanded)results.querySelector('details').open=true;
            status.textContent = '';
          } catch (error) {
            if (current === revision && error.name !== 'AbortError')
              status.textContent = 'Could not update. Change a value to retry.';
          } finally {
            if (current === revision) results.removeAttribute('aria-busy');
          }
        }, 180);
      };
      stop.addEventListener('input', update); target.addEventListener('input', update);
      window.addEventListener('pagehide', () => {clearTimeout(timer); controller?.abort();}, {once:true});
    })();""".replace("ENDPOINT", repr(path + "journal-insights")).replace(
        "GENERATION", str(generation)
    )


def dashboard(
    rows: tuple[JournalRow, ...],
    path: str,
    *,
    stop: Decimal,
    target: Decimal,
    generation: int,
    error: str = "",
    active_positions: Any = None,
) -> Any:
    as_of = int(datetime.now(UTC).timestamp())
    trends = weekly_metric_trends(rows, as_of=as_of)
    priced = tuple(
        row
        for row in rows
        if row.analysis
        and row.analysis.bars
        and row.coverage == "Observed minutes"
        and row.entry_price
    )
    dips = tuple(
        min(D(0), value)
        for row in priced
        if row.analysis and (value := row.return_at(row.analysis.low)) is not None
    )
    peaks = tuple(
        max(D(0), value)
        for row in priced
        if row.analysis and (value := row.return_at(row.analysis.high)) is not None
    )
    adverse = sum(dips, D(0)) / len(dips) if dips else None
    favorable = sum(peaks, D(0)) / len(peaks) if peaks else None
    rows = tuple(
        row
        for row in rows
        if row.trade is not None
        and row.trade.remaining == 0
        and row.exit_at is not None
        and row.realized_pnl is not None
    )
    currencies = sorted({r.contract.currency for r in rows}) or ["USD"]
    groups = {
        currency: tuple(r for r in rows if r.contract.currency == currency)
        for currency in currencies
    }
    summaries = {currency: summarize(group) for currency, group in groups.items()}
    wins = sum(s.wins for s in summaries.values())
    losses = sum(s.losses for s in summaries.values())
    flat = sum(s.flat for s in summaries.values())
    realized = " / ".join(
        money(s.realized, currency) for currency, s in summaries.items()
    )
    return Div(
        P(error, role="alert", cls="journal-warning") if error else None,
        Div(
            _metric(
                "Win rate",
                f"{D(wins) / (wins + losses) * 100:.0f}%" if wins + losses else "—",
                f"{wins} wins · {losses} losses · {flat} flat",
                trend=trends["win"],
            ),
            _metric(
                "Gross realised P&L",
                realized,
                "Closed trades · fees excluded"
                if len(currencies) == 1
                else "Separate totals by currency · no conversion",
                trend=trends["pnl"],
                tone=_tone(next(iter(summaries.values())).realized)
                if len(currencies) == 1
                else "",
            ),
            _metric(
                "Realised R:R",
                " / ".join(
                    (f"{currency} " if len(currencies) > 1 else "")
                    + (
                        f"1:{summary.reward_per_risk:.2f}".rstrip("0").rstrip(".")
                        if summary.reward_per_risk is not None
                        else "—"
                    )
                    for currency, summary in summaries.items()
                ),
                " / ".join(
                    f"Avg loss {money(summary.average_loss, currency)} · avg win {money(summary.average_win, currency)}"
                    for currency, summary in summaries.items()
                ),
                trend=trends["rr"],
            ),
            _metric(
                "Average biggest dip",
                percent(adverse),
                f"Based on {len(priced)} trades",
                trend=trends["dip"],
                tone="journal-negative",
            ),
            _metric(
                "Average peak gain",
                percent(favorable),
                "Includes prices after selling",
                trend=trends["peak"],
                tone="journal-positive",
            ),
            cls="journal-metrics journal-dashboard-metrics",
        ),
        Div(
            Div(
                Div(H2("Realised performance · Last 30 days"), cls="journal-section-heading"),
                *(
                    Div(
                        Span(currency, cls="journal-caption"),
                        _equity_chart(group, currency=currency, as_of=as_of),
                        cls="journal-equity-group",
                    )
                    for currency, group in groups.items()
                ),
                cls="journal-equity-section",
            ),
            Div(active_positions, id="position-inventory"),
            cls="journal-chart-layout",
        ),
        Div(
            H2("Closed trades", tabindex="-1", data_history_heading=True),
            Div(
                Span(
                    f"{len(rows)} trades · all saved dates",
                    cls="journal-caption",
                    data_history_caption=True,
                    role="status",
                ),
                Button(
                    "All dates",
                    type="button",
                    variant="outline",
                    size="sm",
                    hidden=True,
                    data_clear_history_day=True,
                ),
                cls="journal-history-controls",
            ),
            cls="journal-section-heading",
        ),
        _history_table(rows, path),
        Script(_equity_script()),
        cls="journal-dashboard",
        data_journal_dashboard=True,
    )


def _price_sequence(sequence: str) -> Any:
    content: tuple[Any, ...]
    if sequence in ("High before low", "Low before high"):
        high_first = sequence == "High before low"
        letters = ("H", "L") if high_first else ("L", "H")
        content = (
            Span(
                letters[0], cls="journal-positive" if high_first else "journal-negative"
            ),
            Icon(
                "lucide:move-down-right" if high_first else "lucide:move-up-right",
                cls="size-4",
            ),
            Span(
                letters[1], cls="journal-negative" if high_first else "journal-positive"
            ),
        )
    elif sequence == "Same minute · order unknown":
        content = (Icon("lucide:clock-3", cls="size-4"), Span("H / L"))
    else:
        content = (Icon("lucide:circle-help", cls="size-4"), Span("—"))
    return Span(
        Span(*content, cls="journal-price-sequence-content", aria_hidden="true"),
        cls="journal-price-sequence",
        role="img",
        aria_label=sequence,
        title=sequence,
    )


def _history_table(rows: tuple[JournalRow, ...], path: str) -> Any:
    if not rows:
        return Div(
            H2("No closed trades yet"),
            P(
                "Trades appear here after complete closing fills and a known result are recorded.",
                cls="journal-muted",
            ),
            cls="journal-empty",
        )
    return Div(
        Table(
            Thead(
                Tr(
                    *(
                        Th(label, scope="col")
                        for label in (
                            "Contract / entry",
                            "State",
                            "Actual P&L",
                            "Worst",
                            "Best",
                            "Price sequence",
                            "",
                        )
                    )
                )
            ),
            Tbody(
                *(
                    Tr(
                        Td(
                            Span(trade_label(row), cls="journal-contract"),
                            Span(
                                f"{stamp(row.entry_at)} · {row.quantity.normalize():f} contracts",
                                cls="journal-caption",
                            ),
                        ),
                        Td(row.status),
                        Td(
                            Span(
                                money(row.realized_pnl, row.contract.currency),
                                cls=_tone(row.realized_pnl),
                            ),
                            Span(percent(row.actual_return), cls="journal-caption"),
                        ),
                        Td(
                            percent(row.return_at(row.analysis.low))
                            if row.analysis
                            else "—",
                            cls=_tone(row.return_at(row.analysis.low))
                            if row.analysis
                            else "",
                        ),
                        Td(
                            percent(row.return_at(row.analysis.high))
                            if row.analysis
                            else "—",
                            cls=_tone(row.return_at(row.analysis.high))
                            if row.analysis
                            else "",
                        ),
                        Td(
                            _price_sequence(
                                row.analysis.sequence if row.analysis else "Unknown"
                            )
                        ),
                        Td(
                            _form(
                                path,
                                "open-trade",
                                "View",
                                value=row.row_id,
                                cls="journal-table-link",
                                aria_label=f"Analyse {trade_label(row)} entered {stamp(row.entry_at)}",
                            )
                        ),
                        data_history_day=str(row.exit_at // 86400 * 86400)
                        if row.exit_at is not None and row.realized_pnl is not None
                        else "",
                        data_history_currency=row.contract.currency,
                    )
                    for row in rows
                )
            ),
            cls="journal-history-table",
        ),
        cls="journal-table-scroll",
    )


def _price_chart(
    row: JournalRow | None, *, stop: Decimal | None = None, target: Decimal | None = None,
    include_script: bool = True,
) -> Any:
    if (
        row is None
        or row.analysis is None
        or not row.analysis.bars
        or row.entry_price is None
        or row.entry_price <= 0
    ):
        return Div(
            P(
                "No saved entry is available for this position yet."
                if row is None else "Price history is not available for this entry.",
                cls="journal-muted",
            ),
            Script(_price_chart_script()) if include_script else None,
            cls="journal-chart-empty",
        )
    bars = row.analysis.bars
    stop = stop if stop is not None else D(25)
    target = target if target is not None else D(20)
    prices = [b.low for b in bars] + [b.high for b in bars] + [row.entry_price]
    low, high = min(prices), max(prices)
    spread = max(high - low, D(".01"))
    duration = max(60, bars[-1].timestamp - bars[0].timestamp)
    currency = row.contract.currency

    def x(timestamp: int) -> float:
        return 12 + (timestamp - bars[0].timestamp) / duration * 746

    def y(value: Decimal) -> float:
        return float(208 - (value - low) / spread * 176)

    gradient_id = f"journal-price-tone-{uuid4().hex}"
    gradient_paint = f"url(#{gradient_id})"
    entry_y = y(row.entry_price)
    entry_offset = entry_y / 240
    segments = [[bars[0]]]
    for bar in bars[1:]:
        if bar.timestamp - segments[-1][-1].timestamp != 60:
            segments.append([])
        segments[-1].append(bar)
    ranges = []
    closes = []
    points: list[Any] = []
    for index, segment in enumerate(segments):
        upper = [(x(b.timestamp), y(b.high)) for b in segment]
        lower = [(x(b.timestamp), y(b.low)) for b in reversed(segment)]
        area = (
            "M " + " L ".join(f"{xx:.1f} {yy:.1f}" for xx, yy in upper + lower) + " Z"
        )
        ranges.append(
            SvgPath(d=area, fill=gradient_paint, cls="journal-price-range", data_price_range=index)
        )
        closes.append(
            Polyline(
                points=" ".join(
                    f"{x(b.timestamp):.1f},{y(b.close):.1f}" for b in segment
                ),
                fill="none",
                stroke=gradient_paint,
                cls="journal-price-line",
                data_price_segment=index,
            )
        )
        for bar in segment:
            label = (
                f"{stamp(bar.timestamp, full=True)} · Close bid {money(bar.close, currency)} "
                f"{currency} · Low {money(bar.low, currency)} · High {money(bar.high, currency)}"
            )
            points.append(
                Circle(
                    cx=x(bar.timestamp),
                    cy=y(bar.close),
                    r=2.5,
                    tabindex="0" if not points else "-1",
                    role="button",
                    aria_label=label,
                    aria_pressed="false",
                    data_price_point=True,
                    data_segment=index,
                    data_x_fraction=str(
                        D(bar.timestamp - bars[0].timestamp) / duration
                    ),
                    data_y_fraction=str((bar.close - low) / spread),
                    data_high_fraction=str((bar.high - low) / spread),
                    data_low_fraction=str((bar.low - low) / spread),
                    data_timestamp=bar.timestamp,
                    data_date_label=stamp(bar.timestamp, full=True),
                    data_close=money(bar.close, currency),
                    data_low=money(bar.low, currency),
                    data_high=money(bar.high, currency),
                    data_return=percent(row.return_at(bar.close)),
                    data_return_tone=_tone(row.return_at(bar.close)),
                    cls="journal-price-point",
                )
            )
    return Div(
        Svg(
            Title("Observed minute bid range and closes, including prices after exit"),
            Defs(
                LinearGradient(
                    Stop(offset=entry_offset, cls="journal-price-above"),
                    Stop(offset=entry_offset, cls="journal-price-below"),
                    id=gradient_id,
                    gradientUnits="userSpaceOnUse",
                    x1=0, x2=0, y1=0, y2=240,
                    data_breakeven_gradient=True,
                )
            ),
            Rect(
                x=0,
                y=0,
                width="100%",
                height="100%",
                fill="transparent",
                pointer_events="all",
            ),
            *ranges,
            Line(
                x1=12,
                x2=758,
                y1=entry_y,
                y2=entry_y,
                cls="journal-zero-line",
                data_entry_fraction=str((row.entry_price - low) / spread),
            ),
            *closes,
            Line(
                x1=x(row.exit_at),
                x2=x(row.exit_at),
                y1=25,
                y2=215,
                cls="journal-exit-line",
                data_exit_fraction=str(D(row.exit_at - bars[0].timestamp) / duration),
            )
            if row.exit_at is not None
            and any(b.timestamp <= row.exit_at < b.timestamp + 60 for b in bars)
            else None,
            *points,
            viewBox="0 0 770 240",
            preserveAspectRatio="none",
            role="group",
            aria_label=f"Bid price path after entry in {currency}. Inspect points with the pointer or keyboard.",
            cls="journal-price-chart",
        ),
        *(
            Div(
                Button(
                    Icon("lucide:equal", cls="size-3.5", aria_hidden="true"),
                    type="button",
                    variant="ghost",
                    size="icon",
                    cls="size-5",
                    aria_label=f"Move hypothetical {kind} price with Up and Down arrows",
                    data_scenario_grip=kind,
                ),
                Span(kind.capitalize()),
                Span(data_scenario_price=kind),
                Span(
                    Span("(-" if kind == "stop" else "(+"),
                    Input(
                        type="number",
                        inputmode="decimal",
                        value=str(value),
                        min="0.1",
                        max="99.9" if kind == "stop" else "10000",
                        step="0.1",
                        aria_label=f"Hypothetical {kind} percentage",
                        data_scenario_input=kind,
                    ),
                    Span("%)"),
                    cls="journal-scenario-percent",
                ),
                cls="journal-scenario-label",
                data_scenario_drag=kind,
            )
            for kind, value in (("stop", stop), ("target", target))
        ),
        Div(
            Span(stamp(bars[0].timestamp, full=True)),
            Span(stamp(bars[-1].timestamp, full=True)),
            cls="journal-chart-axis",
        ),
        Div(
            P("", data_price_context=True, cls="journal-tooltip-context", hidden=True),
            P(cls="journal-tooltip-date", data_price_date=True),
            Div(
                Span(f"Close bid · {currency}"),
                Span(data_price_close=True),
                Span("Low bid"),
                Span(data_price_low=True),
                Span("High bid"),
                Span(data_price_high=True),
                Span("From entry"),
                Span(data_price_return=True),
                cls="journal-tooltip-values",
            ),
            cls="journal-chart-tooltip",
            role="group",
            aria_label="Minute bid prices",
            aria_live="polite",
            hidden=True,
            data_price_tooltip=True,
        ),
        P(
            "",
            data_scenario_error=True,
            role="alert",
            hidden=True,
            cls="journal-scenario-error",
        ),
        Script(_price_chart_script()) if include_script else None,
        cls="journal-interactive-price",
        data_interactive_price=True,
        data_scenario_entry=str(row.entry_price),
        data_scenario_low=str(low),
        data_scenario_spread=str(spread),
        data_scenario_currency=currency,
        data_scenario_incomplete=row.coverage != "Observed minutes",
    )


def _price_chart_script() -> str:
    return (Path(__file__).parent / "static" / "journal-price-chart.js").read_text()


def _analysis_sidebar(row: JournalRow | None) -> Any:
    if row is None:
        return Div(
            H2("Trade summary", cls="px-4 py-4 text-sm font-semibold"),
            P("No saved trade statistics yet.", cls="journal-muted px-4"),
            cls="journal-analysis-sidebar",
            aria_label="Trade summary",
        )
    analysis = row.analysis
    c = row.contract.currency

    def outcome(
        label: str, price: Decimal | None, detail: str, *, help_text: str = ""
    ) -> Any:
        value = row.return_at(price)
        return _metric(
            label,
            percent(value),
            f"{money(row.pnl_at(price), c)} · {detail}",
            tone=_tone(value),
            unavailable=value is None,
            help_text=help_text,
        )

    return Div(
        H2("Trade summary", cls="px-4 py-4 text-sm font-semibold"),
        Div(
            Div(
                _metric(
                    "Average entry price",
                    money(row.entry_price, c),
                    f"Average observed bid {money(analysis.average if analysis else None, c)}",
                    unavailable=row.entry_price is None,
                    help_text="Quantity-weighted average of buy fills for this trade. See Trade fills for entry dates and times.",
                ),
                _metric(
                    "Realised gross P&L",
                    money(row.realized_pnl, c)
                    if row.realized_pnl is not None
                    else "Not yet available",
                    percent(row.actual_return) if row.realized_pnl is not None else "",
                    tone=_tone(row.realized_pnl),
                    unavailable=row.realized_pnl is None,
                    help_text="Calculated from matched opening and closing fills once the trade has fully closed and quantities agree. Excludes fees and FX.",
                ),
                cls="journal-analysis-stat-group",
            ),
            Div(
                outcome(
                    "Worst observed",
                    analysis.low if analysis else None,
                    money(analysis.low if analysis else None, c) + " bid",
                ),
                outcome(
                    "Best observed",
                    analysis.high if analysis else None,
                    money(analysis.high if analysis else None, c) + " bid",
                ),
                outcome(
                    "Hold-to-expiry estimate",
                    row.final_price,
                    f"{money(row.final_price, c)} bid",
                    help_text="Estimated gross P&L using the last observed bid from the final trading session. This is not an actual settlement result.",
                )
                if row.final_kind == "expiry_bid" and row.final_price is not None
                else _metric(
                    "Hold-to-expiry estimate",
                    "Unavailable",
                    unavailable=True,
                    help_text="A final-session bid was not captured. This estimate is unavailable. When available, it estimates gross P&L from the last observed bid, not an actual settlement result.",
                ),
                cls="journal-analysis-stat-group",
            ),
            cls="journal-analysis-statistics",
        ),
        cls="journal-analysis-sidebar",
        role="complementary",
        aria_label="Trade summary",
    )


def analysis_history_fragments(
    row: JournalRow | None, *, stop: Decimal, target: Decimal
) -> tuple[Any, Any]:
    return _price_chart(row, stop=stop, target=target, include_script=False), _analysis_sidebar(row)


def position_analysis(
    row: JournalRow | None,
    rows: tuple[JournalRow, ...],
    path: str,
    *,
    stop: Decimal,
    target: Decimal,
    position_header: Any,
    chart_url: str | None = None,
) -> tuple[Any, Any]:
    chart = Div(
        _price_chart(row, stop=stop, target=target),
        data_live_price_url=chart_url,
        data_live_price_version=str(hash(row)) if chart_url else None,
    )
    if row is None:
        center = Div(
            position_header,
            position_tabs(path, "analysis"),
            chart,
            cls="journal-analysis",
        )
        return center, _analysis_sidebar(None)
    related = tuple(r for r in rows if r.contract.con_id == row.contract.con_id)

    center = Div(
        position_header,
        position_tabs(path, "analysis", row),
        Form(
            Label("Entry / trade", fr="journal-entry"),
            Select(
                *(
                    Option(
                        f"{stamp(r.entry_at, full=True)} · {r.status}",
                        value=r.row_id,
                        selected=r.row_id == row.row_id,
                    )
                    for r in related
                ),
                name="trade_id",
                id="journal-entry",
            ),
            Input(type="hidden", name="action", value="open-trade"),
            Button("View trade", type="submit"),
            action=path + "action",
            method="post",
            cls="journal-entry-picker",
        )
        if len(related) > 1
        else None,
        Div(H2("Price path after entry"), cls="journal-section-heading"),
        chart,
        P(row.warning, cls="journal-warning") if row.warning else None,
        Div(H2("Trade fills"), _fill_table(row), cls="journal-fill-section"),
        cls="journal-analysis",
        data_position_analysis=True,
    )
    return center, _analysis_sidebar(row)


def _fill_table(row: JournalRow) -> Any:
    if row.trade is None:
        return P(
            "The holding was observed, but its entry fills could not be reconstructed.",
            cls="journal-muted",
        )
    return Table(
        Thead(
            Tr(
                *(
                    Th(label, scope="col")
                    for label in (
                        "Time (UTC)",
                        "Event",
                        "Quantity",
                        "Price",
                        "Execution",
                    )
                )
            )
        ),
        Tbody(
            *(
                Tr(
                    Td(stamp(f.timestamp, full=True)),
                    Td("Entry" if f.side == "BOT" else "Exit"),
                    Td(f"{f.quantity.normalize():f}"),
                    Td(money(f.price, row.contract.currency)),
                    Td(f.exec_id),
                )
                for f in row.trade.fills
            )
        ),
        cls="journal-fill-table",
    )
