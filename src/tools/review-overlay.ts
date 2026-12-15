/**
 * The in-page review bar for browser_request_review. Injected with browser_evaluate, so
 * it needs no Slipway APK change. Everything lives on window.__pbReview; the server polls
 * __pbReview.state() and re-injects (passing back the marks it already holds) when a
 * navigation wipes it.
 *
 * Ben's ask, #unibrowse 2026-12-14 13:37Z: "draw on a page and add common marks / notes for
 * site issues ... overflow, spacing, color, alignment, but also just freely selecting
 * something and giving comments on it".
 *
 * ⚠️ Plain ES2017, no template literals: this whole file is one string.
 * ⚠️ Sized against visualViewport, because a desktop-layout page on the phone is zoomed
 * out (scale 0.656 measured on amazon.com 12-10) and a fixed 48px bar would be tiny.
 */
export const REVIEW_OVERLAY_JS = String.raw`(function(seed){
if (window.__pbReview && window.__pbReview.alive) return 'present';
var D=document, W=window, marks=(seed&&seed.marks)||[], mode='', sent=false, pending=null, pick=(seed&&seed.pick)||null, seat='', after='';
var COL={overflow:'#e11d48',spacing:'#2563eb',color:'#a21caf',alignment:'#ea580c',comment:'#059669',draw:'#dc2626'};
var LBL={overflow:'Overflow',spacing:'Spacing',color:'Color',alignment:'Align',comment:'Comment',draw:'Draw'};
function docW(){return Math.max(D.documentElement.scrollWidth,D.body?D.body.scrollWidth:0)}
function docH(){return Math.max(D.documentElement.scrollHeight,D.body?D.body.scrollHeight:0)}
function sc(){return (W.visualViewport&&W.visualViewport.scale)||1}
var layer=D.createElement('div'); layer.id='__pbrv_layer';
layer.style.cssText='position:absolute;left:0;top:0;z-index:2147483645;pointer-events:none;touch-action:auto';
var svgNS='http://www.w3.org/2000/svg', svg=D.createElementNS(svgNS,'svg');
svg.style.cssText='position:absolute;left:0;top:0;overflow:visible;pointer-events:none';
layer.appendChild(svg);
function sizeLayer(){var w=docW(),h=docH();layer.style.width=w+'px';layer.style.height=h+'px';svg.setAttribute('width',w);svg.setAttribute('height',h)}
var host=D.createElement('div'); host.id='__pbrv_ui';
host.style.cssText='all:initial;position:static';
var sty=D.createElement('style');sty.textContent=
'#__pbrv_ui *{all:revert;box-sizing:border-box;font-family:system-ui,sans-serif;line-height:1.2}'+
'#__pbrv_ui .bar{position:fixed;z-index:2147483647;display:flex;flex-wrap:wrap;gap:.3em;padding:.35em;background:rgba(17,24,39,.94);margin:0}'+
'#__pbrv_ui button{border:0;border-radius:.5em;padding:.55em .7em;color:#fff;background:#374151;min-height:2.6em;font-size:1em;margin:0;cursor:pointer}'+
'#__pbrv_ui .bar button.on{outline:3px solid #fde047}#__pbrv_ui .bar .send{background:#16a34a;margin-left:auto}#__pbrv_ui .bar .n{color:#d1d5db;align-self:center;padding:0 .3em}'+
'#__pbrv_ui .pan{position:fixed;z-index:2147483647;background:#fff;color:#111;border-radius:.6em;box-shadow:0 4px 24px rgba(0,0,0,.35);padding:.6em;display:none}'+
'#__pbrv_ui .pan textarea{display:block;width:100%;min-height:5em;font-size:1em;border:1px solid #9ca3af;border-radius:.4em;padding:.4em;color:#111;background:#fff}'+
'#__pbrv_ui .pan .row{display:flex;gap:.4em;margin-top:.4em;justify-content:flex-end}#__pbrv_ui .pan .ok{background:#16a34a}#__pbrv_ui .pan .t{font-weight:600;margin-bottom:.3em}'+
'#__pbrv_ui .hint{position:fixed;z-index:2147483647;background:rgba(253,224,71,.92);color:#111;padding:.2em .5em;border-radius:.4em;display:none;font-size:.78em;max-height:2.6em;overflow-y:auto;max-width:70%}'+
'#__pbrv_ui .pick{position:fixed;z-index:2147483647;background:#fff;color:#111;border-radius:.6em;box-shadow:0 4px 24px rgba(0,0,0,.35);padding:.5em;display:none}'+
'#__pbrv_ui .pick input{display:block;width:100%;font-size:1em;border:1px solid #9ca3af;border-radius:.4em;padding:.4em;margin-bottom:.4em;color:#111;background:#fff}'+
'#__pbrv_ui .pick .list{max-height:14em;overflow-y:auto;display:flex;flex-direction:column;gap:.25em}'+
'#__pbrv_ui .pick .list button{background:#e5e7eb;color:#111;text-align:left;min-height:2.2em;padding:.35em .6em}#__pbrv_ui .pick .t{font-weight:600;margin-bottom:.3em}';
host.innerHTML='<div class="hint"></div><div class="pan"><div class="t"></div><textarea placeholder="What is wrong here? (optional)"></textarea>'+
'<div class="row"><button class="del">Remove</button><button class="ok">Save</button></div></div>'+
'<div class="pick"><div class="t">Send these marks to…</div><input placeholder="Filter seats and threads"><div class="list"></div><div class="row" style="display:flex;justify-content:flex-end;margin-top:.4em"><button class="cancel">Cancel</button></div></div><div class="bar"></div>';
host.insertBefore(sty,host.firstChild);
var root=host;
var bar=root.querySelector('.bar'), pan=root.querySelector('.pan'), hint=root.querySelector('.hint'), ta=pan.querySelector('textarea'), pk=root.querySelector('.pick'), pkIn=pk.querySelector('input'), pkList=pk.querySelector('.list');
function fillPick(){var q=pkIn.value.toLowerCase();pkList.innerHTML='';(pick||[]).filter(function(d){return !q||d.label.toLowerCase().indexOf(q)>=0}).slice(0,40).forEach(function(d){var b=D.createElement('button');b.textContent=d.label;b.onclick=function(){seat=d.id;pk.style.display='none';pkIn.blur();sent=true;send.textContent='Sending to '+d.id+'…'};pkList.appendChild(b)})}
pkIn.addEventListener('input',fillPick);pk.querySelector('.cancel').onclick=function(){pk.style.display='none';pkIn.blur()};
var BTN=['draw','overflow','spacing','color','alignment','comment'];
BTN.forEach(function(k){var b=D.createElement('button');b.textContent=(k==='draw'?'✏️ ':k==='comment'?'💬 ':'')+LBL[k];b.dataset.k=k;
  b.style.borderLeft='6px solid '+COL[k];b.onclick=function(ev){ev.stopPropagation();setMode(mode===k?'':k)};bar.appendChild(b)});
var undo=D.createElement('button');undo.textContent='↶ Undo';undo.onclick=function(){if(marks.length){marks.pop();render()}};bar.appendChild(undo);
var cnt=D.createElement('span');cnt.className='n';bar.appendChild(cnt);
var send=D.createElement('button');send.className='send';send.textContent='Send ✓';bar.appendChild(send);
var keepB=D.createElement('button');keepB.textContent='Keep reviewing';keepB.style.display='none';keepB.onclick=function(){after='keep';keepB.textContent='…'};bar.appendChild(keepB);
var closeB=D.createElement('button');closeB.textContent='✕ Close';closeB.style.display='none';closeB.style.background='#b91c1c';closeB.onclick=function(){after='close';closeB.textContent='Closing…'};bar.appendChild(closeB);
send.onclick=function(){if(sent)return;if(pending)savePending();setMode('');if(pick&&!seat){pkIn.value='';fillPick();pk.style.display='block';place();return}sent=true;send.textContent='Sending…';};
function place(){var v=W.visualViewport,s=sc(),ox=v?v.offsetLeft:0,oy=v?v.offsetTop:0,vw=v?v.width:innerWidth,vh=v?v.height:innerHeight,f=(14/s)+'px';
  bar.style.fontSize=f;pan.style.fontSize=f;hint.style.fontSize=f;
  bar.style.left=ox+'px';bar.style.width=vw+'px';var bh=bar.offsetHeight;bar.style.top=(oy+vh-bh)+'px';
  pan.style.left=(ox+8/s)+'px';pan.style.width=Math.min(vw-16/s,420/s)+'px';pan.style.top=(oy+vh-bh-8/s-pan.offsetHeight)+'px';
  hint.style.left=(ox+8/s)+'px';hint.style.top=(oy+8/s)+'px';
  pk.style.fontSize=f;pk.style.left=(ox+8/s)+'px';pk.style.width=Math.min(vw-16/s,420/s)+'px';pk.style.top=(oy+vh-bh-8/s-pk.offsetHeight)+'px'}
function setMode(m){mode=m;[].forEach.call(bar.querySelectorAll('button[data-k]'),function(b){b.classList.toggle('on',b.dataset.k===m)});
  layer.style.pointerEvents=m?'auto':'none';layer.style.touchAction=m?'none':'auto';
  hint.style.display=m?'block':'none';hint.textContent=m==='draw'?'Draw; tap ✏️ again to stop':m?('Tap the '+LBL[m].toLowerCase()+' problem'):'';place()}
function cssPath(e){if(!e||e.nodeType!==1)return '';if(e.id&&D.querySelectorAll('#'+CSS.escape(e.id)).length===1)return '#'+CSS.escape(e.id);
  var parts=[];while(e&&e.nodeType===1&&e!==D.body&&parts.length<7){var p=e.tagName.toLowerCase();
    if(e.id&&D.querySelectorAll('#'+CSS.escape(e.id)).length===1){parts.unshift('#'+CSS.escape(e.id));return parts.join(' > ')}
    var par=e.parentElement;if(par){var same=[].filter.call(par.children,function(c){return c.tagName===e.tagName});if(same.length>1)p+=':nth-of-type('+(same.indexOf(e)+1)+')'}
    parts.unshift(p);e=par}
  if(!parts.length)return 'body';return (e===D.body?'body > ':'')+parts.join(' > ')}
function vp(){var v=W.visualViewport;return {w:innerWidth,h:innerHeight,scrollX:scrollX,scrollY:scrollY,scale:sc(),vvW:v?v.width:innerWidth,vvH:v?v.height:innerHeight,dpr:W.devicePixelRatio}}
function render(){sizeLayer();[].slice.call(layer.querySelectorAll('.__pbrv_box')).forEach(function(n){n.remove()});while(svg.firstChild)svg.removeChild(svg.firstChild);
  marks.forEach(function(m,i){var c=COL[m.type]||'#dc2626';
    if(m.type==='draw'&&m.points){var pl=D.createElementNS(svgNS,'polyline');pl.setAttribute('points',m.points.map(function(p){return p[0]+','+p[1]}).join(' '));
      pl.setAttribute('fill','none');pl.setAttribute('stroke',c);pl.setAttribute('stroke-width',String(4/sc()));pl.setAttribute('stroke-linecap','round');pl.setAttribute('stroke-linejoin','round');svg.appendChild(pl)}
    var r=m.rect,b=D.createElement('div');b.className='__pbrv_box';
    b.style.cssText='position:absolute;box-sizing:border-box;pointer-events:none;left:'+r.x+'px;top:'+r.y+'px;width:'+r.w+'px;height:'+r.h+'px;'+(m.type==='draw'?'':'border:'+(3/sc())+'px solid '+c+';background:'+c+'14');
    var t=D.createElement('div');t.textContent=(i+1)+' '+LBL[m.type]+(m.comment?': '+m.comment.slice(0,60):'');
    t.style.cssText='position:absolute;left:0;top:0;transform:translateY(-100%);background:'+c+';color:#fff;font:'+(12/sc())+'px system-ui,sans-serif;padding:'+(1/sc())+'px '+(4/sc())+'px;white-space:nowrap;max-width:'+Math.max(r.w,200/sc())+'px;overflow:hidden;text-overflow:ellipsis';
    b.appendChild(t);layer.appendChild(b)});
  cnt.textContent=marks.length?marks.length+' mark'+(marks.length>1?'s':''):''}
function openPanel(m){pending=m;pan.querySelector('.t').textContent=(marks.length+1)+'. '+LBL[m.type]+(m.selector?' · '+m.selector.split(' > ').pop():'');
  ta.value=m.comment||'';ta.placeholder=m.type==='comment'?'Your comment':'What is wrong here? (optional)';pan.style.display='block';place();setTimeout(function(){ta.focus()},50)}
function savePending(){if(!pending)return;pending.comment=ta.value.trim();marks.push(pending);pending=null;pan.style.display='none';ta.blur();render();place()}
pan.querySelector('.ok').onclick=savePending;
pan.querySelector('.del').onclick=function(){pending=null;pan.style.display='none';ta.blur();render()};
var stroke=null;
layer.addEventListener('pointerdown',function(e){if(!mode||sent)return;e.preventDefault();
  if(mode==='draw'){stroke={pts:[[e.pageX,e.pageY]],el:D.createElementNS(svgNS,'polyline')};stroke.el.setAttribute('fill','none');stroke.el.setAttribute('stroke',COL.draw);
    stroke.el.setAttribute('stroke-width',String(4/sc()));stroke.el.setAttribute('stroke-linecap','round');svg.appendChild(stroke.el);try{layer.setPointerCapture(e.pointerId)}catch(x){}}},{passive:false});
layer.addEventListener('pointermove',function(e){if(!stroke)return;e.preventDefault();var l=stroke.pts[stroke.pts.length-1];
  if(Math.abs(l[0]-e.pageX)+Math.abs(l[1]-e.pageY)>3/sc()){stroke.pts.push([Math.round(e.pageX),Math.round(e.pageY)]);stroke.el.setAttribute('points',stroke.pts.map(function(p){return p[0]+','+p[1]}).join(' '))}},{passive:false});
layer.addEventListener('pointerup',function(e){if(!mode||sent)return;e.preventDefault();
  if(mode==='draw'&&stroke){var xs=stroke.pts.map(function(p){return p[0]}),ys=stroke.pts.map(function(p){return p[1]});
    var x0=Math.min.apply(0,xs),y0=Math.min.apply(0,ys),x1=Math.max.apply(0,xs),y1=Math.max.apply(0,ys);
    var cx=(x0+x1)/2-scrollX,cy=(y0+y1)/2-scrollY;layer.style.pointerEvents='none';var under=D.elementFromPoint(cx,cy);layer.style.pointerEvents='auto';
    var m={type:'draw',points:stroke.pts,rect:{x:x0,y:y0,w:Math.max(1,x1-x0),h:Math.max(1,y1-y0)},selector:cssPath(under),tag:under?under.tagName.toLowerCase():'',text:under?(under.innerText||'').trim().slice(0,120):'',viewport:vp(),url:location.href,at:Date.now()};
    stroke.el.remove();stroke=null;openPanel(m);return}
  layer.style.pointerEvents='none';var el=D.elementFromPoint(e.clientX,e.clientY);layer.style.pointerEvents='auto';
  if(!el||el===host)return;var r=el.getBoundingClientRect(),cs=getComputedStyle(el);
  var m2={type:mode,rect:{x:Math.round(r.left+scrollX),y:Math.round(r.top+scrollY),w:Math.round(r.width),h:Math.round(r.height)},selector:cssPath(el),tag:el.tagName.toLowerCase(),
    text:(el.innerText||el.value||el.alt||'').trim().slice(0,120),tap:{x:Math.round(e.pageX),y:Math.round(e.pageY)},
    style:{color:cs.color,background:cs.backgroundColor,font:cs.fontSize+' '+cs.fontWeight+' '+cs.fontFamily.split(',')[0],margin:cs.margin,padding:cs.padding,overflow:cs.overflow,textAlign:cs.textAlign,display:cs.display},
    overflowing:{x:el.scrollWidth>el.clientWidth+1,y:el.scrollHeight>el.clientHeight+1},viewport:vp(),url:location.href,at:Date.now()};
  setMode('');openPanel(m2)},{passive:false});
if(W.visualViewport){W.visualViewport.addEventListener('resize',place);W.visualViewport.addEventListener('scroll',place)}
W.addEventListener('resize',function(){sizeLayer();place()});
(D.body||D.documentElement).appendChild(layer);(D.body||D.documentElement).appendChild(host);
render();place();setTimeout(place,300);
window.__pbReview={alive:true,
  state:function(){return JSON.stringify({marks:marks,sent:sent,seat:seat,after:after,url:location.href,title:D.title,pending:!!pending})},
  capture:function(on){host.style.display=on?'none':'';return docH()+','+innerHeight+','+innerWidth},
  done:function(msg){send.textContent=msg||'Sent ✓';send.style.marginLeft='0';bar.style.background='rgba(22,101,52,.95)';
    [].forEach.call(bar.querySelectorAll('button[data-k]'),function(b){b.style.display='none'});undo.style.display='none';cnt.style.display='none';
    keepB.textContent='Keep reviewing';closeB.textContent='✕ Close';keepB.style.display='';closeB.style.display='';closeB.style.marginLeft='auto';place()},
  reset:function(to){marks=[];sent=false;after='';seat=to||seat;pending=null;pan.style.display='none';pk.style.display='none';
    [].forEach.call(bar.querySelectorAll('button[data-k]'),function(b){b.style.display=''});undo.style.display='';cnt.style.display='';
    keepB.style.display='none';closeB.style.display='none';send.style.marginLeft='';bar.style.background='';send.textContent=seat?'Send ✓ to '+seat:'Send ✓';render();place()},
  reopen:function(){sent=false;send.textContent='Send ✓'}};
return 'injected';
})`;
