"""Private comparison of verified PR1.3 swaps and active display readbacks."""
import base64
import json

from image import require
from motion_replay import EDGE_STROKES, MENU_FRAMES, SHOTS

CAPTIONS = {
    'home': ('初始桌面', 'Initial Home'),
    'lock': ('首次锁屏', 'First lock'),
    'unlocked': ('左侧解锁后', 'Unlocked from left'),
    'opening_calc': ('计算器启动图进场', 'Calculator splash entry'),
    'zero': ('计算器就绪', 'Calculator ready'),
    'calc_home': ('右侧滑回桌面', 'Return from right'),
    'raising_calc': ('再次唤起计算器', 'Raise Calculator'),
    'resumed_calc': ('计算器恢复', 'Calculator back'),
    'clock': ('时钟进场后', 'Clock ready'),
    'contacts': ('通讯录进场后', 'Contacts ready'),
    'before_pan': ('连续横滑前', 'Before sweep'),
    'after_pan': ('连续横滑后', 'After sweep'),
    'switcher': ('任务卡片', 'Task cards'),
    'inward': ('双指捏合中', 'Pinching in'),
    'overview': ('三列任务卡片', 'Three-column overview'),
    'outward': ('双指张开中', 'Spreading out'),
    'detail': ('恢复两列', 'Two columns restored'),
    'editing_cards': ('编辑卡片', 'Editing cards'),
    'editing_idle': ('编辑中静止', 'Editing at rest'),
    'done_editing': ('退出编辑', 'Editing ended'),
    'opening_card': ('从卡片恢复', 'Restore from card'),
    'from_card': ('通讯录恢复后', 'Contacts back'),
    'back_to_cards': ('返回任务卡', 'Back to cards'),
    'reverse': ('从任务卡回桌面', 'Back to Home'),
    'final_home': ('横滑前的桌面', 'Before short pans'),
    'pan_left': ('桌面左移', 'Home moves left'),
    'pan_right': ('桌面右移', 'Home moves right'),
    'centred': ('桌面归位', 'Home centred'),
    'locked_again': ('再次锁屏', 'Locked again'),
}
for i, (opened, moving, closed) in enumerate(MENU_FRAMES, 1):
    CAPTIONS[opened] = (f'菜单 {i} 展开', f'Menu {i} open')
    CAPTIONS[moving] = (f'菜单 {i} 收起中', f'Menu {i} closing')
    CAPTIONS[closed] = (f'菜单 {i} 收起后', f'Menu {i} closed')


def export(out, capture, result):
    """Called only after the paired return and hardware checks. No paths, logs or device IDs."""
    ui = result['retail_ui']
    timing = result['hardware']['presentation']
    require(list(capture.pngs) == SHOTS and capture.drag and set(capture.paths) == set(ui['entrances']) and
            set(ui['fades']) == {'calc', 'clock'} and
            set(ui['pinch']) == {'inward', 'outward'} and
            set(capture.flips) == {'clock', 'contacts'} and all(capture.flips.values()) and
            len(capture.edges) == len(ui['edges']) == len(EDGE_STROKES) and
            all(len(points) == item['checked'] > 0
                for points, item in zip(capture.edges, ui['edges'], strict=True)) and
            result['paired_return']['slots_unchanged'] and timing['scanout']['synchronised'],
            'incomplete motion review')
    data = dict(captions=CAPTIONS, paths=capture.paths, entries=ui['entrances'], fades=ui['fades'],
                dismissals=MENU_FRAMES, menu=ui['menu_px'], pan=ui['pan_px'], pinch=ui['pinch'],
                drag=capture.drag, delivery=capture.flips, edges=capture.edges,
                direct=[entry['direct'] for entry in ui['edges']],
                edgePages=sum(entry['pages'] for entry in ui['edges']), lockP95=timing['motion']['lock']['p95_ms'],
                ages={name: timing['queue'][name]['p95_ms'] for name in ('lock', 'home')},
                sweep=ui['pan_trace'], rate=timing['motion']['home']['submissions_per_second'],
                p95=timing['motion']['home']['p95_ms'], flips=timing['scanout']['flips'],
                images={name: base64.b64encode(png).decode('ascii') for name, png in capture.pngs.items()})
    payload = json.dumps(data, separators=(',', ':'), allow_nan=False, ensure_ascii=False).replace('<', r'\u003c')
    out.mkdir(mode=0o700, exist_ok=False)
    with (out/'index.html').open('x', encoding='utf-8') as f:
        f.write(PAGE.replace('@@data@@', payload))


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy"
 content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'">
