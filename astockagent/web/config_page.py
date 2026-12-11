"""配置中心页面：根据后端 schema 动态渲染，无前端框架与 CDN 依赖。"""

CONFIG_PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>R2E-Alpha 配置中心</title>
<style>
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:1.5rem;background:#f8fafc;color:#1f2937}
header{display:flex;gap:.7rem;align-items:center;flex-wrap:wrap}
button{padding:.5rem .9rem;border:1px solid #2563eb;border-radius:6px;background:#2563eb;color:white;cursor:pointer}
button.secondary{background:white;color:#2563eb}button.danger{background:white;color:#b91c1c;border-color:#b91c1c}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:1rem;margin-top:1.2rem}
.card{background:white;border:1px solid #e5e7eb;border-radius:8px;padding:1rem;box-shadow:0 1px 2px #e5e7eb}
.card h3{margin:0 0 .3rem;font-size:1rem;color:#1d4ed8}.desc{font-size:.8rem;color:#6b7280;margin-bottom:.8rem}
label{display:block;font-size:.82rem;margin:.55rem 0 .2rem}input{width:100%;box-sizing:border-box;padding:.4rem .55rem;border:1px solid #d1d5db;border-radius:5px;font-size:.88rem}
.sub{font-size:.85rem;color:#374151;margin:.9rem 0 .2rem;font-weight:600}
.sum{font-size:.8rem;padding:.15rem .45rem;border-radius:4px;background:#ecfdf5;color:#047857}
.sum.bad{background:#fef2f2;color:#b91c1c}
#issues{font-size:.85rem}#issues div{padding:.3rem .5rem;border-radius:5px;margin:.25rem 0}
.error{background:#fef2f2;color:#b91c1c}.warning{background:#fffbeb;color:#b45309}.ok{background:#ecfdf5;color:#047857}
.note{color:#b91c1c;font-size:.82rem;margin-top:1.5rem}#status{font-size:.85rem;color:#6b7280}
</style></head><body>
<header><h2>R2E-Alpha 配置中心</h2>
<a href="/"><button class="secondary">返回仪表盘</button></a>
<button id="save" onclick="save()">保存并应用</button>
<button class="secondary" onclick="validateOnly()">智能校验</button>
<button class="danger" onclick="reset()">恢复默认</button>
</header>
<div id="status">加载中…</div>
<div id="presets" style="margin-top:.8rem"></div>
<div class="grid" id="groups"></div>
<div class="card" style="margin-top:1rem"><h3>配置校验与智能提示</h3><div id="issues">—</div></div>
<p class="note">资金流只做验证证据，不能单独开仓；资金因子权重被限制在不高于 0.20。API Key 不写入配置文件，请通过环境变量 OPENAI_API_KEY 设置。</p>
<script>
let state={config:{},schema:[],validation:{issues:[]}};
function esc(s){return String(s==null?'':s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'})[c]);}
function getVal(key){let node=state.config;for(const p of key.split('.')){if(node==null)return '';node=node[p];}return node;}
function input(field){
 const key=field.key,type=field.type||'text',v=getVal(key);
 if(type==='status')return '<label>'+esc(field.label)+'</label><div class="sum '+(v?'':'bad')+'">'+esc(v)+'</div>';
 if(type==='text')return '<label>'+esc(field.label)+'</label><input data-key="'+key+'" data-type="text" value="'+esc(v)+'">';
 let attrs='data-key="'+key+'" data-type="'+type+'" type="number" step="'+(field.step||1)+'"';
 if(field.min!=null)attrs+=' min="'+field.min+'"';if(field.max!=null)attrs+=' max="'+field.max+'"';
 return '<label>'+esc(field.label)+'</label><input '+attrs+' value="'+esc(v)+'">';
}
function sumBadge(key,values){const sum=Object.values(values).reduce((a,b)=>a+Number(b||0),0);
 const ok=Math.abs(sum-1)<0.011;return '<span class="sum '+(ok?'':'bad')+'">合计 '+sum.toFixed(2)+(ok?'':'（建议 1.00）')+'</span>';}
function render(){
 state.config.llm=state.config.llm||{};
 state.config.llm.api_key_configured=!!state.api_key_configured;
 const host=document.getElementById('groups');host.innerHTML='';
 (state.schema||[]).forEach(group=>{
  const card=document.createElement('div');card.className='card';
  let html='<h3>'+esc(group.label)+'</h3><div class="desc">'+esc(group.description||'')+'</div>';
  if(group.key==='strategies'){
   (group.groups||[]).forEach(([id,label,fields])=>{
    html+='<div class="sub">'+esc(label)+' '+sumBadge(id,state.config.strategies[id]||{})+'</div>';
    fields.forEach(([key,label])=>{html+=input({key:'strategies.'+id+'.'+key,label,type:'ratio',step:0.01,min:0,max:1});});
   });
  }else{
   (group.fields||[]).forEach(f=>{html+=input(f);});
   if(group.key==='fusion')html+='<div style="margin-top:.8rem">'+sumBadge('fusion',state.config.fusion||{})+'</div>';
  }
  card.innerHTML=html;host.appendChild(card);
 });
 const presets=document.getElementById('presets');presets.innerHTML='';
 Object.entries(state.presets||{}).forEach(([name,label])=>{
  const b=document.createElement('button');b.className='secondary';b.textContent='模板：'+label;
  b.onclick=()=>applyPreset(name);presets.appendChild(b);
 });
 showIssues(state.validation);
}
function collect(){
 const values={};
 document.querySelectorAll('input[data-key]').forEach(el=>{
  const key=el.dataset.key,type=el.dataset.type;
  let value=el.value;
  if(type!=='text'){value=Number(value);if(!isFinite(value))value=0;}
  let node=values;const parts=key.split('.');
  parts.slice(0,-1).forEach(p=>{node[p]=node[p]||{};node=node[p];});node[parts[parts.length-1]]=value;
 });
 return values;
}
function showIssues(validation){
 const host=document.getElementById('issues'),items=(validation&&validation.issues)||[];
 if(!items.length){host.innerHTML='<div class="ok">未发现问题，配置符合资金验证与风控约束。</div>';return;}
 host.innerHTML=items.map(i=>'<div class="'+esc(i.level)+'">['+esc(i.level==='error'?'错误':'提示')+'] '+esc(i.path)+'：'+esc(i.message)+'</div>').join('');
}
function post(url,body){
 document.getElementById('status').textContent='处理中…';
 return fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})})
  .then(r=>r.json()).then(data=>{
   document.getElementById('status').textContent=data.ok===false?'保存失败，请查看校验提示':'配置已更新';
   if(data.config){state.config=data.config;state.api_key_configured=!!data.api_key_configured;state.validation=data.validation||state.validation;render();}
   else if(data.validation)showIssues(data.validation);
  }).catch(e=>document.getElementById('status').textContent='错误: '+e);
}
function save(){post('/api/config',collect());}
function validateOnly(){
 const values=collect();
 fetch('/api/config/validate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(values)})
  .then(r=>r.json()).then(d=>{showIssues(d);document.getElementById('status').textContent=d.ok?'校验通过':'存在错误项';});
}
function applyPreset(name){post('/api/config',{preset:name});}
function reset(){post('/api/config/reset');}
fetch('/api/config').then(r=>r.json()).then(d=>{
 state.config=d.config;state.schema=d.schema;state.validation=d.validation;state.presets=d.presets;state.api_key_configured=!!d.api_key_configured;render();
 document.getElementById('status').textContent=d.config_path||'配置已加载';
}).catch(e=>document.getElementById('status').textContent='加载失败: '+e);
</script></body></html>"""


__all__ = ["CONFIG_PAGE"]
