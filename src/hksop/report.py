"""Portable offline design report. No runtime network or graphics dependencies."""

import base64
import hashlib
import json
from xml.etree import ElementTree


def _encode(raw):
    return base64.b64encode(raw).decode("ascii")


def _schematic(source):
    if not source:
        return ""
    raw = source.encode("utf-8") if isinstance(source, str) else source
    # Render only as a passive SVG image, never as an inline document or link.
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        return ""
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        return ""
    if root.tag.rsplit("}", 1)[-1] != "svg":
        return ""
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1].lower() in ("script", "foreignobject", "iframe"):
            return ""
        for key, value in element.attrib.items():
            key = key.rsplit("}", 1)[-1].lower()
            if key.startswith("on") or (key in ("href", "src") and not value.startswith("#")):
                return ""
    return _encode(raw)


def render_report(project, trace, verification, selection, schematic_svg):
    """Return a stand-alone HTML report, including partial and unsuccessful designs."""
    selection = selection or {}
    payload = [
        project or {},
        trace or {},
        verification or {},
        {
            "review": selection.get("review", []),
            "fiberAlternatives": selection.get("fiberAlternatives", {}),
        },
        _schematic(schematic_svg),
    ]
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    digest = _encode(hashlib.sha256(_APP.encode()).digest())
    return (
        _PAGE.replace("@@HASH@@", digest)
        .replace("@@DATA@@", _encode(data.encode()))
        .replace("@@APP@@", _APP)
    )


