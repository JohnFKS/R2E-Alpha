"""本地 Web 仪表盘：标准库 http.server + 原生 JS，无前端构建与 CDN 依赖。"""

from __future__ import annotations

import html
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from ..account import AccountLedger
from ..datasource import AStockDataSource
from ..orchestrator import DailyRunner, ResearchCollector
from ..storage import PITStore
from .html_report import render_html

SHELL = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>R2E-Alpha 控制台</title>
<style>
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:1.5rem;background:#f8fafc;color:#1f2937}
header{display:flex;gap:.6rem;align-items:center;flex-wrap:wrap}
input,button{padding:.45rem .7rem;border:1px solid #d1d5db;border-radius:6px;font-size:.9rem}
button{background:#2563eb;color:white;border-color:#2563eb;cursor:pointer}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem;margin-top:1.2rem}
.card{background:white;border:1px solid #e5e7eb;border-radius:8px;padding:1rem;box-shadow:0 1px 2px #e5e7eb}
.card h3{margin:0 0 .6rem;font-size:1rem;color:#1d4ed8}
.badge{display:inline-block;padding:.15rem .45rem;border-radius:4px;font-size:.75rem;background:#eff6ff;color:#1d4ed8;margin-right:.3rem}
.warn{background:#fef2f2;color:#b91c1c}
table{width:100%;border-collapse:collapse;font-size:.85rem}th,td{border-bottom:1px solid #eee;padding:.35rem;text-align:left}
.note{color:#b91c1c;font-size:.82rem;margin-top:1.5rem}
pre{white-space:pre-wrap;font-size:.8rem;max-height:260px;overflow:auto}
</style></head><body>
<header>
<h2>R2E-Alpha 投研控制台</h2>
<input id="date" value="{date}" placeholder="YYYY-MM-DD">
<input id="codes" value="{codes}" placeholder="600519,000001" size="28">
<input id="cash" value="1000000" size="12">
<button onclick="load()">生成日报</button>
<a href="/api/html?date={date}&codes={codes}" target="_blank">打开 HTML 版</a>
</header>
<div id="status">准备就绪</div>
<div class="grid">
<div class="card"><h3>策略信号卡</h3><div id="cards">—</div></div>
<div class="card"><h3>条件单候选</h3><div id="orders">—</div></div>
<div class="card"><h3>观察池</h3><div id="watchlist">—</div></div>
<div class="card"><h3>资金预警</h3><div id="alerts">—</div></div>
<div class="card"><h3>Agent 结论</h3><div id="agents">—</div></div>
<div class="card"><h3>新手引导</h3><div id="newcomer">—</div></div>
<div class="card"><h3>样本进度</h3><div id="samples">—</div></div>
<div class="card"><h3>30日复盘</h3><div id="review">—</div></div>
</div>
<p class="note">仅投研辅助，不构成投资建议；条件单须人工复核，资金流只做验证。</p>
<script>
function esc(s){{return String(s==null?'':s).replace(/[&<>]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;'}})[c]);}}
function table(rows, cols){{if(!rows.length)return '<p>—</p>';
 let h='<table><thead><tr>'+cols.map(c=>'<th>'+esc(c)+'</th>').join('')+'</tr></thead><tbody>';
 rows.forEach(r=>{{h+='<tr>'+r.map(c=>'<td>'+esc(c)+'</td>').join('')+'</tr>';}});
 return h+'</tbody></table>';}}
function load(){{
 const d=document.getElementById('date').value, c=document.getElementById('codes').value, cash=document.getElementById('cash').value;
 document.getElementById('status').textContent='正在生成，请稍候…';
 fetch('/api/report?date='+encodeURIComponent(d)+'&codes='+encodeURIComponent(c)+'&cash='+encodeURIComponent(cash))
 .then(r=>r.json()).then(data=>{{
  if(data.error){{document.getElementById('status').textContent=data.error;return;}}
  document.getElementById('status').textContent='完成 '+data.trade_date;
  document.getElementById('cards').innerHTML=table(data.cards.map(x=>[x.stock_code,x.composite_score,x.confidence,x.status]),['标的','综合分','置信','状态']);
  document.getElementById('orders').innerHTML=table(data.orders.map(x=>[x.stock_code,x.trigger_price,x.quantity,x.stop_loss,x.take_profit,x.valid_date]),['标的','触发价','数量','止损','止盈','有效期']);
  document.getElementById('watchlist').innerHTML=table(data.watchlist.map(x=>[x.stock_code,(x.reasons||[]).join('; ')]),['标的','原因']);
  document.getElementById('alerts').innerHTML=table(data.alerts.map(x=>[x.stock_code,x.alert_type,x.action]),['标的','类型','动作']);
  document.getElementById('agents').innerHTML='<pre>'+esc(JSON.stringify(data.agents,null,2))+'</pre>';
  const s=data.sample_stats||{{}};
  document.getElementById('samples').innerHTML=table([
    ['真实样本',s.real_samples||0],['回测样本',s.backtest_samples||0],
    ['可实盘',s.ready_for_live?'是':'否'],['还差',s.remaining_real_samples||0]
  ],['项目','数值']);
 }}).catch(e=>document.getElementById('status').textContent='错误: '+e);
 fetch('/api/newcomer').then(r=>r.json()).then(n=>{{
  document.getElementById('newcomer').innerHTML='<p><b>'+esc(n.stage)+'</b></p><p>'+esc(n.next_action)+'</p>';
 }});
 fetch('/api/review?codes='+encodeURIComponent(c)+'&date='+encodeURIComponent(d)).then(r=>r.json()).then(rev=>{{
  const rows=(rev.reports||[]).map(x=>[x.stock_code,x.trades,(x.win_rate*100).toFixed(1)+'%',x.payoff_ratio.toFixed(2),(x.cumulative_ret*100).toFixed(2)+'%']);
  document.getElementById('review').innerHTML=table(rows,['标的','交易','胜率','盈亏比','累计']);
 }});
}}
window.onload=load;
</script></body></html>"""


class DashboardState:
    def __init__(self, *, default_date: str = "2026-12-10",
                 default_codes: str = "600519,000001"):
        self.default_date = default_date
        self.default_codes = default_codes
        self.cache: dict[tuple[str, str, str], Any] = {}
        self.lock = threading.Lock()

    def build(self, date: str, codes: str, cash: float, fund_period: str = "2026-Q2"):
        key = (date, codes, fund_period)
        with self.lock:
            if key in self.cache:
                return self.cache[key]
        source = AStockDataSource(tdx=None)
        store = PITStore()
        rows = ResearchCollector(source, store).build_rows(
            [c.strip() for c in codes.split(",") if c.strip()],
            as_of=date, fund_period=fund_period,
        )
        bundle = DailyRunner(store=store).run(
            rows, date, AccountLedger(cash=cash),
            ctx={"next_trade_date": date},
        )
        with self.lock:
            self.cache[key] = bundle
        return bundle


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _send(self, payload: bytes, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, obj: Any) -> None:
        self._send(json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        state: DashboardState = self.server.app_state  # type: ignore[attr-defined]
        date = params.get("date", [state.default_date])[0]
        codes = params.get("codes", [state.default_codes])[0]
        cash = float(params.get("cash", ["1000000"])[0])
        fund_period = params.get("fund_period", ["2026-Q2"])[0]

        if parsed.path == "/":
            page = SHELL.format(date=html.escape(date), codes=html.escape(codes))
            self._send(page.encode("utf-8"), "text/html; charset=utf-8")
            return
        if parsed.path == "/api/health":
            self._json(AStockDataSource(tdx=None).health())
            return
        if parsed.path == "/api/newcomer":
            from ..guides import readiness  # noqa: PLC0415
            self._json(readiness(PITStore()))
            return
        if parsed.path == "/api/review":
            from ..backtest import review_last_30d  # noqa: PLC0415
            reports = [
                review_last_30d(AStockDataSource(tdx=None), item.strip(),
                                as_of=date).to_dict()
                for item in codes.split(",") if item.strip()
            ]
            self._json({"reports": reports})
            return
        if parsed.path in ("/api/report", "/api/html"):
            try:
                bundle = state.build(date, codes, cash, fund_period)
            except Exception as exc:  # noqa: BLE001
                self._json({"error": f"{type(exc).__name__}: {exc}"})
                return
            sample_stats = PITStore().sample_overview(include_returns=True)
            if parsed.path == "/api/html":
                self._send(render_html(bundle, sample_stats=sample_stats).encode("utf-8"),
                           "text/html; charset=utf-8")
                return
            agents = ({name: {"conclusion": out.get("conclusion"),
                              "confidence": out.get("confidence"),
                              "risk": out.get("risk")}
                       for name, out in bundle.agent_state.outputs.items()
                       if name != "signal_stats" and "conclusion" in out}
                      if bundle.agent_state else {})
            self._json({
                "trade_date": bundle.trade_date, "cards": bundle.signal_cards,
                "orders": [o.to_dict() for o in bundle.orders],
                "watchlist": bundle.watchlist, "alerts": bundle.alerts,
                "agents": agents, "sample_stats": sample_stats,
            })
            return
        self._json({"error": "not found"})


def serve(host: str = "127.0.0.1", port: int = 8765, *,
          default_date: str = "2026-12-10",
          default_codes: str = "600519,000001") -> None:
    server = ThreadingHTTPServer((host, port), _Handler)
    server.app_state = DashboardState(  # type: ignore[attr-defined]
        default_date=default_date, default_codes=default_codes)
    print(f"R2E-Alpha dashboard: http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


__all__ = ["DashboardState", "serve"]