<title>Harmattan · Motion</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#101418;color:#eef3f6;font:15px/1.55 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1320px;margin:auto;padding:22px 4% 34px}
h1,h2,p,figure{margin:0}h1{font-size:clamp(24px,3vw,34px);letter-spacing:-.02em}
h2{font-size:21px;margin:12px 0 6px}button{cursor:pointer;font:inherit;color:inherit;background:none;border:0;
 padding:7px 12px;border-radius:8px}button:hover{background:#303b46}button:focus-visible{outline:2px solid #ffbe62}
header,nav,#choices,.row{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
header{justify-content:space-between}small,figcaption,footer,p{color:#afbbc6}
small{font-size:12px;text-transform:uppercase;letter-spacing:.11em}
#lang,#choices button{border:1px solid #47515d;font-size:14px}nav{margin:18px 0 14px;border-bottom:1px solid #37434e}
nav button{padding:9px 15px 13px;color:#c8d0d8;border-radius:0;border-bottom:3px solid transparent}
nav button[aria-pressed=true]{border-bottom-color:#6adac8;color:#79eddb}
#choices button[aria-pressed=true]{background:#bcf5eb;color:#102c29;border-color:#bcf5eb}
#layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(280px,30%);gap:26px;margin-top:16px}
#frames,#rims{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;align-self:start}
#rims:empty{display:none}#rims{margin-top:14px}
.clip{position:relative;overflow:hidden;aspect-ratio:1}
.clip img{position:absolute;aspect-ratio:auto;width:857.142857%;image-rendering:pixelated}
figcaption{font-size:13px;margin:4px 0 8px}figure button{display:block;padding:0;width:100%;cursor:zoom-in;overflow:hidden}
figure img{display:block;width:100%;aspect-ratio:480/854;object-fit:cover;background:black}
figcaption span{font:12px ui-monospace,monospace;color:#77e4d2;margin-right:8px}
aside{align-self:start;padding:18px 20px 21px;background:#1c232b;border:1px solid #313d45;border-radius:12px}
#meta{margin-top:18px}.row{justify-content:space-between;border-top:1px solid #38434c;padding:8px 0;font-size:14px}
b{color:#c5fff4;font-weight:600}svg{width:100%;margin-top:14px;display:block}
#legend{font-size:13px;color:#b8c6cf}#hint{margin:18px 0 6px;font-size:13px}
details{margin-top:14px}summary{color:#91e3d6;cursor:pointer}#guide{margin:8px 0;font-size:14px}
#graphs,#edges{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:12px}
#graphs svg,#edges svg{max-width:none}#graphs p,#edges p{font-size:13px}
footer{border-top:1px solid #354049;margin-top:14px;padding-top:12px;font-size:13px}
dialog{padding:0;background:#0d1217;color:white;border:1px solid #39404a;max-width:96vw;width:max-content}
dialog::backdrop{background:#06080be8}dialog header{padding:6px 10px;flex-wrap:nowrap;font-size:14px}
#which{flex:1}dialog button{padding:6px 9px}#prev,#next{font-size:18px;line-height:1.2}
#zoomed{display:block;margin:auto;max-height:76vh;max-width:90vw;cursor:zoom-in}#zoomed.full{max-height:none;max-width:none;cursor:zoom-out}
#inspect{max-width:92vw;max-height:76vh;overflow:auto}
@media(max-width:970px){#layout{grid-template-columns:1fr;gap:12px}svg{max-width:400px}aside{padding:12px 16px}}
@media(max-width:560px){main{padding:14px 3%}nav{gap:0}nav button,#choices button{font-size:13px;padding:6px}
#frames,#rims{gap:5px}figcaption{font-size:11px}figcaption span{display:block}small{letter-spacing:.05em}}
</style></head>
<body><main>
<header><div><small>OnePlus 6T · Harmattan PR1.3 · mcompositor</small><h1 id="heading"></h1></div>
<button id="lang">English</button></header>
<nav id="tabs"></nav><div id="choices"></div>
<section id="layout"><div><div id="frames"></div><div id="rims"></div><div id="edges"></div></div>
<aside aria-live="polite"><small id="badge"></small><h2 id="title"></h2><p id="desc"></p>
<div id="plot"></div><p id="legend"></p><div id="meta"></div></aside></section>
<p id="hint"></p>
<details id="stream"><summary></summary><p id="guide"></p><div id="graphs"></div></details>
<footer id="scope"></footer>
</main>
<dialog id="big" aria-labelledby="which"><header><span id="which" aria-live="polite"></span>
<button id="prev">←</button><button id="next">→</button><button id="close" autofocus></button></header>
<div id="inspect"><img alt="" id="zoomed"></div></dialog>
<script>
const data=@@data@@, names=Object.keys(data.images), el=id=>document.getElementById(id)
const sections=['entry','pan','tasks','menu','unlock','edge-drags','all']
const section=()=>Math.max(0,sections.indexOf(location.hash.slice(1)))
let zh=true, page=section(), selected=0, current=0
const t=(cn,en)=>zh?cn:en
function button(text,active,fn){
 const b=document.createElement('button')
 b.textContent=text
 b.setAttribute('aria-pressed',String(active))
 b.onclick=fn
 return b
}
function inspectFrame(index){
 const frames=el('frames').children, dialog=el('big'), zoom=el('zoomed')
 current=(index+frames.length)%frames.length
 const img=frames[current].querySelector('img')
 el('which').textContent=frames[current].querySelector('span').textContent+' · '+img.alt
 zoom.src=img.src
 zoom.alt=img.alt
 if(!dialog.open){
  zoom.classList.remove('full')
  dialog.showModal()
  el('inspect').scrollTo(0,0)
 }
}
function shot(name,label){
 const f=document.createElement('figure'), c=document.createElement('figcaption'), b=document.createElement('button')
 const n=document.createElement('span'), img=new Image()
 n.textContent=String(names.indexOf(name)+1).padStart(2,'0')
 c.append(n,label)
 img.src='data:image/png;base64,'+data.images[name]
 img.alt=label
 b.append(img)
 const index=el('frames').childElementCount
 b.onclick=()=>inspectFrame(index)
 f.append(c,b)
 el('frames').append(f)
}
function rim(name,x,y){
 // Crop 126 actual panel pixels around each button. The 1922-row
 // viewport starts below the 209-row top margin of the full PNG.
 const f=document.createElement('figure'), caption=document.createElement('figcaption')
 const clip=document.createElement('div'), img=new Image()
 clip.className='clip'
 caption.textContent=img.alt=name+t(' · 关闭按钮',' · Close')
 img.src=el('frames').children[1].querySelector('img').src
 img.style.left=(63-Math.floor((x+.5)*1080/480))*100/126+'%'
 img.style.top=(63-209-Math.floor((y+.5)*1922/854))*100/126+'%'
 clip.append(img)
 f.append(caption,clip)
 el('rims').append(f)
}
function row(label,value){
 const r=document.createElement('div'), b=document.createElement('b')
 r.className='row'
 b.textContent=value
 r.append(label,b)
 el('meta').append(r)
}
function curve(points,drag=false){
 const period=drag?900:300, label=drag?'395 px · 900 ms':'OutQuint · 300 ms'
 const x=ms=>19+ms*234/period, y=px=>142-Math.abs(px)/4
 const line=Array.from({length:101},(_,i)=>x(i*period/100)+','+y(drag?395*i/100:480*(1-i/100)**5)).join(' ')
 const circles=points.map(([us,d,sample])=>'<circle cx="'+x(us/1000)+'" cy="'+y(d/1000)+'" r="'+
  (sample?5:2.6)+'" fill="'+(sample?'#ffbe62':'#76e6d7')+'"><title>'+
  (us/1000).toFixed(1)+' ms · '+(d/1000).toFixed(2)+' px</title></circle>').join('')
 el('plot').innerHTML='<svg role="img" aria-label="'+label+'" viewBox="0 0 310 166">'+
  '<path stroke="#46525e" fill="none" d="M19 22V142H305 M19 82H305 M253 22V142"/>'+
  '<polyline stroke="#8298b5" stroke-width="1.8" fill="none" points="'+line+'"/>'+circles+
  '<g font-size="11" fill="#afbbc6"><text x="10" y="158">0</text><text x="227" y="158">'+period+' ms</text>'+
  '<text x="9" y="12">480 px</text></g></svg>'
 el('legend').textContent=drag?t('灰线为输入位移，绿点为锁屏窗口的实际位置。','Grey shows input, green marks the lock window position.'):
  t('灰线为原版曲线，绿点为实际换帧，橙点对应中间画面。','Grey shows OutQuint, green marks swaps and orange marks the captured frame.')
}
function timeline(name,points,edge=false){
 const card=document.createElement('aside'), title=document.createElement('b'), stats=document.createElement('p')
 const period=edge?200:300, ms=v=>(v/1000).toFixed(1)+' ms', x=us=>14+240*us/(period*1000)
 let previous=null, gap=0, slowest=0, matched=0, dots=''
 for(const [us,px,lag,direct] of points){
  const label=ms(us)+' · '+(edge?(px/10).toFixed(1)+'%':(px/1000).toFixed(2)+' px')
  if(lag!==null){
   const end=us+lag
   if(previous!==null)gap=Math.max(gap,end-previous)
   previous=end
   slowest=Math.max(slowest,lag)
   matched++
   dots+='<path stroke="#657d98" d="M'+x(us)+' 22L'+x(end)+' 57"/>'
   dots+='<circle fill="#ffbe62" r="3.4" cx="'+x(end)+'" cy="57"><title>'+ms(end)+' · +'+ms(lag)+'</title></circle>'
  }
  const color=direct?'#96bfff':'#76e6d7'
  dots+='<circle fill="'+(lag===null?'none':color)+'" stroke="'+color+'" r="3" cx="'+x(us)+'" cy="22"><title>'+label+'</title></circle>'
 }
 title.textContent=name+' · '+(edge?matched+t(' 次翻页',' flips'):
  matched+' / '+points.length+t(' 次换帧匹配到翻页',' swaps matched to flips'))
 card.append(title)
 card.insertAdjacentHTML('beforeend','<svg viewBox="0 0 356 76" role="img" aria-label="'+name+'">'+
  '<path d="M14 15V65 M254 15V65" stroke="#46525e"/><g font-size="11" fill="#afbbc6">'+
  '<text x="10" y="11">0</text><text x="231" y="11">'+period+' ms</text></g>'+dots+'</svg>')
 stats.textContent=(edge?t('首张活动页 ','First flip ')+ms(points[0][0]+points[0][2]):
  t('最大翻页间隔 ','Longest interval ')+ms(gap))+t(' · 最长来源到翻页 ',' · Longest source to flip ')+ms(slowest)
 card.append(stats)
 el(edge?'edges':'graphs').append(card)
}
function render(){
 document.documentElement.lang=t('zh-CN','en')
 el('heading').textContent=t('窗口与手势回放','Windows and gestures')
 el('badge').textContent=t('6T 活动帧缓冲','6T active framebuffer')
 el('lang').textContent=t('English','中文')
 el('close').textContent=t('关闭 ×','Close ×')
 el('prev').ariaLabel=el('prev').title=t('上一张','Previous frame')
 el('next').ariaLabel=el('next').title=t('下一张','Next frame')
 el('hint').textContent=t('编号为采集顺序。点画面查看完整回读，再点细节放大。用左右箭头切换画面，放大区域保持不变。',
  'Numbers follow capture order. Open a frame and select a detail for native pixels. Use the arrows to compare the same area across frames.')
 el('scope').textContent=t('使用模拟触点。截图来自已完成翻页的活动缓冲，未插帧。屏幕实际可见性、撕裂和手指操作仍需现场确认。',
  'Synthetic input and active buffer readbacks after completed page flips. No interpolated frames. Check panel visibility, tearing and physical touch separately.')
 const tabs=t(['侧滑进场','桌面横滑','多任务','状态菜单','解锁','边缘拖动','全部画面'],
  ['Entry','Pan','Tasks','Menu','Unlock','Edge drags','All frames'])
 el('tabs').replaceChildren(...tabs.map((name,i)=>button(name,i===page,()=>{
  page=i;selected=0;render()
  location.hash=sections[i]
 })))
 const choices=[
  t(['首次打开计算器','再次唤起','从卡片恢复'],['Open Calculator','Raise Calculator','Restore card']),
  [],t(['编辑卡片','双指捏合','双指张开'],['Edit cards','Pinch in','Spread out']),
  data.menu.map((v,i)=>t('第 '+(i+1)+' 次','Pass '+(i+1))+' · '+v+' px'),[],[],[]][page]
 el('choices').replaceChildren(...choices.map((name,i)=>button(name,i===selected,()=>{selected=i;render()})))
 for(const id of ['meta','plot','frames','rims','legend','edges']) el(id).replaceChildren()
 el('hint').hidden=page===5
 el('title').textContent=tabs[page]
 const trio=(images,labels)=>images.forEach((name,i)=>shot(name,labels[i]))
 el('stream').hidden=page!==0
 if(page===0){
  el('stream').querySelector('summary').textContent=t('连续进场时的合成与翻页','Swaps and flips during uninterrupted launches')
  el('guide').textContent=t('启动时钟和通讯录时，中途不截屏。上排绿点为合成换帧，下排橙点为已核对的活动页。空心点表示该次换帧没有单独匹配到翻页。',
    'Clock and Contacts launch without mid-animation screenshots. Green marks swaps, orange marks verified active pages. Hollow points have no separate matched flip.')
  el('graphs').replaceChildren()
  timeline(t('时钟','Clock'),data.delivery.clock)
  timeline(t('通讯录','Contacts'),data.delivery.contacts)
  const labels=['opening_calc','raising_calc','opening_card'], name=labels[selected], entry=data.entries[name]
  trio([['closed','calc_home','done_editing'][selected],name,['zero','resumed_calc','from_card'][selected]],
   t(['起点','进场中','完成'],['Before','In flight','After']))
  el('title').textContent=entry.dx>0?t('从右侧进入','From the right'):t('从左侧进入','From the left')
  const action=[t('首次打开计算器，原版黑色启动图从右侧滑入，首帧就绪后切换到应用。','The black PR1.3 splash slides in from the right. The first Calculator frame triggers the crossfade. '),
    t('从右边缘滑回桌面，再次点开计算器。','Raise Calculator after returning from the right. '),
    t('点任务卡恢复通讯录。','Return to Contacts from its card. ')][selected]
  el('desc').textContent=action+t('曲线记录窗口距终点的距离。','The plot shows the distance to the final position.')
  curve(data.paths[name])
  row(t('采样位移','Sample offset'),entry.dx+' px')
  row(t('中间位置数','Intermediate positions'),entry.positions)
  row(t('位移归零','Zero offset'),(entry.to_subpixel_us/1000).toFixed(1)+' ms')
  if(selected===0){
   for(const [id,label] of [['calc',t('计算器','Calculator')],['clock',t('时钟','Clock')]]){
    const fade=data.fades[id]
    row(label+t('淡入',' crossfade'),(fade.duration_us/1000).toFixed(1)+' ms · '+
        fade.intermediates+t(' 个中间页',' intermediate pages'))
   }
  }
  if(entry.home_scale){
   row(t('桌面缩放','Home scale'),(entry.home_scale*100).toFixed(1)+'%')
   row(t('桌面亮度','Home brightness'),(entry.home_light*100).toFixed(1)+'%')
   row(t('计算器图标不透明度','Calculator icon opacity'),(entry.button_opacity*100)+'%')
   row(t('计算器文字不透明度','Calculator label opacity'),(entry.caption_opacity*100)+'%')
  }
 }else if(page===1){
  trio(['pan_left','centred','pan_right'],t(['左移','归位','右移'],['Left','Centred','Right']))
  el('desc').textContent=t('左右回读来自两次拖动。另一次持续拖动逐帧检查启动器各行是否对齐。',
   'Left and right are separate drags. A continuous sweep checks row alignment on every submission.')
  row(t('位移','Offsets'),data.pan.join(' / ')+' px')
  row(t('活动页抽查 / 提交','Page samples / submissions'),data.sweep.pages+' / '+data.sweep.frames)
  row(t('不同位置数','Distinct positions'),data.sweep.positions)
  row(t('每秒提交','Submissions/s'),data.rate)
  row(t('帧间隔 P95','P95 interval'),data.p95+' ms')
  row(t('读取到翻页 P95','Read to flip P95'),data.ages.home+' ms')
 }else if(page===2 && selected){
  const [before,middle,after]=selected===1?['switcher','inward','overview']:['overview','outward','detail']
  const frames=[before,middle,after], gesture=data.pinch[middle]
  trio(frames,frames.map(name=>t(...data.captions[name])))
  el('desc').textContent=t('在第 10 组双指坐标处截取中间帧。每张图都与原版 Home 窗口核对，三列缩略图另与各应用的原始画面对照。',
   'The middle frame shows the tenth pair of contacts. Each frame matches the Home window. The three previews also match their full-size applications.')
  row(t('双指坐标组数','Contact pairs'),21)
  row(t('输入耗时','Input duration'),gesture.input_ms+' ms')
  row(t('停留与截屏耗时','Hold and capture'),gesture.capture_ms+' ms')
  row(t('已核对的翻页','Verified flips'),gesture.pages)
  row(t('三列卡片尺寸','Overview card size'),'138 × 235 px')
 }else if(page===2){
  trio(['switcher','editing_cards','done_editing'],t(['正常','编辑中','退出编辑'],['Normal','Editing','Done']))
  rim(t('通讯录','Contacts'),214,76)
  rim(t('时钟','Clock'),450,76)
  rim(t('计算器','Calculator'),214,464)
  el('desc').textContent=t('下方放大编辑中的三个按钮。用原版图标和各自的卡片背景核对每圈半透明像素。退出编辑后，除时钟指针外，卡片应完整复原。',
   'The crops below show each button in edit mode. The check blends the original artwork over each card. On exit only the Clock hands may change.')
  row(t('每圈半透明像素','Translucent rim pixels'),250)
  row(t('原版按钮','Blanco button'),'48 × 48 px')
  row(t('静止复核帧','Idle check'),names.indexOf('editing_idle')+1)
 }else if(page===3){
  trio(data.dismissals[selected],t(['展开','收起中','桌面复原'],['Open','Closing','Restored']))
  el('desc').textContent=t('五次独立收起。观察文字、滑块和移动下沿经过的区域，检查是否存在重影。',
   'Five separate dismissals. Check captions, sliders and the area below the moving edge for stale pixels.')
  row(t('向上移动','Shift up'),data.menu[selected]+' px')
 }else if(page===4){
  trio(['home','lock','unlocked'],t(['桌面','锁屏','解锁后'],['Home','Locked','Unlocked']))
  el('desc').textContent=t('从左边缘向内拖动 395 像素，持续 900 毫秒。计时从模拟按下开始，包含原版手势识别时间。',
   'A 395 px drag from the left edge takes 900 ms. Timing starts at the synthetic press and includes gesture recognition.')
  curve(data.drag,true)
  row(t('首次位移','First movement'),(data.drag[0][0]/1000).toFixed(1)+' ms')
  row(t('移动换帧数','Moving swaps'),data.drag.length)
  row(t('帧间隔 P95','P95 interval'),data.lockP95+' ms')
  row(t('读取到翻页 P95','Read to flip P95'),data.ages.lock+' ms')
 }else if(page===5){
  const labels=t(['计算器 · 右侧','计算器 · 顶部撤回','计算器 · 左侧','时钟 · 左侧','通讯录 · 左侧','任务卡片恢复后 · 底部'],
    ['Calculator · Right','Calculator · Top, cancel','Calculator · Left','Clock · Left','Contacts · Left','Restored card · Bottom'])
  data.edges.forEach((pairs,i)=>timeline(labels[i],pairs.map(([us,end,cover],j)=>[us,cover,end-us,j<data.direct[i]]),true))
  el('desc').textContent=t('从按下开始计时。前 200 毫秒内读取的每张活动页都须对应原应用，重定向前逐像素核对窗口，之后核对合成器输出。',
    'Timing starts at press. Check every page in the first 200 ms against the application. Compare all window pixels before redirection, then match compositor swaps.')
  el('legend').textContent=t('蓝点是直接绘制的应用帧，绿点是合成换帧，橙点是对应的前台翻页。',
    'Blue marks a direct application frame, green a compositor swap and orange the matching active page.')
  row(t('起手核对帧数','Early pages'),data.edges.flat().length)
  row(t('应用采样点最低匹配率','Lowest app sample match'),(Math.min(...data.edges.flat().map(p=>p[2]))/10).toFixed(1)+'%')
  row(t('整段拖动核对页数','Pages across full drags'),data.edgePages)
 }else{
  names.forEach(name=>shot(name,t(...data.captions[name])))
  el('desc').textContent=t('按采集顺序列出所有已核验画面。','All verified readbacks in capture order.')
  row(t('图像总数','Images'),names.length)
 }
 row(t('整轮 KMS 翻页','Session KMS flips'),data.flips)
}
window.addEventListener('hashchange',()=>{
 if(page===section())return
 el('big').close()
 page=section();selected=0;render()
})
el('lang').onclick=()=>{zh=!zh;render()}
el('close').onclick=()=>el('big').close()
el('prev').onclick=()=>inspectFrame(current-1)
el('next').onclick=()=>inspectFrame(current+1)
el('big').onkeydown=e=>{
 if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey||!['ArrowLeft','ArrowRight'].includes(e.key))return
 e.preventDefault()
 inspectFrame(current+(e.key==='ArrowLeft'?-1:1))
}
el('zoomed').onclick=e=>{
 const img=e.currentTarget, box=img.getBoundingClientRect(), area=el('inspect')
 const x=e.detail?(e.clientX-box.left)/box.width:.5, y=e.detail?(e.clientY-box.top)/box.height:.5
 if(img.classList.toggle('full'))area.scrollTo(x*img.clientWidth-area.clientWidth/2,y*img.clientHeight-area.clientHeight/2)
}
render()
</script></body></html>
"""