_PAGE = r"""<!doctype html>
<html lang="zh-Hans"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; object-src 'none'; form-action 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'sha256-@@HASH@@'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>HKSOP · Optical design</title>
<style>
:root{--ink:#132e40;--muted:#556d7c;--line:#d5dfe3;--paper:#fff;--teal:#006f69;--red:#ac3c2c}
*{box-sizing:border-box}
body{margin:0;background:#f1f5f6;color:var(--ink);font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif}
header{background:#102e41;color:white}
main,.bar{width:min(1480px,95%);margin:auto}
.bar,.row,nav,.tools{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.bar{min-height:59px}.brand{letter-spacing:3px;font-size:18px;font-weight:800}
.bar span{color:#aac8d2;font-size:12px}.bar button{background:transparent;color:white;border-color:#678290;margin-left:auto}
h1,h2,h3,p{margin:0;overflow-wrap:anywhere}h1{font-size:clamp(20px,3vw,32px);letter-spacing:-.6px;line-height:1.25}
h2{font-size:16px}h3{font-size:14px}p{color:var(--muted)}.spread{justify-content:space-between}
.top{padding:22px 0 15px}.top p{margin-top:5px}.tag{border-radius:6px;padding:6px 11px;font-size:13px;font-weight:600}
.pass{background:#def3ed;color:#006658}.fail{background:#fce6df;color:var(--red)}
button,select{appearance:auto;background:white;border:1px solid var(--line);padding:7px 12px;border-radius:7px;color:var(--ink);font:inherit;cursor:pointer;max-width:100%}
button:hover{border-color:var(--teal)}button[aria-pressed=true]{background:#16495b;color:white;border-color:#16495b}
button:disabled{opacity:.45;cursor:default}button:focus-visible,select:focus-visible,canvas:focus-visible{outline:3px solid #13ab9c}
.panel{border:1px solid var(--line);border-radius:13px;background:var(--paper);overflow:hidden;min-width:0}
.stats{display:grid;grid-template-columns:repeat(4,1fr);margin-bottom:14px}
.stat{padding:12px 19px;border-left:1px solid var(--line)}.stat:first-child{border:0}
small,.stat span,th{font-size:12px;color:var(--muted);font-weight:500}
.stat b{display:block;font-size:clamp(16px,1.5vw,21px);font-variant-numeric:tabular-nums}
.workspace{display:grid;grid-template-columns:minmax(0,1fr) minmax(265px,24%);gap:14px}
nav,.pad{padding:13px 16px}nav{border-bottom:1px solid var(--line);justify-content:space-between}
.tools{gap:5px}.tools button{min-width:36px;padding:6px 10px}
.stage{height:clamp(370px,51vh,670px);position:relative;overflow:hidden;background:#f7fafb}
canvas,#sheet{width:100%;height:100%;display:block}canvas{touch-action:none;cursor:grab}canvas:active{cursor:grabbing}
#sheet{overflow:auto;display:flex;background:#fcfbf7}#sheet img{margin:auto;max-width:none;flex:none;object-fit:contain}
[hidden]{display:none!important}
.foot{border-top:1px solid var(--line);padding:11px 15px;font-size:12px;color:var(--muted)}
aside{display:flex;flex-direction:column;gap:10px}aside select{width:100%}
#detail{overflow:auto;max-height:clamp(250px,39vh,565px)}.datum{padding:7px 0;border-bottom:1px solid #e7edef}
.datum div,td{overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
#note{background:#fff5d9;color:#7d5415;border-left:3px solid #dda337;padding:9px 12px;font-size:12px;margin-top:auto}
#failures{margin-bottom:14px;padding:12px 18px;overflow-wrap:anywhere}
section.panel,details.panel{margin:14px 0}
summary{cursor:pointer;font-weight:600;padding:13px 17px;overflow-wrap:anywhere}
summary:hover{background:#f3f8f9}.scroll{overflow:auto;max-height:440px}
table{border-collapse:collapse;width:100%;text-align:left;min-width:520px}
td,th{padding:9px 16px;border-top:1px solid #e1e9eb;max-width:450px}
th{background:#f6f9fa;position:sticky;top:0}tbody tr:hover{background:#f7fbfb}
td button{color:var(--teal);font-weight:600;border:none;padding:1px 0;background:none}
.good{color:var(--teal)}.bad{color:var(--red)}footer{padding:10px 0 27px;color:var(--muted);font-size:12px}
@media(max-width:850px){.workspace{grid-template-columns:1fr}.stage{height:400px}
.stats{grid-template-columns:1fr 1fr}.stat{padding:9px 12px;border-top:1px solid var(--line)}
.stat:nth-child(odd){border-left:none}.stat:nth-child(2){border-top:none}
#detail{max-height:290px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 12px}}
@media(max-width:520px){.stage{height:340px}.bar span{display:none}.top{padding:16px 0 10px}
nav,.pad{padding:10px}.tools button{font-size:13px}.tools{gap:3px}td,th{padding:8px 11px}}
@media print{body{background:white}.bar button,.tools{display:none}.scroll,#detail{max-height:none}
.workspace{grid-template-columns:1fr}.panel{break-inside:avoid}td,th{font-size:11px}}
</style></head>
<body><header><div class="bar"><b class="brand">HKSOP</b><span> / &nbsp; OPTICAL DESIGN</span><button id="lang">English</button></div></header>
<main>
<div class="row spread top"><div><h1 id="name"></h1><p data-en="Design envelopes · Manufacturing approval pending">设计包络 · 未获制造放行</p></div><b id="status" class="tag"></b></div>
<div id="failures" class="panel fail" hidden></div><div id="metrics" class="panel stats"></div>
<div class="workspace">
<div class="panel">
<nav><div class="tools">
<button id="flat" data-en="Plan">俯视</button><button id="iso">3D</button><button id="graph" data-en="Schematic">原理图</button>
</div><div class="tools">
<button id="labels" data-en="Labels">标号</button><button id="minus" aria-label="Zoom out">−</button>
<button id="plus" aria-label="Zoom in">+</button><button id="reset" data-en="Fit">复位</button>
</div></nav>
<div class="stage" id="stage"><canvas id="canvas" tabindex="0" aria-label="Optical layout"></canvas>
<div id="sheet" hidden><img id="svg" alt="Optical schematic"></div></div>
<div class="foot row spread"><span id="hint"></span><span id="scale"></span>
<div class="row" id="legend"><span style="color:#006d60" data-en="→ Single pass">→ 单向</span>
<span style="color:#7542a9" data-en="↔ Return path">↔ 往返</span>
<span style="color:#a75a16" data-en="● Selected">● 选中</span></div></div>
</div>
<aside class="panel pad"><h2 data-en="Inspect">元件与光束</h2><select id="pick" aria-label="Inspect"></select>
<div id="detail"></div><div id="note" data-en="Nominal axes and simplified envelopes. Confirm actual parts, clearances and alignment before fabrication.">仅示意标称光轴、支杆与简化包络。加工前需复核实物、通光净空及装调条件。</div>
</aside></div>
<div id="tables"></div>
<footer data-en="HKSOP · Offline review. Optical values are model predictions. Original project text is preserved.">HKSOP · 离线评审。光学数值为模型预测，项目原始记录按原文显示。</footer>
</main><template id="payload">@@DATA@@</template><script>@@APP@@</script></body></html>"""


