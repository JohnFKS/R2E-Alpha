"""本地 Web 仪表盘：标准库 http.server + 原生 JS，无前端构建与 CDN 依赖。"""

from __future__ import annotations

import copy
import html
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from ..account import AccountLedger, record_fill
from ..config import (
    CONFIG_SCHEMA, DEFAULT_CONFIG_PATH, PRESET_LABELS, apply_preset,
    default_config, llm_key_configured, load_config, save_config,
    set_value, validate_config,
)
from ..datasource import AStockDataSource
from ..orchestrator import DailyRunner, ResearchCollector
from ..storage import PITStore
from .config_page import CONFIG_PAGE
from .html_report import render_html

SHELL = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>R2E-Alpha 控制台</title>
<style>
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:1.5rem;background:#f8fafc;color:#1f2937}
header{display:flex;gap:.6rem;align-items:center;flex-wrap:wrap}
input,button,select{padding:.45rem .7rem;border:1px solid #d1d5db;border-radius:6px;font-size:.9rem}
button{background:#2563eb;color:white;border-color:#2563eb;cursor:pointer}
button.secondary{background:white;color:#2563eb}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:1rem;margin-top:1.2rem}
.card{background:white;border:1px solid #e5e7eb;border-radius:8px;padding:1rem;box-shadow:0 1px 2px #e5e7eb}
.card h3{margin:0 0 .6rem;font-size:1rem;color:#1d4ed8}
.badge{display:inline-block;padding:.15rem .45rem;border-radius:4px;font-size:.75rem;background:#eff6ff;color:#1d4ed8;margin-right:.3rem}
.warn{background:#fef2f2;color:#b91c1c} .ok{background:#ecfdf5;color:#047857}
table{width:100%;border-collapse:collapse;font-size:.85rem}th,td{border-bottom:1px solid #eee;padding:.35rem;text-align:left}
.note{color:#b91c1c;font-size:.82rem;margin-top:1.5rem}
pre{white-space:pre-wrap;font-size:.8rem;max-height:240px;overflow:auto}
canvas{max-width:100%;background:white} .form-row{display:flex;gap:.4rem;flex-wrap:wrap;margin-top:.6rem}
.form-row input{width:6.5rem} .form-row input.wide{width:9rem}
</style></head><body>
<header>
<h2>R2E-Alpha 投研控制台</h2>
<input id="date" value="{date}" placeholder="YYYY-MM-DD">
<input id="codes" value="{codes}" placeholder="600519,000001" size="28">
<input id="cash" value="1000000" size="12" title="无台账时的模拟资金">
<input id="accountPath" value="{account}" size="30" title="账户台账 JSON，可选">
<button onclick="load()">生成日报</button>
<a href="/config"><button class="secondary">配置中心</button></a>
<a href="/api/html?date={date}&codes={codes}" target="_blank">打开 HTML 版</a>
</header>
<div id="status">准备就绪</div>
<div class="grid">
<div class="card"><h3>策略信号卡</h3><div id="cards">—</div></div>
<div class="card"><h3>策略评分对比</h3><canvas id="scoreChart" width="620" height="230"></canvas></div>
<div class="card"><h3>条件单候选（人工复核后录入）</h3><div id="orders">—</div></div>
<div class="card"><h3>条件单台账状态</h3><div id="orderStatus">—</div></div>
<div class="card"><h3>账户台账与成交上报</h3><div id="account">—</div>
 <div class="form-row">
  <input id="fCode" placeholder="代码" class="wide"><input id="fDir" value="buy" list="dirs" class="wide">
  <datalist id="dirs"><option value="buy"><option value="sell"></datalist>
  <input id="fQty" placeholder="数量" type="number" step="100"><input id="fPrice" placeholder="成交价" type="number" step="0.01">
  <input id="fDate" placeholder="成交日" class="wide"><button onclick="postFill()">上报成交</button>
 </div><div id="fillResult"></div>
</div>
<div class="card"><h3>观察池</h3><div id="watchlist">—</div></div>
<div class="card"><h3>资金预警</h3><div id="alerts">—</div></div>
<div class="card"><h3>Agent 结论</h3><div id="agents">—</div></div>
<div class="card"><h3>新手引导</h3><div id="newcomer">—</div></div>
<div class="card"><h3>样本进度</h3><div id="samples">—</div></div>
<div class="card"><h3>30日复盘</h3><div id="review">—</div></div>
</div>
<p class="note">仅投研辅助，不构成投资建议；条件单须人工复核，资金流只做验证，风控拥有一票否决权。</p>
<script>
function esc(s){return String(s==null?'':s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'})[c]);}
function table(rows, cols){if(!rows.length)return '<p>—</p>';
 let h='<table><thead><tr>'+cols.map(c=>'<th>'+esc(c)+'</th>').join('')+'</tr></thead><tbody>';
 rows.forEach(r=>{h+='<tr>'+r.map(c=>'<td>'+esc(c)+'</td>').join('')+'</tr>';});
 return h+'</tbody></table>';}
function drawScores(cards){
 const cv=document.getElementById('scoreChart'); if(!cv||!cards.length)return;
 const ctx=cv.getContext('2d'), W=cv.width, H=cv.height, pad={l:32,r:10,t:20,b:52};
 const keys=['buffett_value','growth_momentum','institutional_flow','multi_factor'];
 const colors=['#2563eb','#16a34a','#f59e0b','#7c3aed'];
 ctx.clearRect(0,0,W,H);
 const group=(W-pad.l-pad.r)/cards.length, bw=Math.max(6,(group-10)/keys.length);
 ctx.font='11px sans-serif'; ctx.fillStyle='#6b7280'; ctx.fillText('综合研究得分（0-1）',pad.l,14);
 for(let g=0;g<cards.length;g++){
  const scores=cards[g].strategy_scores||{};
  keys.forEach((k,i)=>{
   const v=Number(scores[k]||0), h=v*(H-pad.t-pad.b);
   ctx.fillStyle=colors[i];
   ctx.fillRect(pad.l+g*group+i*bw,H-pad.b-h,bw-2,h);
  });
  ctx.save(); ctx.translate(pad.l+g*group+group/2,H-pad.b+12); ctx.rotate(-0.5);
  ctx.fillStyle='#374151'; ctx.fillText(String(cards[g].stock_code).slice(0,8),0,0); ctx.restore();
 }
 keys.forEach((k,i)=>{ctx.fillStyle=colors[i];ctx.fillRect(pad.l+i*110,H-8,10,10);
  ctx.fillStyle='#374151';ctx.fillText(k,pad.l+i*110+14,H);});
}
function renderAccount(a){
 const s=(a&&a.snapshot)||{}, pos=s.positions||{};
 document.getElementById('account').innerHTML=table([
  ['现金',Number(s.cash||0).toFixed(2)],['持仓市值',Number(s.market_value||0).toFixed(2)],
  ['总权益',Number(s.total_equity||0).toFixed(2)],['当前回撤',((s.drawdown||0)*100).toFixed(2)+'%'],
  ['持仓数',Object.keys(pos).length]
 ],['项目','数值'])+'<p style="font-size:.8rem">台账：'+esc((a&&a.account_json)||'未指定（使用模拟资金）')+'</p>';
}
function postFill(){
 const body={code:document.getElementById('fCode').value,direction:document.getElementById('fDir').value,
  quantity:Number(document.getElementById('fQty').value),price:Number(document.getElementById('fPrice').value),
  date:document.getElementById('fDate').value};
 document.getElementById('fillResult').textContent='上报中…';
 fetch('/api/fill',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
 .then(r=>r.json()).then(x=>{document.getElementById('fillResult').textContent=x.error?x.error:
  '已更新：'+x.code+' '+x.direction+' '+x.quantity+'股，条件单回填 '+x.order_status_updated+' 条';load();})
 .catch(e=>document.getElementById('fillResult').textContent='错误: '+e);
}
function load(){
 const d=document.getElementById('date').value, c=document.getElementById('codes').value;
 const cash=document.getElementById('cash').value;
 document.getElementById('status').textContent='正在生成，请稍候…';
 fetch('/api/report?date='+encodeURIComponent(d)+'&codes='+encodeURIComponent(c)+'&cash='+encodeURIComponent(cash))
 .then(r=>r.json()).then(data=>{
  if(data.error){document.getElementById('status').textContent=data.error;return;}
  document.getElementById('status').textContent='完成 '+data.trade_date;
  document.getElementById('cards').innerHTML=table(data.cards.map(x=>[x.stock_code,x.composite_score,x.confidence,x.status,(x.risk_reasons||[]).slice(0,2).join('; ')]),['标的','综合分','置信','状态','风控']);
  drawScores(data.cards||[]);
  document.getElementById('orders').innerHTML=table(data.orders.map(x=>[x.stock_code,x.trigger_price,x.quantity,x.stop_loss,x.take_profit,x.valid_date,x.confidence]),['标的','触发价','数量','止损','止盈','有效期','置信']);
  const hist=((data.account||{}).orders||[]).slice(0,20);
  document.getElementById('orderStatus').innerHTML=table(hist.map(x=>[x.trade_date,x.code,x.quantity,x.status]),['信号日','标的','数量','状态']);
  renderAccount(data.account);
  document.getElementById('watchlist').innerHTML=table(data.watchlist.map(x=>[x.stock_code,(x.reasons||[]).join('; ')]),['标的','原因']);
  document.getElementById('alerts').innerHTML=table(data.alerts.map(x=>[x.stock_code,x.alert_type,x.action]),['标的','类型','动作']);
  document.getElementById('agents').innerHTML='<pre>'+esc(JSON.stringify(data.agents,null,2))+'</pre>';
  const s=data.sample_stats||{};
  document.getElementById('samples').innerHTML=table([
    ['真实样本',s.real_samples||0],['回测样本',s.backtest_samples||0],
    ['可实盘',s.ready_for_live?'是':'否'],['还差',s.remaining_real_samples||0]
  ],['项目','数值']);
 }).catch(e=>document.getElementById('status').textContent='错误: '+e);
 fetch('/api/newcomer').then(r=>r.json()).then(n=>{
  document.getElementById('newcomer').innerHTML='<p><span class="badge">'+esc(n.stage)+'</span></p><p>'+esc(n.next_action)+'</p>';
 });
 fetch('/api/review?codes='+encodeURIComponent(c)+'&date='+encodeURIComponent(d)).then(r=>r.json()).then(rev=>{
  const rows=(rev.reports||[]).map(x=>[x.stock_code,x.trades,(x.win_rate*100).toFixed(1)+'%',x.payoff_ratio.toFixed(2),(x.cumulative_ret*100).toFixed(2)+'%']);
  document.getElementById('review').innerHTML=table(rows,['标的','交易','胜率','盈亏比','累计']);
 });
}
window.onload=load;
</script></body></html>"""


class DashboardState:
    def __init__(self, *, default_date: str = "2026-12-10",
                 default_codes: str = "600519,000001",
                 account_json: str | None = None,
                 store_path: str = ".cache/astockagent/pit.duckdb",
                 config_path: str | None = None):
        self.default_date = default_date
        self.default_codes = default_codes
        self.account_json = account_json
        self.store_path = store_path
        self.config_path = str(config_path or DEFAULT_CONFIG_PATH)
        self.config = load_config(self.config_path)
        self.cache: dict[tuple[Any, ...], Any] = {}
        self.lock = threading.Lock()

    def config_payload(self) -> dict[str, Any]:
        validation = validate_config(self.config)
        return {
            "config_path": self.config_path,
            "config": self.config,
            "schema": CONFIG_SCHEMA,
            "presets": PRESET_LABELS,
            "validation": {k: v for k, v in validation.items() if k != "normalized"},
            "api_key_configured": llm_key_configured(),
        }

    def apply_config(self, config: dict[str, Any]) -> dict[str, Any]:
        validation = validate_config(config)
        if not validation["ok"]:
            return {
                "ok": False, "config": self.config,
                "validation": {k: v for k, v in validation.items() if k != "normalized"},
            }
        normalized = validation["normalized"]
        save_config(normalized, self.config_path)
        with self.lock:
            self.config = normalized
            self.cache.clear()
        return {"ok": True, **self.config_payload()}

    def _account_fingerprint(self) -> tuple[Any, ...]:
        if not self.account_json:
            return ("none", "", 0)
        path = Path(self.account_json)
        if not path.exists():
            return ("missing", "", 0)
        stat = path.stat()
        return ("file", str(path), stat.st_mtime_ns)

    def _load_account(self, cash: float) -> AccountLedger:
        if self.account_json and Path(self.account_json).exists():
            return AccountLedger.from_json(self.account_json)
        return AccountLedger(cash=cash)

    def account_view(self, cash: float) -> dict[str, Any]:
        ledger = self._load_account(cash)
        store = PITStore(self.store_path)
        try:
            return {
                "account_json": self.account_json,
                "snapshot": ledger.snapshot(),
                "fills": ledger.fills[-20:],
                "orders": store.orders(),
            }
        finally:
            store.close()

    def build(self, date: str, codes: str, cash: float, fund_period: str = "2026-Q2"):
        key = (date, codes, fund_period, cash, self._account_fingerprint(),
               json.dumps(self.config, sort_keys=True, ensure_ascii=False))
        with self.lock:
            if key in self.cache:
                return self.cache[key]
        source = AStockDataSource(tdx=None)
        store = PITStore(self.store_path)
        rows = ResearchCollector(source, store).build_rows(
            [c.strip() for c in codes.split(",") if c.strip()],
            as_of=date, fund_period=fund_period,
        )
        bundle = DailyRunner(store=store, config=self.config).run(
            rows, date, self._load_account(cash),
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
        execution = state.config["execution"]
        date = params.get("date", [execution["default_date"]])[0]
        codes = params.get("codes", [execution["default_codes"]])[0]
        cash = float(params.get("cash", [execution["cash"]])[0])
        fund_period = params.get("fund_period", [execution["fund_period"]])[0]

        if parsed.path == "/":
            page = (SHELL.replace("{date}", html.escape(date))
                    .replace("{codes}", html.escape(codes))
                    .replace("{account}", html.escape(state.account_json or "")))
            self._send(page.encode("utf-8"), "text/html; charset=utf-8")
            return
        if parsed.path == "/config":
            self._send(CONFIG_PAGE.encode("utf-8"), "text/html; charset=utf-8")
            return
        if parsed.path == "/api/config":
            self._json(state.config_payload())
            return
        if parsed.path == "/api/health":
            self._json(AStockDataSource(tdx=None).health())
            return
        if parsed.path == "/api/newcomer":
            from ..guides import readiness  # noqa: PLC0415
            store = PITStore(state.store_path)
            try:
                result = readiness(store)
            finally:
                store.close()
            self._json(result)
            return
        if parsed.path == "/api/account":
            self._json(state.account_view(cash))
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
            stats_store = PITStore(state.store_path)
            try:
                sample_stats = stats_store.sample_overview(include_returns=True)
            finally:
                stats_store.close()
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
                "account": state.account_view(cash),
            })
            return
        self._json({"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        state: DashboardState = self.server.app_state  # type: ignore[attr-defined]
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("请求体必须是 JSON 对象")
        except (ValueError, json.JSONDecodeError) as exc:
            self._json({"error": f"{type(exc).__name__}: {exc}"})
            return

        if parsed.path in ("/api/config", "/api/config/validate"):
            try:
                if payload.get("preset"):
                    candidate = apply_preset(str(payload["preset"]), state.config)
                else:
                    candidate = copy.deepcopy(state.config)
                    for key, value in payload.items():
                        set_value(candidate, str(key), value)
                if parsed.path == "/api/config/validate":
                    result = validate_config(candidate)
                    self._json({k: v for k, v in result.items() if k != "normalized"})
                else:
                    self._json(state.apply_config(candidate))
            except ValueError as exc:
                self._json({"ok": False, "error": str(exc)})
            return
        if parsed.path == "/api/config/reset":
            self._json(state.apply_config(default_config()))
            return
        if parsed.path != "/api/fill":
            self._json({"error": "not found"})
            return
        try:
            if not state.account_json:
                raise ValueError("请先以 --account-json 指定台账文件")
            path = Path(state.account_json)
            if not path.exists():
                raise ValueError(f"台账不存在：{path}；请先执行 account init")
            ledger = AccountLedger.from_json(path)
            store = PITStore(state.store_path)
            try:
                result = record_fill(
                    ledger, code=str(payload["code"]),
                    direction=str(payload["direction"]),
                    quantity=int(payload["quantity"]), price=float(payload["price"]),
                    trade_date=str(payload["date"]),
                    industry=str(payload.get("industry", "未知")),
                    order_date=payload.get("order_date") or None,
                    store=store,
                )
            finally:
                store.close()
            ledger.to_json(path)
            with state.lock:
                state.cache.clear()
            self._json({"ok": True, **result})
        except (ValueError, KeyError, TypeError) as exc:
            self._json({"error": f"{type(exc).__name__}: {exc}"})


def serve(host: str = "127.0.0.1", port: int = 8765, *,
          default_date: str = "2026-12-10",
          default_codes: str = "600519,000001",
          account_json: str | None = None,
          store_path: str = ".cache/astockagent/pit.duckdb",
          config_path: str | None = None) -> None:
    server = ThreadingHTTPServer((host, port), _Handler)
    server.app_state = DashboardState(  # type: ignore[attr-defined]
        default_date=default_date, default_codes=default_codes,
        account_json=account_json, store_path=store_path,
        config_path=config_path)
    print(f"R2E-Alpha dashboard: http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


__all__ = ["DashboardState", "serve"]
