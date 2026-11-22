// Selector engine for the Playwright-compatible layer (sync_api.py). Runs in an isolated world; the page never sees it.
(chain=>{
const norm=s=>(s||'').replace(/[​­]/g,'').replace(/\s+/g,' ').trim();
const re=o=>new RegExp(o.src,o.flags);
const kids=e=>e.shadowRoot?[...e.shadowRoot.children,...e.children]:[...e.children];
const roots=r=>{const out=[r];const w=n=>{for(const e of n.querySelectorAll('*'))if(e.shadowRoot){out.push(e.shadowRoot);w(e.shadowRoot)}};if(r.shadowRoot){out.push(r.shadowRoot);w(r.shadowRoot)}w(r);return out};
const qsa=(r,s)=>roots(r).flatMap(x=>[...x.querySelectorAll(s)]);
const skip=e=>/^(SCRIPT|STYLE|NOSCRIPT|HEAD)$/.test(e.tagName)||!!(document.head&&document.head.contains(e));
const text=e=>{if(e.nodeType===3)return e.nodeValue;if(e.nodeType!==1&&e.nodeType!==11)return '';if(e.nodeType===1){if(skip(e))return '';if(e.tagName==='INPUT'&&/^(submit|button|reset)$/.test(e.type))return e.value}
 let s='';for(const c of e.childNodes)s+=text(c);if(e.shadowRoot)for(const c of e.shadowRoot.childNodes)s+=text(c);return s};
const visible=e=>{const st=getComputedStyle(e);if(st.visibility!=='visible')return false;if(st.display==='contents')return [...e.childNodes].some(c=>c.nodeType===1?visible(c):c.nodeType===3&&c.nodeValue.trim());const b=e.getBoundingClientRect();return b.width>0&&b.height>0};
const tmatch=m=>{if(m.re){const r=re(m.re);return s=>r.test(norm(s))}const v=norm(m.v);if(m.exact)return s=>norm(s)===v;const l=v.toLowerCase();return s=>norm(s).toLowerCase().includes(l)};
const parseText=v=>{v=v.trim();let m;if(m=/^\/(.*)\/([a-z]*)$/s.exec(v))return {re:{src:m[1],flags:m[2]}};if(m=/^(["'])(.*)\1$/s.exec(v))return {v:m[2],exact:true};return {v}};
const byText=(r,m)=>{const f=tmatch(m);return qsa(r,'*').filter(e=>!skip(e)&&f(text(e))&&!kids(e).some(c=>!skip(c)&&f(text(c))))};
// --- css with Playwright pseudo-classes
const splitTop=(s,sep)=>{const out=[];let d=0,q='',cur='';for(let i=0;i<s.length;i++){const c=s[i];if(q){cur+=c;if(c==='\\')cur+=s[++i]||'';else if(c===q)q='';continue}if(c==='"'||c==="'"){q=c;cur+=c;continue}if('([{'.includes(c))d++;if(')]}'.includes(c))d--;if(!d&&s.startsWith(sep,i)){out.push(cur);cur='';i+=sep.length-1;continue}cur+=c}out.push(cur);return out};
const PS=/:(has-text|text-is|text|visible)(?![\w-])/;
const findPseudo=s=>{let q='',d=0;for(let i=0;i<s.length;i++){const c=s[i];if(q){if(c==='\\')i++;else if(c===q)q='';continue}if(c==='"'||c==="'"){q=c;continue}if(c==='[')d++;if(c===']')d--;if(c===':'&&!d){const m=PS.exec(s.slice(i));if(m&&m.index===0)return [i,m[1],m[0].length]}}return null};
const cssOne=(r,s,first)=>{const p=findPseudo(s);if(!p){const t=s.trim();return t?qsa(r,t):[]}
 const [i,name,len]=p;let pre=s.slice(0,i),rest=s.slice(i+len),arg='';
 if(name!=='visible'&&rest[0]==='('){let d=0,q='',j=0;for(;j<rest.length;j++){const c=rest[j];if(q){if(c==='\\')j++;else if(c===q)q='';continue}if(c==='"'||c==="'")q=c;else if(c==='(')d++;else if(c===')'&&--d===0)break}arg=rest.slice(1,j).trim().replace(/^(["'])([\s\S]*)\1$/,'$2').replace(/\\(.)/g,'$1');rest=rest.slice(j+1)}
 const preT=/(^|[\s>+~])$/.test(pre)?pre+'*':pre;let els=qsa(r,preT.trim()||'*').filter(e=>!skip(e));
 return after(els,name,arg,rest)};
const flt=(els,name,arg)=>{if(name==='visible')return els.filter(visible);const f=tmatch({v:arg,exact:name==='text-is'});if(name==='has-text')return els.filter(e=>f(text(e)));return els.filter(e=>f(text(e))&&!kids(e).some(c=>f(text(c))))};
const after=(els,name,arg,rest)=>{els=flt(els,name,arg);if(!rest.trim())return els;
 if(/^[\s>+~]/.test(rest)){const p=findPseudo(rest);if(!p)return els.flatMap(e=>[...e.querySelectorAll(':scope'+rest)].concat(e.shadowRoot&&/^\s/.test(rest)?[...e.shadowRoot.querySelectorAll(rest.trim())]:[]));
  const m=/^\s*([>+~]?)\s*/.exec(rest);if(!m[1])return els.flatMap(e=>cssOne(e,rest.trim()));return els.flatMap(e=>[...e.querySelectorAll(':scope'+rest.slice(0,p[0]))]).filter(e=>true).flatMap(e=>after([e],p[1],'',rest.slice(p[0]+p[2])))}
 const p=findPseudo(rest);if(p&&p[0]===0){let r2=rest.slice(p[2]),a='';if(p[1]!=='visible'&&r2[0]==='('){const k=r2.indexOf(')');a=r2.slice(1,k).trim().replace(/^(["'])([\s\S]*)\1$/,'$2');r2=r2.slice(k+1)}return after(els,p[1],a,r2)}
 return els.filter(e=>{try{return e.matches('*'+rest)}catch(x){return false}})};
const css=(r,s)=>splitTop(s,',').flatMap(x=>cssOne(r,x.trim()));
// --- roles and names
const ROLE={button:'button,input[type=button],input[type=submit],input[type=reset],input[type=image],summary',link:'a[href],area[href]',textbox:'textarea,input:not([type]),input[type=text],input[type=email],input[type=tel],input[type=url]',searchbox:'input[type=search]',checkbox:'input[type=checkbox]',radio:'input[type=radio]',combobox:'select:not([multiple]):not([size]),input[list]',listbox:'select[multiple]',option:'option',heading:'h1,h2,h3,h4,h5,h6',img:'img,svg[role=img]',dialog:'dialog',row:'tr',cell:'td',columnheader:'th',table:'table',list:'ul,ol,menu',listitem:'li',navigation:'nav',main:'main',form:'form',article:'article',spinbutton:'input[type=number]',slider:'input[type=range]',tab:'x-none',menuitem:'x-none',switch:'x-none',region:'section[aria-label],section[aria-labelledby]',paragraph:'p',iframe:'iframe',separator:'hr',progressbar:'progress',group:'fieldset,details'};
const hidden=e=>{for(let n=e;n&&n.nodeType===1;n=n.parentElement||(n.getRootNode&&n.getRootNode().host)){if(n.getAttribute('aria-hidden')==='true')return true;const s=getComputedStyle(n);if(s.display==='none')return true}return getComputedStyle(e).visibility!=='visible'};
const byId=(e,id)=>(e.getRootNode().getElementById?e.getRootNode().getElementById(id):null)||document.getElementById(id);
const inner=n=>{if(n.nodeType===3)return n.nodeValue;if(n.nodeType!==1||skip(n))return '';if(n.getAttribute('aria-hidden')==='true')return '';const s=getComputedStyle(n);if(s.display==='none'||s.visibility==='hidden')return '';const al=norm(n.getAttribute('aria-label'));if(al)return ' '+al+' ';if(n.tagName==='IMG')return n.alt||'';if(n.tagName==='svg'||n.tagName==='SVG'){const t=n.querySelector(':scope>title');return t?t.textContent:''}if(/^(INPUT|TEXTAREA)$/.test(n.tagName))return n.value||'';
 const b=/^(block|flex|grid|table|list-item)/.test(s.display)?' ':'';let t='';for(const c of (n.shadowRoot||n).childNodes)t+=inner(c);return b+t+b};
const name=e=>{const lb=e.getAttribute('aria-labelledby');if(lb){const t=norm(lb.split(/\s+/).map(i=>byId(e,i)).filter(Boolean).map(x=>x.getAttribute('aria-label')||inner(x)||x.textContent).join(' '));if(t)return t}
 const al=norm(e.getAttribute('aria-label'));if(al)return al;
 if(/^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName)){if(/^(button|submit|reset)$/.test(e.type))return norm(e.value||({submit:'Submit',reset:'Reset'})[e.type]);const L=e.labels?[...e.labels]:[];if(L.length)return norm(L.map(l=>inner(l)).join(' '));return norm(e.title||e.placeholder)}
 if(e.tagName==='IMG')return norm(e.alt||e.title);
 let t='';for(const c of (e.shadowRoot||e).childNodes)t+=inner(c);return norm(t)||norm(e.title)};
const byRole=(r,m)=>{const im=ROLE[m.role];let els=qsa(r,`[role~="${m.role}"]`+(im?','+im:''));els=els.filter(e=>{const x=(e.getAttribute('role')||'').trim().split(/\s+/)[0];return x?x===m.role:true}).filter(e=>!hidden(e));if(m.name!=null||m.re){const f=tmatch({v:m.name,re:m.re,exact:m.exact});els=els.filter(e=>f(name(e)))}return els};
const byLabel=(r,m)=>{const f=tmatch(m);return qsa(r,'input,textarea,select,button,[aria-label],[aria-labelledby],[role]').filter(e=>(e.labels&&[...e.labels].some(l=>f(text(l))))||f(e.getAttribute('aria-label')||'\u0001')||(e.getAttribute('aria-labelledby')||'').split(/\s+/).some(i=>{const x=i&&byId(e,i);return x&&f(text(x))}))};
const byAttr=(r,m)=>{const f=tmatch(m);return qsa(r,'['+m.attr+']').filter(e=>f(e.getAttribute(m.attr)))};
const order=els=>[...new Set(els)].sort((a,b)=>a===b?0:(a.compareDocumentPosition(b)&4?-1:1));
const run=(scope,ch)=>{let cur=scope;
 for(const st of ch){let nx;
  if(st.k==='sel'){nx=cur;for(const p0 of splitTop(st.v,'>>')){const p=p0.trim();let m;
     if(m=/^text=([\s\S]*)$/.exec(p)){const t=parseText(m[1]);nx=order(nx.flatMap(r=>byText(r,t)))}
     else if(m=/^visible=(true|false)$/.exec(p)){nx=nx.filter(e=>visible(e)===(m[1]==='true'))}
     else if(m=/^nth=(-?\d+)$/.exec(p)){const e=nx.at(+m[1]);nx=e?[e]:[]}
     else if(m=/^xpath=([\s\S]*)$/.exec(p)||/^(\.?\/\/[\s\S]*)$/.exec(p)){nx=order(nx.flatMap(r=>{const it=document.evaluate(m[1].startsWith('/')?'.'+m[1]:m[1],r,null,7,null);return Array.from({length:it.snapshotLength},(_,i)=>it.snapshotItem(i))}))}
     else{const s=p.replace(/^css=/,'');nx=order(nx.flatMap(r=>css(r,s)))}}}
  else if(st.k==='text')nx=order(cur.flatMap(r=>byText(r,st)));
  else if(st.k==='role')nx=order(cur.flatMap(r=>byRole(r,st)));
  else if(st.k==='label')nx=order(cur.flatMap(r=>byLabel(r,st)));
  else if(st.k==='attr')nx=order(cur.flatMap(r=>byAttr(r,st)));
  else if(st.k==='filter'){nx=cur;if(st.hasText){const f=tmatch(st.hasText);nx=nx.filter(e=>f(text(e)))}if(st.hasNotText){const f=tmatch(st.hasNotText);nx=nx.filter(e=>!f(text(e)))}if(st.has)nx=nx.filter(e=>run([e],st.has).length);if(st.hasNot)nx=nx.filter(e=>!run([e],st.hasNot).length);if(st.visible!=null)nx=nx.filter(e=>visible(e)===st.visible)}
  else if(st.k==='nth'){const e=cur.at(st.i);nx=e?[e]:[]}
  else if(st.k==='or')nx=order(cur.concat(run([document],st.o)));
  cur=nx}
 return cur};
return {els:run([document],chain),visible,text,norm};
})