_APP = r"""'use strict';
const el=id=>document.getElementById(id);
const [project,trace,verify,selection,svg]=JSON.parse(new TextDecoder().decode(
  Uint8Array.from(atob(el('payload').content.textContent),c=>c.charCodeAt(0))));
const {review,fiberAlternatives}=selection;
const secondary=new Map(Object.entries(fiberAlternatives||{}));
const parts=project.parts||[], paths=project.paths||[], items=[...parts,...paths];
const board=project.board||{}, W=board.widthMm||0,H=board.heightMm||0,pitch=board.pitchMm||0;
const thickness=board.thicknessMm||0, checks=verify.checks||[], terminals=Object.entries(trace.terminals||{});
const diag=trace.diagnostics||[], failed=checks.filter(c=>!c.passed), errors=diag.filter(d=>d.level==='ERROR');
const okay=verify.valid===true && trace.valid===true && !failed.length && !errors.length;
const cv=el('canvas'),ctx=cv.getContext('2d'),canDraw=W>0&&H>0;
let en=false, mode=canDraw?'iso':'graph', chosen=0, labels=true, zoom=1, yaw=-0.38, pitchView=.86, pan=[0,0], hits=[];
const t=(zh,english)=>en?english:zh;
const num=n=>typeof n==='number'?Number(n.toFixed(4)).toString():'—';
const fmt=x=>x==null?'—':typeof x==='number'?num(x):typeof x==='object'?JSON.stringify(x):String(x);
const vec=(x,sep=', ')=>(x||[]).map(num).join(sep);
function add(parent,tag,txt,cls){
 const n=document.createElement(tag);
 if(txt!=null)n.textContent=txt;
 if(cls)n.className=cls;
 parent.append(n);return n;
}
const name=project.name||'HKSOP';
el('name').textContent=name; document.title=name+' · HKSOP';
if(svg)el('svg').src='data:image/svg+xml;base64,'+svg;
el('graph').disabled=!svg; el('flat').disabled=el('iso').disabled=!canDraw;
function summary(){
 document.documentElement.lang=en?'en':'zh-Hans';
 document.querySelectorAll('[data-en]').forEach(n=>{
   if(!n.dataset.zh)n.dataset.zh=n.textContent;n.textContent=t(n.dataset.zh,n.dataset.en);
 });
 el('lang').textContent=t('English','中文');
 const badge=el('status');badge.className='tag '+(okay?'pass':'fail');
 badge.textContent=okay?t('设计检查通过','Design checks passed'):t('设计检查未通过','Design checks incomplete');
 const issues=el('failures');issues.replaceChildren();issues.hidden=okay;
 if(!okay){
   const reasons=[...failed.map(x=>x.name+' · '+fmt(x.actual)+' / '+fmt(x.expected)),...errors.map(x=>x.target+' · '+x.message)];
   if(!reasons.length)reasons.push(fmt(verify.reason||project.reason||t('检查未完成，请核对输入和候选方案。','Incomplete checks. Review inputs and alternatives.')));
   reasons.slice(0,4).forEach(r=>add(issues,'div',r));
   if(reasons.length>4)add(issues,'div',t('其余问题见下方检查记录。','See checks below for additional issues.'));
 }
 const box=el('metrics');box.replaceChildren();
 for(const [key,val] of [[t('板面 / mm','Board / mm'),canDraw?vec([W,H],' × '):'—'],
   [t('厚度 · 孔距 / mm','Thickness · Pitch / mm'),canDraw?vec([thickness,pitch],' · '):'—'],
   [t('元件 · 通道','Parts · Paths'),parts.length+' / '+paths.length],
   [t('通过检查 · 总数','Passed · Total'),(checks.length-failed.length)+' / '+checks.length]]){
   const n=add(box,'div',null,'stat');add(n,'span',key);add(n,'b',val);
 }
 const select=el('pick');select.replaceChildren();
 if(!items.length)add(select,'option',t('无排板数据','No placed items'));
 items.forEach((x,i)=>add(select,'option',x.id+' · '+(x.type||t('光束','Beam'))).value=i);
 select.disabled=!items.length;inspect();
}
function fiberOption(item){
 const labels=new Map([
   ['refocus_for_each_wavelength',t('每次换波长需手动重新调焦','Refocus manually after each wavelength change')],
   ['verify_mode_field_and_beam_diameter',t('核对模场与光束直径','Check mode field and beam diameter')],
   ['verify_pm_axis_and_extinction',t('核对保偏轴与消光比','Check PM axis and extinction ratio')],
   ['verify_focus_tool_and_fiber_tail_clearance',t('检查调焦工具与尾纤净空','Check focusing-tool and fiber-tail clearance')],
   ['reverse_coupling_efficiency_unmeasured',t('反向耦合效率未实测','Reverse coupling efficiency unmeasured')],
   ['verify_catalog_availability',t('待核对器件库是否可用','Confirm catalog availability')]
 ]);
 const limits=(item.checks||[]).map(code=>labels.get(code)||code);
 if(item.physicalTrial===false)limits.unshift(t('尚未实物试装','No physical trial'));
 const model=(item.kitId==='uvfc46-uma1-r1'?'UVFC46 · ':'')+fmt(item.model);
 const tier='Tier '+fmt(item.tier)+t(' · 仅评审',' · Review only');
 return {model,tier,limits:limits.join(' · ')};
}
function inspect(){
 const obj=items[chosen],box=el('detail');box.replaceChildren();if(!obj)return;
 el('pick').value=chosen;
 function line(label,val){const d=add(box,'div',null,'datum');add(d,'small',label);add(d,'div',val);}
 if(obj.center){
   line(t('型号 / 包络标识','Model / envelope ID'),obj.kitId||obj.type);
   for(const item of secondary.get(obj.id)||[]){
     const option=fiberOption(item);
     line(t('光纤端口次选','Secondary fiber option')+' · '+option.tier,option.model);
   }
   line(t('光心 X, Y, Z / mm','Optical center X, Y, Z / mm'),vec(obj.center));
   line(t('包络 / mm','Envelope / mm'),vec(obj.size,' × '));
   line(t('安装孔 X, Y / mm','Mounting holes X, Y / mm'),(obj.holes||[]).map(h=>vec(h)).join(' · ')||'—');
   const info=trace.nodes?.[obj.id];
   if(info?.max_spot_diameter_mm!=null)line(t('最大光斑直径','Max spot diameter'),num(info.max_spot_diameter_mm)+' mm');
   const out=trace.terminals?.[obj.id];
   if(out)line(t('终端','Terminal'),num(out.power_mw)+' mW · '+num(out.freq_shift_mhz)+' MHz · '+fmt(out.pol));
   for(const pass of info?.passes||[])line(pass.input_port+' · '+t('选定级 / 零级','Selected / zero'),num(pass.selected_power_mw)+' / '+num(pass.zero_order_power_mw)+' mW');
 }else{
   line(t('通道','Path'),(obj.nodes||[obj.id]).join(obj.bidirectional?' ↔ ':' → '));
   line(t('波长 · 最大功率','Wavelength · Peak power'),num(obj.wavelength_nm)+' nm · '+num(obj.power_mw)+' mW');
   line(t('折点 X, Y, Z / mm','Vertices X, Y, Z / mm'),obj.points.map(p=>vec(p)).join(' → '));
   for(const b of trace.beams||[])if(b.link_id===obj.id)line(b.from+' → '+b.to,num(b.start.power_mw)+' mW · '+num(b.start.freq_shift_mhz)+' MHz · '+fmt(b.start.pol));
 }
}
function table(title,cols,rows,opened=false,links=false){
 if(!rows.length)return;
 const d=add(el('tables'),'details',null,'panel'); d.open=opened;
 add(d,'summary',title+'  ·  '+rows.length);
 const tab=add(add(d,'div',null,'scroll'),'table'),h=add(add(tab,'thead'),'tr');
 cols.forEach(c=>add(h,'th',c)); const body=add(tab,'tbody');
 for(const values of rows){
   const tr=add(body,'tr');
   values.forEach((v,i)=>{
     const cell=add(tr,'td'),index=links&&i===0?items.findIndex(o=>o.id===v):-1;
     if(index>=0)add(cell,'button',fmt(v)).onclick=()=>{choose(index);el('stage').scrollIntoView({block:'center'});};
     else if(typeof v==='boolean'){cell.className=v?'good':'bad';cell.textContent=v?t('通过','Pass'):t('未通过','Fail');}
     else cell.textContent=fmt(v);
   });
 }
}
function tables(){
 el('tables').replaceChildren();
 const terms=new Map([
   ['unity_transmission',t('未计入插损','Unity transmission assumed')],
   ['zero_thickness',t('零厚度近似','Zero thickness assumed')],
   ['ideal_extinction',t('理想偏振消光','Perfect extinction assumed')],
   ['unity_diffraction_efficiency',t('假设衍射效率为 100%','Unity diffraction efficiency assumed')],
   ['unknown_deflection',t('偏转角未知','Deflection unknown')],
   ['zero_order_path_unverified',t('零级路径待检查','Zero-order path unverified')],
   ['mode_unspecified',t('接收基模未给定','Receiver mode unspecified')],
   ['gaussian_spatial_overlap_only',t('仅计算高斯空间重叠','Gaussian spatial overlap only')],
   ['bandwidth_unspecified',t('探测带宽未给定','Detector bandwidth unspecified')]
 ]);
 const assumptions=(trace.model_assumptions||[]).map(a=>[a.node,(a.assumptions||[]).map(v=>terms.get(v)||v).join(' · ')]);
 table(t('终端光束','Terminal beams'),['ID','mW','Δ MHz',t('偏振','Pol.'),'λ / nm','2w / mm',t('耦合上限 / mW','Spatial coupling / mW')],
   terminals.flatMap(([id,out])=>(out.beams?.length?out.beams:[out]).map(b=>[id,b.power_mw,b.freq_shift_mhz,b.pol,b.wavelength_nm,b.diameter_mm,b.coupled_power_mw])),true,true);
 table(t('光纤端口次选 · 保留主选','Secondary fiber options · Primary selection unchanged'),
   [t('端口 ID','Port ID'),t('次选型号','Secondary model'),t('套件 ID','Kit ID'),t('级别','Tier'),t('已知局限与待核项','Limitations and checks')],
   [...secondary].flatMap(([id,options])=>options.map(item=>{
     const option=fiberOption(item);
     return [id,option.model,item.kitId,option.tier,option.limits];
   })),true,true);
 table(t('设计检查','Design checks'),[t('项目','Test'),t('结果','Result'),t('计算值','Actual'),t('目标','Expected')],
   checks.map(c=>[c.name,c.passed,c.actual,c.expected]),!okay);
 table(t('诊断与警告','Diagnostics'),[t('对象','Target'),t('级别','Level'),t('诊断码','Code'),t('说明','Message')],
   diag.map(d=>[d.target,d.level,d.code,d.message]),!!errors.length,true);
 table(t('选型待核','Hardware review'),[t('对象','Target'),t('原因','Reason')],review.map(r=>[r.node,r.reason]),false,true);
 table(t('设计假设','Model assumptions'),[t('对象','Target'),t('假设','Assumption')],
   [...(verify.assumptions||[]).filter(a=>!terms.has(a)).map(a=>['—',a]),...assumptions],false,true);
 table(t('比较方案','Alternatives'),[t('方案','Option'),t('结果','Result'),t('说明','Reason')],
   (project.alternatives||[]).map(a=>[(a.name===project.selected?t('选中 · ','Selected · '):'')+a.name,a.valid,a.reason]),!okay);
}
function draw(){
 for(const key of ['flat','iso','graph'])el(key).setAttribute('aria-pressed',key===mode);
 const graph=mode==='graph', iso=mode==='iso';
 el('legend').hidden=graph;
 el('labels').disabled=graph;el('labels').setAttribute('aria-pressed',labels);
 cv.hidden=graph&&!!svg;el('sheet').hidden=!cv.hidden;
 el('scale').textContent=Math.round(zoom*100)+'%';
 el('hint').textContent=graph?t('放大后可滚动查看细节','Zoom and scroll to inspect'):
   iso?t('拖动旋转 · 点选元件和光路 · 滚轮缩放','Drag to rotate · Click to inspect · Scroll to zoom'):
   t('原点在板面左下角 · 拖动平移 · 点选查看详情','Origin at lower left · Drag to pan · Click to inspect');
 if(cv.hidden){
   const img=el('svg');img.style.width=img.style.height=(100*zoom)+'%';return;
 }
 const w=cv.clientWidth,h=cv.clientHeight,d=Math.min(2,window.devicePixelRatio||1);
 if(!w||!h)return;
 cv.width=Math.round(w*d);cv.height=Math.round(h*d);
 ctx.setTransform(d,0,0,d,0,0);hits=[];
 ctx.font='12px system-ui';ctx.textAlign='center';ctx.textBaseline='middle';
 if(!canDraw){ctx.fillStyle='#536679';ctx.fillText(t('暂无可显示的排板','No layout available'),w/2,h/2);return;}
 const a=iso?yaw:0,b=iso?pitchView:Math.PI/2,ca=Math.cos(a),sa=Math.sin(a),cb=Math.cos(b),sb=Math.sin(b);
 function raw([x,y,z]){
   x-=W/2;y-=H/2;
   const v=sa*x+ca*y;
   return [ca*x-sa*y,-sb*v-cb*z,-cb*v+sb*z];
 }
 function square(x,y,z,sx,sy){
   return [[x,y,z],[x+sx,y,z],[x+sx,y+sy,z],[x,y+sy,z]];
 }
 const top=square(0,0,0,W,H);
 const extent=[...top,...square(0,0,-thickness,W,H)];
 for(const part of parts){
   const [x,y,z]=part.center,[dx,dy,dz]=part.size;
   extent.push(...square(x-dx/2,y-dy/2,z+dz/2,dx,dy));
 }
 for(const path of paths)extent.push(...path.points);
 let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity;
 for(const p of extent){
   const [x,y]=raw(p);x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);
 }
 const k=zoom*Math.min((w-48)/Math.max(1,x1-x0),(h-54)/Math.max(1,y1-y0));
 const project=p=>{const [x,y]=raw(p);return [w/2+pan[0]+k*(x-(x0+x1)/2),h/2+pan[1]+k*(y-(y0+y1)/2)];};
 function line(points,color,width,fill=null){
   ctx.beginPath();points.forEach((p,i)=>i?ctx.lineTo(...p):ctx.moveTo(...p));
   if(fill){ctx.closePath();ctx.fillStyle=fill;ctx.fill();}
   ctx.lineWidth=width;ctx.strokeStyle=color;ctx.stroke();
 }
 function dot([x,y],r,color){
   ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fillStyle=color;ctx.fill();
 }
 function box(center,size,colors,edge,stroke){
   const [x,y,z]=center,[dx,dy,dz]=size;
   const bottom=square(x-dx/2,y-dy/2,z-dz/2,dx,dy).map(project);
   const roof=square(x-dx/2,y-dy/2,z+dz/2,dx,dy).map(project);
   if(iso)for(const [i,c] of [[ca>0?0:2,1],[sa>0?3:1,2]]){
     const j=(i+1)%4;line([bottom[i],bottom[j],roof[j],roof[i]],edge,stroke,colors[c]);
   }
   line(roof,edge,stroke,colors[0]);
   return [...bottom,...roof];
 }
 box([W/2,H/2,-thickness/2],[W,H,thickness],['#e4edf0','#9cb3bf','#b7ccd5'],'#819ba9',1);
 if(pitch>0){
   const stride=Math.max(1,Math.ceil(4/(pitch*k)),Math.ceil(Math.sqrt(W*H/35000)/pitch));
   for(let x=pitch/2;x<W;x+=pitch*stride)for(let y=pitch/2;y<H;y+=pitch*stride){
     const p=project([x,y,0]);
     if(p[0]>=-3&&p[0]<=w+3&&p[1]>=-3&&p[1]<=h+3)dot(p,Math.max(.7,Math.min(k*3,3.5)),'#adc0c8');
   }
 }
 const ordered=parts.map((part,i)=>({part,i,z:raw(part.center)[2]})).sort((a,b)=>a.z-b.z);
 const markers=[];
 for(const {part,i} of ordered){
   const [x,y,z]=part.center,[dx,dy,dz]=part.size,base=z-dz/2;
   if(iso&&base>0){
     const leg=Math.min(dx*.55,dy*.55,18);
     box([x,y,base/2],[leg,leg,base],['#b4c5cc','#8097a3','#97acb7'],'#728f9c',.6);
   }
   let colors=['#d4e5ee','#7da5bc','#9cbccf'];
   if(part.type==='AOM')colors=['#d7cefa','#8978b8','#afa1df'];
   if(/Fiber|Laser/.test(part.type))colors=['#9ce4d9','#329c93','#63b9b3'];
   if(part.type==='BeamDump')colors=['#9badb5','#465e6b','#718791'];
   const active=chosen===i;
   const pts=box(part.center,part.size,active?['#ffdb91','#dc9e4c','#efb661']:colors,active?'#9c5d04':'#527c93',active?2:1);
   const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);
   hits.push({i,x0:Math.min(...xs)-3,x1:Math.max(...xs)+3,y0:Math.min(...ys)-3,y1:Math.max(...ys)+3});
   markers.push({part,i,p:project([x,y,z+dz/2])});
 }
 ctx.lineCap='round';ctx.lineJoin='round';
 for(const [idx,path] of paths.entries()){
   const i=idx+parts.length,pts=path.points.map(project),active=i===chosen;
   const color=active?'#db5d0e':path.power_mw===0?'#7f909d':path.bidirectional?'#8950be':'#008978';
   const width=active?3.6:2;
   line(pts,'#ffffffc0',width+2);
   if(path.bidirectional)ctx.setLineDash([7,3]);
   line(pts,color,width);ctx.setLineDash([]);
   for(let j=1;j<pts.length;j++){
     const [x,y]=pts[j-1],dx=pts[j][0]-x,dy=pts[j][1]-y,l=Math.hypot(dx,dy);
     if(l<23)continue;
     for(const sign of path.bidirectional?[1,-1]:[1]){
       const m=path.bidirectional?.5+.19*sign:.53,px=x+dx*m,py=y+dy*m,ux=dx/l*sign,uy=dy/l*sign;
       line([[px-4*ux+3*uy,py-4*uy-3*ux],[px+2*ux,py+2*uy],[px-4*ux-3*uy,py-4*uy+3*ux]],color,1.7);
     }
   }
 }
 const selected=parts[chosen];
 if(selected)for(const [x,y] of selected.holes||[]){
   const p=project([x,y,0]);dot(p,4,'#fff');dot(p,2.6,'#be641b');
   if(iso){ctx.setLineDash([3,3]);line([p,project(selected.center)],'#b7661d',1);ctx.setLineDash([]);}
 }
 const used=[];
 for(const {part,i,p} of markers.sort((l,r)=>(r.i===chosen)-(l.i===chosen))){
   const active=i===chosen;if(!active&&!labels)continue;
   const label=String(part.id),wide=ctx.measureText(label).width+10;
   if(p[0]<0||p[0]>w||p[1]<0||p[1]>h)continue;
   const x=Math.max(4,Math.min(w-wide-4,p[0]-wide/2));
   for(const offset of [-26,9,-44,27]){
     const y=p[1]+offset;
     if(y<2||y+17>h||used.some(r=>r.x<x+wide+2&&r.x+r.wide+2>x&&Math.abs(r.y-y)<19))continue;
     used.push({x,y,wide});line([p,[x+wide/2,y+8]],active?'#a75a16':'#7294a8',.8);
     ctx.fillStyle=active?'#173e52':'#ffffffee';ctx.fillRect(x,y,wide,17);
     ctx.fillStyle=active?'white':'#15384a';ctx.fillText(label,x+wide/2,y+8.5,Math.min(w-10,wide));
     hits.push({i,x0:x,x1:x+wide,y0:y,y1:y+17});break;
   }
 }
 for(const [i,path] of paths.entries())path.points.slice(1).forEach((v,j)=>{
   const [x,y]=project(path.points[j]),[u,b]=project(v);hits.unshift({i:parts.length+i,x,y,dx:u-x,dy:b-y});
 });
}
function pick(x,y){
 for(let j=hits.length-1;j>=0;j--){
   const r=hits[j];
   if(r.x0!==undefined){
     if(x>=r.x0&&x<=r.x1&&y>=r.y0&&y<=r.y1)return choose(r.i);
   }else{
     const l=r.dx*r.dx+r.dy*r.dy;
     const f=Math.max(0,Math.min(1,((x-r.x)*r.dx+(y-r.y)*r.dy)/(l||1)));
     if(Math.hypot(x-r.x-r.dx*f,y-r.y-r.dy*f)<6)return choose(r.i);
   }
 }
}
function choose(i){chosen=i;inspect();draw();}
function reset(){
 pan=[0,0];zoom=1;yaw=-.38;pitchView=.86;el('sheet').scrollTo(0,0);draw();
}
function changeZoom(factor){
 zoom=Math.min(12,Math.max(mode==='graph'?1:.5,zoom*factor));draw();
}
for(const id of ['iso','flat','graph'])el(id).onclick=()=>{mode=id;reset();};
el('lang').onclick=()=>{en=!en;summary();tables();draw();};
el('pick').onchange=e=>choose(Number(e.target.value));
el('labels').onclick=()=>{labels=!labels;draw();};
el('plus').onclick=()=>changeZoom(1.35);el('minus').onclick=()=>changeZoom(1/1.35);
el('reset').onclick=reset;
let drag=null;
cv.onpointerdown=e=>{
 if(!e.isPrimary)return;
 cv.setPointerCapture(e.pointerId);drag={x:e.clientX,y:e.clientY,a:yaw,b:pitchView,pan,moved:false};
};
cv.onpointermove=e=>{
 if(!drag||!e.isPrimary)return;
 const x=e.clientX-drag.x,y=e.clientY-drag.y;if(Math.hypot(x,y)<4&&!drag.moved)return;
 drag.moved=true;
 if(mode==='iso'){yaw=drag.a+x*.009;pitchView=Math.max(.12,Math.min(1.54,drag.b+y*.008));}
 else pan=[drag.pan[0]+x,drag.pan[1]+y];
 draw();
};
cv.onpointerup=e=>{
 if(drag&&e.isPrimary&&!drag.moved){const r=cv.getBoundingClientRect();pick(e.clientX-r.left,e.clientY-r.top);}
 if(e.isPrimary)drag=null;
};
cv.onpointercancel=()=>{drag=null;};
cv.addEventListener('wheel',e=>{if(e.ctrlKey||e.metaKey)return;e.preventDefault();changeZoom(Math.exp(-e.deltaY*.0015));},{passive:false});
cv.onkeydown=e=>{
 if(e.key==='+'||e.key==='=')changeZoom(1.2);
 else if(e.key==='-')changeZoom(1/1.2);
 else if(e.key==='0')reset();
 else return;
 e.preventDefault();
};
summary();tables();draw();
new ResizeObserver(draw).observe(el('stage'));
"""
