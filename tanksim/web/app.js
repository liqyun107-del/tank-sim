'use strict';
const $ = id => document.getElementById(id);
let config = null, activeConfig = null, model = null, state = null, presets = [], socket = null, retry = null, renderPending = false;
const colors = ['#2476c5', '#db873b', '#399b83', '#9970bb'];
const statusNames = {idle:'就绪', paused:'已暂停', running:'运行中', completed:'已完成', error:'运行错误'};
const fmt = (x,n=3) => Number.isFinite(x) ? x.toFixed(n) : '—';
function notice(text,error=false) { const el=$('notice'); el.textContent=text; el.classList.toggle('error',error); el.hidden=false; clearTimeout(notice.timer); notice.timer=setTimeout(()=>el.hidden=true,error?9000:4000); }
async function api(path,body) {
  const res=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!res.ok){let err;try{err=await res.json();}catch{err={detail:res.statusText};}throw new Error(typeof err.detail==='string'?err.detail:JSON.stringify(err.detail||err));}
  return res.json();
}
function guarded(fn){return async event=>{try{await fn(event);}catch(e){notice(e.message,true);}};}
function showConfig(c){
  config=structuredClone(c); $('config-editor').value=JSON.stringify(c,null,2);
  const fields={duration:c.duration,seed:c.seed,dt:c.dt,'fine-period':c.fine_period,'coarse-period':c.coarse_period,mapping:c.mapping,initial:typeof c.initial==='string'?c.initial:'custom',u1:c.inputs[0].bias??c.inputs[0].points?.[0]?.[1]??3,u2:c.inputs[1].bias??c.inputs[1].points?.[0]?.[1]??3,gamma1:c.params.gamma[0],gamma2:c.params.gamma[1],mismatch:100*(typeof c.source.mismatch.a==='number'?c.source.mismatch.a:0),'fine-noise':c.observation.fine_sigma[0],'coarse-noise':c.observation.coarse_sigma[0],'process-mode':c.process.mode,'process-noise':c.process.target_sigma[0],amplitude:c.inputs[0].amplitude??.2,hold:c.inputs[0].hold??c.inputs[0].period??5};
  for(const [id,val] of Object.entries(fields))$(id).value=val;
  $('source').checked=c.source.enabled;
  const shared=o=>Object.fromEntries(Object.entries(o).filter(([k])=>k!=='bias'));
  const sameShape=JSON.stringify(shared(c.inputs[0]))===JSON.stringify(shared(c.inputs[1]));
  $('excitation').value=sameShape&&['constant','prbs','sine'].includes(c.inputs[0].kind)?c.inputs[0].kind:'custom';
  inputMode();
  document.querySelectorAll('.sensor').forEach(el=>el.checked=c.observation.channels.includes(Number(el.value)));
  buildDiagrams();
}
function inputMode(){for(const id of ['u1','u2','amplitude','hold'])$(id).disabled=$('excitation').value==='custom';}
function panelConfig(){
  const c=structuredClone(config), n=id=>{const v=Number($(id).value);if(!Number.isFinite(v)||$(id).value==='')throw new Error('请填写有效数值：'+id);return v;};
  for(const [id,key] of Object.entries({duration:'duration',seed:'seed',dt:'dt','fine-period':'fine_period','coarse-period':'coarse_period'}))c[key]=n(id);
  c.mapping=$('mapping').value; if($('initial').value!=='custom')c.initial=$('initial').value;
  c.source.enabled=$('source').checked;if(n('mismatch')!==100*(typeof config.source.mismatch.a==='number'?config.source.mismatch.a:0))c.source.mismatch.a=n('mismatch')/100;
  c.params.gamma=[n('gamma1'),n('gamma2')];
  const kind=$('excitation').value;
  if(kind!=='custom')c.inputs=[1,2].map(i=>{const o={kind,bias:n('u'+i)};if(kind!=='constant')o.amplitude=n('amplitude');if(kind==='prbs')o.hold=n('hold');if(kind==='sine'){o.period=n('hold');o.phase=c.inputs[i-1].kind==='sine'?(c.inputs[i-1].phase??0):(i-1)*Math.PI/2;}return o;});
  c.observation.channels=[...document.querySelectorAll('.sensor:checked')].map(e=>Number(e.value));
  if(n('fine-noise')!==config.observation.fine_sigma[0])c.observation.fine_sigma=Array(4).fill(n('fine-noise'));if(n('coarse-noise')!==config.observation.coarse_sigma[0])c.observation.coarse_sigma=Array(2).fill(n('coarse-noise'));
  c.process.mode=$('process-mode').value;if(n('process-noise')!==config.process.target_sigma[0])c.process.target_sigma=Array(4).fill(n('process-noise'));
  return c;
}
async function reset(c){const s=await api('/api/reset',{config:c,run_id:state?.run_id});activeConfig=await api('/api/config');showConfig(activeConfig);await refreshModel();acceptState(s);notice('新实验已建立；随机流和数据已重置。');}
async function control(action,extra={}){if(!state)throw new Error('尚未连接本地服务');acceptState(await api('/api/control',{run_id:state.run_id,action,...extra}));}
async function refreshModel(){model=await api('/api/model');$('model-info').textContent=JSON.stringify(model,null,2);$('rank').innerHTML=(model.observability_rank??'—')+' <small>/ 4</small>';}
function tank(id,x,y,w,h,label,color){return `<g><rect class="tank-shell" x="${x}" y="${y}" width="${w}" height="${h}" rx="5"/><clipPath id="clip-${id}"><rect x="${x+2}" y="${y+2}" width="${w-4}" height="${h-4}" rx="4"/></clipPath><rect id="water-${id}" class="water" x="${x+2}" y="${y+h}" width="${w-4}" height="0" fill="${color}" clip-path="url(#clip-${id})"/><path d="M${x+w-12} ${y+20}h9 m-9 25h9 m-9 25h9 m-9 25h9" stroke="var(--pipe)"/><text id="label-${id}" class="tank-label" x="${x+10}" y="${y+20}">${label}</text><text id="value-${id}" class="tank-value" text-anchor="middle" x="${x+w/2}" y="${y+h/2+12}">—</text><circle id="sensor-${id}" class="sensor-badge" cx="${x+w-10}" cy="${y-8}" r="5"/></g>`;}
function buildDiagrams(){
  $('four-system').innerHTML=`<defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="5" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6" fill="var(--pipe)"/></marker></defs><rect x="131" y="26" width="147" height="323" rx="12" stroke="#2476c54a" fill="none" stroke-dasharray="5 5"/><rect x="382" y="26" width="147" height="323" rx="12" stroke="#db873b4a" fill="none" stroke-dasharray="5 5"/><text class="svg-caption" x="192" y="17">左列 L</text><text class="svg-caption" x="443" y="17">右列 R</text><path class="pipe flowing" d="M205 157V227" marker-end="url(#arrow)"/><path class="pipe flowing" d="M455 157V227" marker-end="url(#arrow)"/><path class="pipe" d="M205 342V365H290 M455 342V365H370" marker-end="url(#arrow)"/><path class="pipe flowing" id="pipe-p1" d="M55 386V288H145 M55 288V42H395"/><path class="pipe flowing" id="pipe-p2" d="M605 386V288H515 M605 288V204H315V42H265"/>${tank('h3',145,47,120,110,'上层 · h₃',colors[2])}${tank('h4',395,47,120,110,'上层 · h₄',colors[3])}${tank('h1',145,232,120,110,'下层 · h₁',colors[0])}${tank('h2',395,232,120,110,'下层 · h₂',colors[1])}<circle cx="55" cy="398" r="18" fill="var(--primary-light)" stroke="var(--primary)"/><path d="M48 408V388L65 398Z" fill="var(--primary)"/><circle cx="605" cy="398" r="18" fill="var(--primary-light)" stroke="var(--primary)"/><path d="M598 408V388L615 398Z" fill="var(--primary)"/><text id="pump1" class="tank-label" text-anchor="middle" x="55" y="438">泵 1</text><text id="pump2" class="tank-label" text-anchor="middle" x="605" y="438">泵 2</text><circle cx="55" cy="288" r="6" fill="var(--card)" stroke="var(--primary)"/><circle cx="605" cy="288" r="6" fill="var(--card)" stroke="var(--primary)"/><text id="gamma-label1" class="svg-caption" x="65" y="278"></text><text id="gamma-label2" class="svg-caption" x="530" y="278"></text><text class="svg-caption" x="279" y="390">底部排水 → 环境</text>`;
  $('two-system').innerHTML=`<text id="source-title" class="tank-label" x="180" y="65" text-anchor="middle">粗尺度液位</text>${tank('zL',40,110,120,160,'左列 · zL',colors[0])}${tank('zR',200,110,120,160,'右列 · zR',colors[1])}<text class="svg-caption" x="180" y="310" text-anchor="middle">独立源与目标投影保留各自轨迹</text>`;
  for(let i=1;i<=4;i++)$('sensor-h'+i).style.visibility=(state?.latest?.fine_installed?.[i-1]??activeConfig?.observation.channels.includes(i-1))?'visible':'hidden';
  updateView();
}
function updateView(){const mode=$('view').value;$('four-system').toggleAttribute('hidden',mode==='two');$('two-system').toggleAttribute('hidden',mode==='four');$('diagrams').classList.toggle('overlay',mode==='overlay');}
function fillTank(id,value,max,y,height){const f=Math.max(0,Math.min(1,value/max));$('water-'+id).setAttribute('y',y+height-height*f);$('water-'+id).setAttribute('height',height*f);$('value-'+id).textContent=fmt(value,2);}
function acceptState(s){if(!s||!s.run_id)return;const changed=state&&s.run_id!==state.run_id;state=s;if(changed){api('/api/config').then(c=>{activeConfig=c;showConfig(c);}).then(refreshModel).catch(e=>notice(e.message,true));}if(!renderPending){renderPending=true;requestAnimationFrame(()=>{renderPending=false;renderState();});}}
function renderState(){
  if(!state)return;const s=state,r=s.latest||{};
  $('status').textContent=statusNames[s.status]||s.status;$('status-dot').classList.toggle('running',s.status==='running');$('run-id').textContent='实验 '+s.run_id.slice(0,8);
  $('clock').innerHTML=fmt(s.t,2)+' <small>s</small>';$('records').textContent=Number(s.total_records||0).toLocaleString();$('speed').value=String(s.speed||1);
  const independent=(r.source_state||[]).length===2;$('domain').textContent=independent?'独立两水箱源域':'目标虚拟传感器';
  $('run').disabled=['running','completed','error'].includes(s.status);$('pause').disabled=s.status!=='running';$('step').disabled=['running','completed','error'].includes(s.status);$('batch').disabled=['running','completed','error'].includes(s.status);
  $('diagrams').classList.toggle('paused',s.status!=='running');
  const rowMapping=activeConfig?.mapping==='row_sum';const mappingNames={column_volume:'列体积等效液位',column_sum:'列液位求和',column_mean:'列液位平均',row_sum:'行液位求和（下层 / 上层）'};$('reference-label').textContent='物理列示意 · 当前投影：'+(mappingNames[activeConfig?.mapping]||'—')+' · 单位 cm';$('label-zL').textContent=rowMapping?'下层和 · z₁':'左列 · zL';$('label-zR').textContent=rowMapping?'上层和 · z₂':'右列 · zR';$('projection-label-left').textContent=rowMapping?'z₁ 下层和':'zL 目标';$('projection-label-right').textContent=rowMapping?'z₂ 上层和':'zR 目标';
  if(r.target_state&&activeConfig){r.target_state.forEach((v,i)=>fillTank('h'+(i+1),v,activeConfig.params.h_max[i],i<2?232:47,110));const z=independent?r.source_state:r.target_projection;const maxZ=model?.Pi?.map(row=>row.reduce((a,v,i)=>a+v*activeConfig.params.h_max[i],0))||[20,20];z.forEach((v,i)=>fillTank(i?'zR':'zL',v,maxZ[i],110,160));$('source-title').textContent=independent?'独立两水箱 · 源域':'目标状态 · 粗尺度投影';}
  if(r.u_target){$('pump1').textContent='泵 1 · '+fmt(r.u_target[0],2)+' V';$('pump2').textContent='泵 2 · '+fmt(r.u_target[1],2)+' V';$('pump-values').textContent='输入 '+r.u_target.map(v=>fmt(v,2)+' V').join(' / ');}
  if(r.target_gamma){$('gamma-label1').textContent='γ₁ = '+fmt(r.target_gamma[0],2);$('gamma-label2').textContent='γ₂ = '+fmt(r.target_gamma[1],2);}
  if(s.flow?.pump)s.flow.pump.forEach((q,i)=>$('pipe-p'+(i+1)).style.strokeWidth=String(Math.min(7,1+q/6)));
  if(s.error)notice(s.error,true);
  drawPlots();const d=s.tail||{};const t=d.t||[];const idx=t.map((_,i)=>i).slice(-5);$('data-preview').innerHTML=idx.map(i=>`<tr><td>${fmt(t[i],2)}</td>${[...(d.target_state?.[i]||[]),...(d.target_projection?.[i]||[])].map(v=>`<td>${fmt(v,3)}</td>`).join('')}</tr>`).join('');
}
function plot(id,series){
  const canvas=$(id),ctx=canvas.getContext('2d'),box=canvas.getBoundingClientRect(),ratio=Math.min(devicePixelRatio||1,2);if(!box.width)return;canvas.width=Math.round(box.width*ratio);canvas.height=Math.round(box.height*ratio);ctx.scale(ratio,ratio);
  const w=box.width,h=box.height,p={l:44,r:13,t:12,b:27},cs=getComputedStyle(document.body),muted=cs.getPropertyValue('--muted'),line=cs.getPropertyValue('--line');
  let points=series.flatMap(s=>s.values.map((v,i)=>[s.t[i],v])).filter(p=>Number.isFinite(p[0])&&Number.isFinite(p[1]));
  let xmin=points.length?Math.min(...points.map(p=>p[0])):0,xmax=points.length?Math.max(...points.map(p=>p[0])):1,ymin=points.length?Math.min(...points.map(p=>p[1])):0,ymax=points.length?Math.max(...points.map(p=>p[1])):1;
  if(xmax===xmin)xmax=xmin+1;let span=Math.max(ymax-ymin,.2);ymin-=span*.12;ymax+=span*.12;
  const x=t=>p.l+(t-xmin)/(xmax-xmin)*(w-p.l-p.r),y=v=>h-p.b-(v-ymin)/(ymax-ymin)*(h-p.t-p.b);
  ctx.font='10px -apple-system,sans-serif';ctx.lineWidth=1;
  for(let k=0;k<=4;k++){const yy=p.t+(h-p.t-p.b)*k/4;ctx.strokeStyle=line;ctx.beginPath();ctx.moveTo(p.l,yy);ctx.lineTo(w-p.r,yy);ctx.stroke();ctx.fillStyle=muted;ctx.textAlign='right';ctx.fillText((ymax-(ymax-ymin)*k/4).toFixed(2),p.l-7,yy+3);}
  for(let k=0;k<=4;k++){ctx.fillStyle=muted;ctx.textAlign='center';ctx.fillText((xmin+(xmax-xmin)*k/4).toFixed(1),p.l+(w-p.l-p.r)*k/4,h-7);}
  ctx.save();ctx.beginPath();ctx.rect(p.l,p.t,w-p.l-p.r,h-p.t-p.b);ctx.clip();
  for(const s of series){ctx.strokeStyle=s.color;ctx.fillStyle=s.color;ctx.lineWidth=1.7;ctx.setLineDash(s.dash?[4,4]:[]);if(s.dots){s.values.forEach((v,i)=>{if(Number.isFinite(v)){ctx.beginPath();ctx.arc(x(s.t[i]),y(v),2.4,0,2*Math.PI);ctx.fill();}});}else{ctx.beginPath();let started=false;s.values.forEach((v,i)=>{if(!Number.isFinite(v)){started=false;return;}if(started)ctx.lineTo(x(s.t[i]),y(v));else{ctx.moveTo(x(s.t[i]),y(v));started=true;}});ctx.stroke();}}
  ctx.restore();
}
function drawPlots(){if(!state?.tail)return;const d=state.tail,t=d.t||[],col=(key,i)=>(d[key]||[]).map(row=>row?.[i]??null);plot('fine-chart',colors.flatMap((color,i)=>[{t,values:col('target_state',i),color},{t,values:col('fine_observation',i),color,dots:true}]));plot('coarse-chart',colors.slice(0,2).flatMap((color,i)=>[{t,values:col('target_projection',i),color,dash:true},{t,values:col('source_state',i),color},{t,values:col('coarse_observation',i),color,dots:true}]));plot('input-chart',colors.slice(0,2).map((color,i)=>({t,values:col('u_target',i),color})));}
function connect(){
  if(socket){socket.onclose=null;socket.onerror=null;socket.onmessage=null;socket.close();}clearTimeout(retry);
  const ws=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/ws?window=${$('window').value}&limit=1000`);socket=ws;
  ws.onopen=()=>{if(ws!==socket)return;$('connection').textContent='本地服务已连接';$('connection').classList.remove('offline');};
  ws.onmessage=e=>{if(ws!==socket)return;try{acceptState(JSON.parse(e.data));}catch(err){notice('数据格式错误：'+err.message,true);}};
  ws.onerror=()=>ws.close();ws.onclose=()=>{if(ws!==socket)return;$('connection').textContent='连接中断 · 自动重连';$('connection').classList.add('offline');retry=setTimeout(connect,1500);};
}
function download(value,name,type='application/json'){const url=URL.createObjectURL(value instanceof Blob?value:new Blob([value],{type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
async function exportData(format){if(!state)throw new Error('尚无运行数据');const res=await fetch(`/api/export?format=${format}&run_id=${encodeURIComponent(state.run_id)}`);if(!res.ok){const e=await res.json();throw new Error(e.detail||'导出失败');}download(await res.blob(),`tanksim_${state.run_id.slice(0,8)}.${format==='csv'?'zip':format}`);notice('已导出一致性数据快照。');}
async function copyModel(language){if(!model)throw new Error('模型尚未读取');const fields={Pi:model.Pi,Lambda:model.Lambda,C_f:model.C_f,C_ref:model.C_ref,...model.target?.linear};let text=language==='numpy'?'import numpy as np\n':'% Tanksim reference-point local model\n';for(const [key,val] of Object.entries(fields)){if(!Array.isArray(val))continue;if(language==='numpy')text+=`${key} = np.array(${JSON.stringify(val)})\n`;else text+=`${key} = [${Array.isArray(val[0])?val.map(r=>r.join(' ')).join('; '):val.join('; ')}];\n`;}await navigator.clipboard.writeText(text);notice('已复制 '+(language==='numpy'?'NumPy':'MATLAB')+' 矩阵。');}
$('apply').onclick=guarded(()=>reset(panelConfig()));$('apply-json').onclick=guarded(()=>reset(JSON.parse($('config-editor').value)));
$('run').onclick=guarded(()=>control('run'));$('pause').onclick=guarded(()=>control('pause'));$('step').onclick=guarded(()=>control('step'));$('reset').onclick=guarded(()=>reset(activeConfig));$('speed').onchange=guarded(()=>control('speed',{speed:Number($('speed').value)}));$('batch').onclick=guarded(()=>control('batch',{steps:Number($('batch-count').value)}));
$('event').onclick=guarded(async()=>{if(!state)throw new Error('尚未连接');const result=await api('/api/event',{run_id:state.run_id,domain:'target',set:{gamma:[Number($('gamma1').value),Number($('gamma2').value)]}});notice('γ 修改已按仿真时钟记录，将于下一 tick 生效。');activeConfig=await api('/api/config');if(result.state)acceptState(result.state);});
$('window').onchange=()=>{connect();api('/api/state?window='+$('window').value+'&limit=1000').then(acceptState).catch(e=>notice(e.message,true));};$('view').onchange=updateView;$('excitation').onchange=inputMode;
$('theme').onclick=()=>{document.body.classList.toggle('dark');localStorage.setItem('tanksim-theme',document.body.classList.contains('dark')?'dark':'light');drawPlots();};if(localStorage.getItem('tanksim-theme')==='dark')document.body.classList.add('dark');
$('preset').onchange=guarded(async()=>{const p=presets.find(p=>p.id===$('preset').value);if(p){showConfig(p.config);$('preset-description').textContent=p.description||'';notice('预设已载入配置面板，点击“应用面板设置并重置”开始新实验。');}});
$('save-config').onclick=guarded(async()=>download(JSON.stringify(await api('/api/config'),null,2),'tanksim_config.json'));
$('load-config').onchange=guarded(async e=>{const f=e.target.files[0];if(f){$('config-editor').value=JSON.stringify(JSON.parse(await f.text()),null,2);notice('配置已载入高级编辑器，点击“应用 JSON 并重置”由服务解析。');}e.target.value='';});
$('copy-numpy').onclick=guarded(()=>copyModel('numpy'));$('copy-matlab').onclick=guarded(()=>copyModel('matlab'));$('refresh-model').onclick=guarded(refreshModel);document.querySelectorAll('[data-format]').forEach(el=>el.onclick=guarded(()=>exportData(el.dataset.format)));window.addEventListener('resize',()=>{if(!renderPending){renderPending=true;requestAnimationFrame(()=>{renderPending=false;drawPlots();});}});
(async()=>{try{const [c,p,s]=await Promise.all([api('/api/config'),api('/api/presets'),api('/api/state')]);presets=p.items;activeConfig=c;showConfig(c);$('preset').innerHTML='';for(const item of presets){const opt=document.createElement('option');opt.value=item.id;opt.textContent=item.name;$('preset').append(opt);}$('preset').value=c.preset;$('preset-description').textContent=presets.find(p=>p.id===c.preset)?.description||'';await refreshModel();acceptState(s);connect();}catch(e){notice('无法载入本地服务：'+e.message,true);$('connection').textContent='服务不可用';$('connection').classList.add('offline');}})();
