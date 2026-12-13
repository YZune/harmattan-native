"""Standalone bilingual report. Only numeric measurements and known field names are embedded."""
import json


def render(rows, summary, *, chinese, replay, threads=None):
    # Sparse intervals keyed by the verified thread lifetimes. Do not
    # connect across gaps or repeat a process total for each worker.
    history = []
    if threads:
        tasks = summary['threads']['tasks']
        indices = {r['uptime_ms']: i for i, r in enumerate(rows)}
        series = {(r['role'], r['pid'], r['tid'], r['born_us']): [] for r in tasks}
        for r in threads:
            index = indices[(r['start_us']+r['span_us'])//1000]
            series[r['role'], r['pid'], r['tid'], r['born_us']].append(
                (index, r['thread_cpu_pct'], r['process_cpu_pct'], r['queue_ms']))
        history = list(series.values())
    payload = json.dumps([rows, summary, bool(chinese), bool(replay), history],
                         separators=(',', ':'), allow_nan=False)
    return PAGE.replace('@@data@@', payload.replace('<', r'\u003c'))


PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Harmattan · OnePlus 6T</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#192d36;background:#f0f4f5;font:15px/1.5 system-ui,sans-serif;
font-variant-numeric:tabular-nums}main{margin:auto;max-width:1200px;padding:36px 4% 48px}
header,footer,.key,nav{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header{justify-content:space-between;color:#41616b;font-size:13px}strong{letter-spacing:.09em;color:#08766e}
h1{font-weight:650;font-size:clamp(26px,4vw,38px);letter-spacing:-.035em;margin:18px 0}
h2{font-weight:600;font-size:16px;margin:0}p{margin:6px 0;color:#48646b}
#summary,#plots{display:grid;gap:14px;grid-template-columns:repeat(2,minmax(0,1fr))}
#summary{grid-template-columns:repeat(4,minmax(0,1fr));gap:1px;overflow:hidden;border-radius:14px;background:#34535e}
#summary div{background:#123641;color:#c6e3e5;padding:17px 20px;font-size:13px}
b{font-weight:600}#summary b{font-size:clamp(21px,3vw,33px);display:block;color:white;line-height:1.5}
section{padding:18px 20px 11px;border:1px solid #d9e5e7;border-radius:14px;background:white}
svg{display:block;width:100%;cursor:crosshair;touch-action:pan-y;margin-top:10px}
text{font:12px system-ui;fill:#54717a}.key{margin-top:9px;gap:5px 14px;min-height:22px;font-size:13px}
.key span:before{content:"";display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--series);margin-right:5px}
.key b{margin-left:6px}nav{margin:14px 0;padding:11px 0;position:sticky;top:0;z-index:2;background:#f0f4f5f5}
input{flex:auto;min-width:100px;accent-color:#097e78}output{min-width:125px;color:#096861;font-weight:600}
select{padding:5px 9px;border-radius:6px;background:white;border:1px solid #b1c7cd;color:inherit;font:inherit}
table{width:100%;margin:16px 0;border-collapse:collapse;text-align:right;font-size:14px}
td,th{border-bottom:1px solid #d8e2e4;padding:6px 10px}th{color:#48646b;font-size:13px;font-weight:500}
td:first-child,th:first-child{text-align:left}
#actions,#threads{margin-top:16px}
#threads select,nav select{max-width:100%}
#threads p{font-size:13px}
#threads div{overflow-x:auto}
#threads td{white-space:nowrap}
#threads table{margin:9px 0}
#display{overflow:auto}
#display p{font-size:14px;line-height:1.6;color:#48646b}
#display td{white-space:nowrap}
#threads small{display:block;height:4px;border-radius:2px;background:#e8eff1;margin-top:5px;min-width:52px}
#threads i{display:block;background:#08766e;height:100%;border-radius:2px}
#actions button{background:#e6f4f0;color:#00675e;border:1px solid #b3dad2;border-radius:6px;
font:inherit;font-size:13px;padding:5px 10px;cursor:pointer}
#actions p{font-size:13px}
#actions table{margin:10px 0 4px}
#actions th{vertical-align:bottom}
#actions td:not(:first-child){white-space:nowrap}
#actions button[aria-pressed=true]{background:#096861;color:white}
footer{margin-top:20px;font-size:14px;gap:2px 16px;color:#48646b}
footer p{width:100%}a{color:#00675e}#note{font-size:13px}
@media(max-width:760px){#summary{grid-template-columns:1fr 1fr}#plots{grid-template-columns:1fr}
main{padding:18px 3% 32px}section,#summary div{padding:14px}nav{font-size:13px;gap:5px}header{gap:4px}
td,th{font-size:12px;padding:6px 3px}#summary b{font-size:20px}output{min-width:112px}}
</style></head>
<body><main>
<header><strong>HARMATTAN &nbsp; / &nbsp; ONEPLUS 6T</strong><span id="session"></span></header>
<h1></h1><div id="summary"></div>
<section hidden id="display"><h2></h2><p></p><table></table><p></p></section>
<section hidden id="threads"><header><h2></h2></header>
<p id="stage"></p><div><table></table></div><p id="scope"></p></section>
<section hidden id="actions"><header><h2></h2><button aria-pressed="false"></button></header>
<p></p><table></table></section>
<table id="screens"></table>
<nav><output></output><input type="range" min="0" step="1"><select></select></nav>
<div id="plots"></div>
<footer><p id="note"></p><p id="about"></p><a href="samples.csv">CSV</a><a href="summary.json">JSON</a></footer>
</main>
<script>
const [rows,stats,zh,replay,historyRows]=@@data@@;
const t=(en,cn)=>zh?cn:en, $=s=>document.querySelector(s);
const num=v=>v==null?'—':v.toLocaleString(zh?'zh-CN':'en-US',
  {maximumFractionDigits:Math.abs(v)<.01?6:Math.abs(v)<1?3:2});
const clock=ms=>Math.floor(ms/60000)+':'+String(Math.floor(ms/1000)%60).padStart(2,'0');
document.documentElement.lang=t('en','zh-CN');
$('h1').textContent=t('Hardware performance','硬件性能监测');
$('#session').textContent=(replay?t('Isolated replay','隔离回放'):t('Offline desktop','离线桌面'))+
  '   ·   '+clock(stats.span_ms)+'   ·   '+stats.samples+t(' samples',' 个样本');
const metrics=stats.metrics;
for (const [label,k,unit,stat] of [
 [t('Mean CPU','平均 CPU 负载'),'cpu_pct','%','mean'],
 [t('Mean GPU · bridge','平均 GPU 忙碌率 · 显示桥'),'bridge_gpu_pct','%','mean'],
 [t('Peak RAM used','内存占用峰值'),'used_mib','MiB','max'],
 [t('Mean battery flow','电池端平均净功率'),'battery_mw','mW','mean']]){
 const box=document.createElement('div'), v=metrics[k]?.[stat];
 box.append(label);
 const b=document.createElement('b');
 b.textContent=num(v)+(v==null?'':' '+unit);
 box.append(b);$('#summary').append(box);
}
const display=stats.presentation;
if(display?.queue){
 const q=display.queue, layers=display.composition, cards=stats.cards;
 $('#display').hidden=false;
 $('#display h2').textContent=t('Display pipeline','显示流水线');
 const counters=[t('Peak slots in use ','在用缓冲峰值 ')+q.all.peak+' / '+q.all.slots,
   t('Overlapping frames ','并行帧 ')+num(q.all.overlap)];
 if(layers)counters.push(t('GPU window composites ','GPU 窗口合成 ')+num(layers.frames),
   t('Reused layer pairs ','复用图层 ')+num(layers.reused),
   t('Volume fades ','音量淡出帧 ')+num(layers.fades));
 if(cards?.cached!=null)counters.push(t('Qt card hits ','Qt 卡片命中 ')+num(cards.cached),
    t('Filtered textures ','缩略图生成 ')+num(cards.filtered));
 if(cards?.delivered!=null)counters.push(t('GPU thumbnails delivered ','GPU 返回缩略图 ')+num(cards.delivered));
 if(cards?.gpu!=null)counters.push(t('GPU thumbnails used ','GPU 缩略图采用 ')+num(cards.gpu),
   t('Missed replies ','未及时取得缩略图 ')+num(cards.missed),
   t('Pixel mismatches ','像素不符 ')+num(cards.mismatch));
 if(cards?.shared_inputs!=null)counters.push(t('Qt source snapshots reused ','Qt 复用源图 ')+num(cards.shared_inputs));
 if(cards?.checked!=null)counters.push(t('Layouts verified ','后台核对布局 ')+num(cards.checked),
   t('Unavailable checks ','无法核对 ')+num(cards.unavailable),
   t('Original paints during checks ','核对时沿用原绘制 ')+num(cards.native));
 $('#display p').textContent=counters.join(' · ');
 const grid=$('#display table'), head=grid.createTHead().insertRow(), body=grid.createTBody();
 for(const title of [t('Interval','区间'),t('Live GPU frames','实时 GPU 帧'),
   t('Frame gap P95','帧间隔 P95'),t('Mean latency','平均耗时'),t('Latency P95','耗时 P95'),
   t('Writer waits','写屏线程等待'),t('Producer blocked','主线程阻塞')]){
   const cell=document.createElement('th');cell.textContent=title;head.append(cell);
 }
 const ms=v=>v==null?'—':num(v)+' ms', percentile=v=>v===100?'≥100 ms':ms(v);
 for(const [key,label] of [['lock',t('Lock drag','锁屏拖动')],['home',t('Home pan','桌面滑动')],
                           ['all',t('Session','整轮')]]){
   const r=q[key];if(!r)continue;
   const row=body.insertRow();
   for(const value of [label,num(r.live),percentile(display.motion?.[key]?.p95_ms),
     ms(r.live?r.mean_us/1000:null),percentile(r.live?r.p95_ms:null),ms(r.wait_us/1000),ms(r.block_us/1000)])
      row.insertCell().textContent=value;
 }
 $('#display p:last-child').textContent=t(
   'Latency runs from sampling to the completed framebuffer write for live GPU frames. Waits are totals and can overlap. Panel light and touch latency were not measured.',
   '实时 GPU 帧耗时从开始采样算到帧缓冲写完。两项等待均为区间累计值，可能重叠。未测面板发光时间或触摸延迟。');
}
const slider=$('input'), picker=$('nav select'), colors=['#00776e','#4d61bf','#ba5c1f','#a5427f'];
slider.max=rows.length-1;
slider.setAttribute('aria-label',t('Time','时间'));
picker.setAttribute('aria-label',t('CPU core','CPU 核心'));
for(let k=0;k<8;k++)picker.add(new Option('CPU '+k,k));
picker.value='4';
const view=[t('Starting','启动中'),t('Unlocked','已解锁'),t('Locked','锁屏'),t('Dim clock','待机时钟')];
const table=$('#screens'),heading=table.createTHead().insertRow();
for(const title of [t('UI state','界面状态'),t('Time','时长'),t('Avg CPU','平均 CPU')+' %',
  t('Mean bridge GPU','显示桥平均 GPU')+' %',t('Mean RAM','平均内存')+' MiB']){
  const header=document.createElement('th');header.textContent=title;
  heading.append(header);
}
const body=table.createTBody();
for(const [i,name] of ['unlocked','locked','dim_clock'].entries()){
  const s=stats.screens[name];if(!s)continue;
  const tr=body.insertRow();
  for(const label of [view[i+1],clock(s.span_ms),num(s.cpu_pct?.mean),num(s.bridge_gpu_pct?.mean),num(s.used_mib?.mean)])
    tr.insertCell().textContent=label;
}
table.hidden=!body.rows.length;
const labels={
  unlocked:'锁屏拖动',early:'桌面横滑 · 启动应用前',after_pan:'桌面横滑 · 三个后台应用',
  contacts:'打开通讯录',contact_resume:'恢复通讯录',grid:'打开图库',picture:'打开照片',
  next:'图库横滑翻页',guide:'打开指南',scrolled:'指南滚动',switcher:'进入任务切换器',
  switch_to_contacts:'切回通讯录',zero:'打开计算器',clock:'打开时钟',notes:'快速启动备忘',
  candidates:'输入拼音',calendar:'打开日历',fast_resume:'恢复计算器',from_event:'事件页打开图库',
  music:'打开音乐',playing:'开始播放',advanced:'持续播放',paused:'暂停播放',menu_playing:'菜单恢复播放'
};
const taskPicker=document.createElement('select');
if(stats.threads){
 const panel=$('#threads'), select=document.createElement('select'), table=$('#threads table'), threads=stats.threads;
 $('#threads header').append(select);
 if(historyRows.length){
  taskPicker.setAttribute('aria-label',t('Chart thread','曲线显示的线程'));
  threads.tasks.forEach((r,i)=>{
   const name=r.role+' · '+(r.pid===r.tid?t('main ','主线程 '):'TID ')+r.tid;
   taskPicker.add(new Option(name,i));
   if(r.role==='home' && r.pid===r.tid)taskPicker.value=i;
  });
  $('nav').append(taskPicker);
  taskPicker.onchange=charts;
 }
 panel.hidden=false;
 $('#threads h2').textContent=t('CPU by thread','线程 CPU 与调度等待');
 select.setAttribute('aria-label',t('Measurement window','统计区间'));
 select.add(new Option(t('All threads · periodic samples','全部线程 · 逐秒统计'),-1));
 const windows=stats.action_threads?stats.workloads:[];
 windows.forEach((r,i)=>{
  const part=r.point==='end'?t('full','全程'):t('initial','首段');
  select.add(new Option(t(r.label,labels[r.label])+' · '+part,i));
  if(['after_pan','early'].includes(r.label))select.value=i;
 });
 function drawThreads(){
  const w=windows[Number(select.value)];
  table.replaceChildren();
  const head=table.createTHead().insertRow(), body=table.createTBody();
  const fields=w?[t('Process','进程'),t('Process %','进程 %'),t('Main %','主线程 %'),t('Run','运行'),
    t('Queued','排队'),t('Other','其余')]:[t('Role','角色'),'PID / TID',t('Time (s)','覆盖秒数'),
    t('Mean %','平均 %'),t('Peak %','最高 %'),t('Queued','排队')];
  for(const f of fields){const cell=document.createElement('th');cell.textContent=f;head.append(cell)}
  const list=w?stats.action_threads.filter(r=>r.start_us===w.start_us && r.span_us===w.span_us):threads.tasks;
  for(const r of list){
   const tr=body.insertRow();
   const columns=w?[r.role,num(r.process_cpu_pct),num(r.thread_cpu_pct),num(r.run_ms),num(r.queue_ms),num(r.other_ms)]:
    [r.role+(r.pid===r.tid?t(' · main',' · 主') : ''),r.pid+' / '+r.tid,num(r.observed_ms/1000),
      num(r.mean_pct),num(r.peak_pct),num(r.queue_ms)];
   for(const v of columns)tr.insertCell().textContent=v;
   const bar=document.createElement('small'),fill=document.createElement('i');
   fill.style.width=(w?r.thread_cpu_pct:r.mean_pct)+'%';
   bar.append(fill);tr.cells[w?2:3].append(bar);
  }
  $('#stage').textContent=w?[
   num(w.span_us/1000)+' ms',t('X11 reads ','X11 取图 ')+num(w.x_read_us/1000)+' ms',
   ...(w.producer_block_us==null?[]:[t('Producer blocked ','主线程等待帧槽 ')+num(w.producer_block_us/1000)+' ms']),
   (w.producer_block_us==null?t('Fence waits ','GPU 栅栏等待 '):t('Writer fence waits ','写屏线程栅栏等待 '))+num(w.gpu_wait_us/1000)+' ms',
   t('Framebuffer writes ','帧缓冲写入 ')+num(w.write_us/1000)+' ms'
  ].join(' · '):t('Intervals omitted after a counter anomaly ','计数异常跳过区间 ')+threads.invalid_intervals+
    t(' · Samples at the thread limit or with incomplete enumeration ',' · 达到上限或枚举不全的样本 ')+threads.truncated_samples;
  $('#scope').textContent=t(
    'One CPU is 100%. A process includes its workers. Times are in ms. Queue time measures runnable delays. Other time includes sleep and input waits. Call durations overlap thread times.',
    '一个核心为 100%。进程包含工作线程。运行、排队和其余时间以毫秒计。排队表示可运行但未获得 CPU，其余包含休眠、等待输入等。调用耗时与线程时间重叠。');
 }
 select.onchange=drawThreads;drawThreads();
 for(const [file,caption] of [['threads',t('Threads CSV','逐线程 CSV')],['action_threads',t('Action threads CSV','分操作线程 CSV')]]){
  if(file==='action_threads' && !windows.length)continue;
  const link=document.createElement('a');link.href=file+'.csv';link.textContent=caption;$('footer').append(link);
 }
}
if(stats.workloads){
 const panel=$('#actions'), button=$('#actions button'), table=$('#actions table');
 panel.hidden=false;
 $('#actions h2').textContent=t('Replay actions','回放操作负载');
 button.textContent=t('First second','看首秒');
 $('#actions p').textContent=t(
  'From input until the next screenshot, including waits. Drags use the full contact. Playback is measured between two images. The first-second view uses actual elapsed times. GPU covers xbridge only. Charts below include capture overhead.',
  '从输入到下一次截图前，包含等待。锁屏和桌面拖动取全程，持续播放取两张图之间的时间。首秒按实际时长统计，拖动仍取全程。GPU 仅计显示桥。下方整轮图表包含截图开销。');
 const head=table.createTHead().insertRow(), body=table.createTBody();
 for(const s of [t('Action','操作'),t('Time (s)','秒'),'CPU %',t('Bridge GPU','显示桥 GPU')+' %',t('End MiB','结束时 MiB')]){
   const cell=document.createElement('th');cell.textContent=s;head.append(cell);
 }
 function actions(short){
  body.replaceChildren();
  button.setAttribute('aria-pressed',String(short));
  for(const row of stats.workloads.filter(r=>r.point==='end')){
   const r=(short && stats.workloads.find(v=>v.label===row.label && v.point==='first')) || row;
   const tr=body.insertRow();
   for(const value of [t(r.label,labels[r.label]),(r.span_us/1e6).toFixed(3),num(r.cpu_pct),num(r.bridge_gpu_pct),num(r.end_mib)])
    tr.insertCell().textContent=value;
  }
 }
 actions(false);
 button.onclick=()=>actions(button.getAttribute('aria-pressed')!=='true');
 const link=document.createElement('a');
 link.href='workloads.csv';link.textContent=t('Actions CSV','操作负载 CSV');$('footer').append(link);
}
const first=rows[0].uptime_ms,span=stats.span_ms;
const x=r=>54+434*(r.uptime_ms-first)/span, time=i=>clock(rows[i].uptime_ms-first);
let pointers=[];
function plot(title,unit,series,zero=true) {
 const box=document.createElement('section'), key=document.createElement('div');
 const keys=Object.keys(series);
 const vs=rows.flatMap(r=>keys.map(k=>r[k])).filter(v=>v!=null);
 let lo=vs.length?Math.min(...vs):0,hi=vs.length?Math.max(...vs):1;
 if(zero){lo=Math.min(lo,0);hi=Math.max(hi,0)}
 if(hi===lo){hi+=1;if(!zero)lo-=1}
 const y=v=>120-106*(v-lo)/(hi-lo);
 const curves=keys.map((k,i)=>{
   let open=false,d='';
   for(const row of rows){
     if(row[k]==null){open=false;continue}
     d+=(open?'L':'M')+x(row).toFixed(2)+' '+y(row[k]).toFixed(2)+' ';
     open=true;
   }
   return '<path stroke="'+colors[i]+'" d="'+d+'" stroke-width="1.8" fill="none" stroke-linejoin="round"/>';
 });
 const labels=[hi,(hi+lo)/2,lo].map(v=>'<path stroke="#dce6e8" d="M54 '+y(v)+' h434"/>'+
   '<text x="48" y="'+(y(v)+4)+'" text-anchor="end">'+num(Number(v.toPrecision(4)))+'</text>');
 box.innerHTML='<h2>'+title+' · '+unit+'</h2>';
 key.className='key';
 key.innerHTML=keys.map((k,i)=>'<span style="--series:'+colors[i]+'">'+series[k]+'<b></b></span>').join('');
 box.append(key);
 const graph=document.createElement('div');
 graph.innerHTML='<svg viewBox="0 0 500 149" role="img" aria-label="'+title+'">'+labels.join('')+curves.join('')+
   '<text x="54" y="142">0:00</text><text text-anchor="end" x="488" y="142">'+clock(span)+'</text>'+
   (vs.length?'':'<text x="250" y="62" text-anchor="middle">'+t('Unavailable','无数据')+'</text>')+
   '<line stroke="#54717a" stroke-dasharray="4 3" y1="8" y2="121"/></svg>';
 const cursor=graph.querySelector('line'), vals=key.querySelectorAll('b');
 pointers.push(r=>{
   cursor.setAttribute('x1',x(r));cursor.setAttribute('x2',x(r));
   keys.forEach((k,i)=>vals[i].textContent=num(r[k]));
 });
 function choose(e) {
   const rect=graph.getBoundingClientRect();
   const target=(500*(e.clientX-rect.left)/rect.width-54)/434*span+first;
   let i=0;
   while(i<rows.length-1 && target>(rows[i].uptime_ms+rows[i+1].uptime_ms)/2)i++;
   slider.value=i;inspect();
 }
 graph.onpointermove=choose;graph.onpointerdown=choose;
 box.append(graph);$('#plots').append(box);
}
function inspect(){
 const i=Number(slider.value);
 $('output').textContent=time(i)+' · '+view[rows[i].screen+1];
 pointers.forEach(draw=>draw(rows[i]));
}
function charts(){
 $('#plots').replaceChildren();pointers=[];
 const core='cpu'+picker.value,name='CPU '+picker.value;
 if(historyRows.length){
  const n=Number(taskPicker.value), task=stats.threads.tasks[n];
  for(const r of rows)r.thread=r.process=r.queue=null;
  for(const [index,cpu,proc,q] of historyRows[n]){
   const r=rows[index];r.thread=cpu;r.process=proc;r.queue=q;
  }
  const series={thread:t('Thread','线程')};
  if(task.pid===task.tid)series.process=t('Process total','进程合计');
  plot(taskPicker.selectedOptions[0].text,'%',series);
  plot(t('Time queued for CPU','排队等待 CPU'),'ms',{queue:task.role+' / '+task.tid});
 }
 plot(t('CPU load','处理器负载'),'%',{cpu_pct:t('Overall','全部核心'),[core+'_pct']:name});
 plot(t('GPU busy time · display bridge','GPU 忙碌率 · 显示桥'),'%',{bridge_gpu_pct:'xbridge'});
 plot(t('Reported clocks','驱动报告频率'),'MHz',{[core+'_mhz']:name,gpu_mhz:'Adreno 630'});
 plot(t('Resident memory','进程常驻内存'),'MiB',{home_rss_mib:'Home',xvfb_rss_mib:'Xvfb',bridge_rss_mib:'xbridge',sysuid_rss_mib:'sysuid'});
 plot(t('RAM used','整机内存占用'),'MiB',{used_mib:'MemTotal − MemAvailable'},false);
 plot(t('Battery temperature','电池温度'),'°C',{battery_c:'BQ27411'},false);
 plot(t('Net battery power','电池端净功率'),'mW',{battery_mw:'BQ27411'});
 plot(t('Battery current','电池电流'),'mA',{current_ma:'BQ27411'});
 inspect();
}
slider.value=rows.length-1;slider.oninput=inspect;picker.onchange=charts;charts();
$('#note').textContent=t('Slide or point at a chart to compare readings. Gaps indicate missing data. ',
 '拖动时间条或在图中移动指针可同步查看各项读数。曲线断开表示没有有效读数。')+
 t('Longest sample interval ','最长采样间隔 ')+num(stats.longest_interval_ms)+' ms · '+
 t('Gauge readings ','电量计采样 ')+stats.battery_samples;
$('#about').textContent=t(
 'State averages exclude transition intervals. GPU time covers only the display bridge. RSS may count shared pages more than once. Battery flow uses voltage × signed current. USB power prevents inferring total consumption. The dim clock keeps the panel on.',
 '分状态均值排除了切换区间。GPU 只统计显示桥占用引擎的时间。各进程可能重复计入共享内存。电池端净功率按电压乘以带符号电流计算，USB 供电时不能用来推算整机功耗。待机时钟仍保持面板供电。');
</script></body></html>
"""
