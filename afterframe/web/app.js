'use strict';
const $=id=>document.getElementById(id);
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths={
 sun:'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1 1M18 18l1 1M19 5l-1 1M6 18l-1 1',
 moon:'M20 14A9 9 0 0 1 10 3a9 9 0 1 0 10 11Z',
 bell:'M5 10a7 7 0 0 1 14 0v4l2 3H3l2-3z M10 20q2 2 4 0',
 overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 queue:'M8 5h13M8 12h13M8 19h13M3 5h.3M3 12h.3M3 19h.3',
 shorts:'M4 3h16v18H4z M10 8l6 4-6 4z M4 7h3M4 12h3M4 17h3',
 logs:'M3 12h4l3-9 4 18 3-9h4',
 system:'M3 3h18v7H3z M3 14h18v7H3z M7 6.5h.2M7 17.5h.2',
 cpu:'M5 5h14v14H5z M9 9h6v6H9z M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3',
 pause:'M8 5v14M16 5v14', play:'M6 4l13 8-13 8z',
 arrow:'M4 12h16M14 6l6 6-6 6', next:'M9 6l6 6-6 6', close:'M6 6l12 12M18 6L6 18',
 download:'M4 15v5h16v-5M12 3v12M7 10l5 5 5-5',
 youtube:'M2 12Q2 5 5 5H19Q22 5 22 12T19 19H5Q2 19 2 12Z M10 9l5 3-5 3z',
 search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
 folder:'M2 6q0-2 2-2h6l2 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2Z',
 refresh:'M20 5v6h-6 M4 19v-6h6 M20 11a8 8 0 0 0-15-3M4 13a8 8 0 0 0 15 3'
};
function icon(name,size=18){
 return '<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[name]+'"/></svg>';
}
const pages={overview:['Overview','Monitor your media, servers and uploads.'],queue:['Media queue','Newest releases first. Select a title to see its date source and captions.'],shorts:['Shorts library','Preview finished clips and their YouTube metadata.'],logs:['Activity logs','Inspect recent events across the three servers. Times are local to this browser.'],system:['System','Check server health and control processing and publishing.']};
let state,events=[],page,frozen=false,loading=false,failed=false;
const fmt=(n)=>Number(n).toLocaleString();
const time=ts=>new Date(ts*1000).toLocaleTimeString('en-GB');
const bytes=b=>(b/1073741824).toFixed(1)+' GiB';
function age(ts){
 if(!ts)return 'No heartbeat yet';
 const s=Math.max(0,Math.floor(state.now-ts));
 return s<60?s+'s ago':s<3600?Math.floor(s/60)+'m ago':s<86400?Math.floor(s/3600)+'h ago':Math.floor(s/86400)+'d ago';
}
function pill(text,style=''){return '<span class="pill '+style+'"><i class="dot"></i>'+esc(text)+'</span>'}
function title(name){return esc(titlePlain(name))}
function titlePlain(name){return name.replace(/\.[^.]+$/,'').replace(/[._]/g,' ').replace(/(S\d+E\d+).*/i,' · $1')}
function poster(j){
 if(j.poster)return '<img class="poster" loading="lazy" src="/preview/'+j.key+'/0" alt="">';
 let seed=0;
 for(const c of j.source.split(/S\d+E/i)[0])seed=(seed*31+c.charCodeAt(0))>>>0;
 const palette=[['#194453','#87bbbf','#f6d69d'],['#472f5e','#b68bc7','#ffd5c1'],['#442538','#dc7863','#ffdb84'],['#233454','#678cc1','#f5e3c2'],['#355444','#84bb97','#f6e8b3']];
 const [a,b,c]=palette[((seed^(seed>>>12))>>>0)%palette.length],x=12+(seed%34);
 return '<svg class="poster" viewBox="0 0 60 41" preserveAspectRatio="xMidYMid slice" aria-hidden="true"><rect width="60" height="41" fill="'+b+'"/><circle cx="'+x+'" cy="13" r="7" fill="'+c+'"/><path d="M0 25L16 9 39 27 51 18 60 31V41H0Z" fill="'+a+'" opacity=".6"/><path d="M0 34L19 25 27 28 45 14 60 23V41H0Z" fill="'+a+'"/></svg>';
}
function link(target,label){return '<a class="link" href="#'+target+'">'+label+icon('arrow',15)+'</a>'}
function head(text,extra=''){return '<div class="head"><h2>'+esc(text)+'</h2>'+extra+'</div>'}
function empty(kind,a,b){return '<div class="empty">'+icon(kind,28)+'<b>'+esc(a)+'</b>'+esc(b)+'</div>'}
function toggle(k){
 const paused=state.paused[k],text=paused?'Resume':'Pause';
 return '<button data-toggle="'+k+'" class="'+(k==='processing'?'primary':'')+'">'+icon(paused?'play':'pause',16)+text+' '+k+'</button>';
}
function spark(name,match){
 const bins=Array(24).fill(0);
 for(const e of events){
   const hour=Math.floor((state.now-e.ts)/3600);
   if(hour>=0&&hour<24&&match(e))bins[23-hour]++;
 }
 const max=Math.max(1,...bins);
 const heights=bins.map((n,i)=>[i*5,31-n*28/max]);
 let path='M0 '+heights[0][1];
 for(const [x,y] of heights.slice(1))path+=' C'+(x-2.5)+' '+heights[x/5-1][1]+' '+(x-2.5)+' '+y+' '+x+' '+y;
 return '<svg class="spark" viewBox="0 0 115 38" aria-label="Events per hour, last 24 hours"><title>Last 24 hours · '+bins.reduce((a,b)=>a+b,0)+' matching events in recent logs</title><defs><linearGradient id="'+name+'" x2="0%" y2="100%"><stop stop-color="currentColor" stop-opacity=".32"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs><path d="'+path+' V38 H0Z" fill="url(#'+name+')"/><path d="'+path+'" stroke="currentColor" stroke-width="1.8" fill="none"/></svg>';
}
function stat(label,value,note,art,color,target,match){
 return '<a href="#'+target+'" class="stat '+color+'"><div class="left">'+icon(art,18)+'<span class="label">'+label+'</span></div><div class="between"><strong>'+fmt(value)+'</strong>'+spark('plot'+art,match)+'</div><small>'+esc(note)+'</small></a>';
}
function metrics(){
 const jobs=state.jobs,clips=jobs.flatMap(j=>j.clips),failed=jobs.filter(j=>['Failed','Source missing'].includes(j.stage)).length;
 return '<div class="stats">'+stat('Videos',jobs.length,failed?failed+(failed===1?' needs attention':' need attention'):jobs.filter(j=>j.stage==='Complete').length+' completed','folder','blue','queue',e=>e.message==='Inbox file detected')+
 stat('Processing',jobs.filter(j=>j.active).length,jobs.filter(j=>j.stage.includes('queued')||j.stage==='Waiting').length+' queued','logs','violet','queue',e=>['Rendering','Transcribing','Ranking scenes','Extracting audio'].includes(e.message))+
 stat('Shorts created',clips.length,clips.filter(c=>c.status==='Local').length+' local only','shorts','mint','shorts',e=>e.message==='Clip verified')+
 stat('Uploaded',clips.filter(c=>c.status==='Uploaded').length,'Publishing '+state.mode,'youtube','rose','shorts',e=>e.message==='Upload confirmed')+'</div>';
}
function ring(value,label,tint){
 const pct=Math.min(100,Math.max(0,Number(value)||0));
 return '<div class="ring '+tint+'" aria-label="'+label+'"><svg viewBox="0 0 56 56"><circle cx="28" cy="28" r="24" fill="none" stroke="var(--track)" stroke-width="4"/><circle cx="28" cy="28" r="24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="4" pathLength="100" stroke-dasharray="'+pct+' 100" transform="rotate(-90 28 28)"/></svg><b>'+Math.round(pct)+'%</b></div>';
}
function host(key){
 const h=state.nodes[key],nas=key==='controller',rank=key==='ranker',j=state.jobs.find(j=>j.key===h.job);
 const label=rank?'Ranking GPU':'Speech GPU';
 const name={controller:'TrueNAS',speech:'Transcription',ranker:'Scene ranking',worker:'AI worker'}[key];
 const hardware=nas?esc(h.encoder||'Controller'):rank?'3700X · RTX 3080':key==='speech'?'5900X · RTX 2060':'Proxmox';
 const hasData=h.online&&(nas?h.disk_total>0&&h.free!=null:h.gpu?.length===4);
 let detail='',visual='<div class="tile">'+icon(nas?'system':'cpu',23)+'</div>';
 if(hasData){
   visual=nas?ring(100-100*h.free/h.disk_total,'Storage used','blue'):ring(h.gpu[0],label,rank?'mint':'violet');
   detail=nas?'Storage used · '+bytes(h.free)+' free':label+' · '+Number(h.gpu[1])+'°C';
 }
 if(h.online){
   if(!detail)detail=nas?'No disk reading':'GPU metrics unavailable';
   detail='<span>'+detail+'</span><p class="ellipsis">'+esc(h.stage)+(j?' · '+esc(nameOf(j)):'')+'</p>';
   if(!nas&&h.ollama_offline)detail+='<p class="danger">Ollama unreachable</p>';
   if(page==='system'){
     if(!nas&&h.gpu)detail+='<p>GPU memory · '+Number(h.gpu[2])+' / '+Number(h.gpu[3])+' MiB</p>';
     if(!nas&&h.vram!=null)detail+='<p>Ollama · '+(h.vram?bytes(h.vram)+' in VRAM':'No model loaded')+'</p>';
     if(!nas)detail+='<p>'+[h.speech?'Whisper '+esc(h.speech):'',esc(h.llm)].filter(Boolean).join(' · ')+'</p>';
   }
 }
 return '<div class="host"><div class="between"><div><h3>'+name+'</h3><small>'+hardware+'</small></div>'+pill(h.online?'Online':h.ts?'Stale':'Unknown',h.online?'good':h.ts?'bad':'')+'</div><div class="reading">'+visual+'<div>'+detail+'<small>Heartbeat · '+age(h.ts)+'</small></div></div></div>';
}
function allClips(){
 return state.jobs.flatMap(j=>j.clips.map(c=>({j,c})));
}
function card({j,c}){
 const art=c.poster?'<img loading="lazy" src="/preview/'+j.key+'/'+c.index+'" alt="">':poster(j);
 return '<button class="clip" data-clip="'+j.key+':'+c.index+'"><div class="cover">'+art+
 '<span class="play">'+icon('play',22)+'</span><span class="duration">0:'+String(Math.min(59,Math.floor(c.seconds))).padStart(2,'0')+'</span></div>'+
 '<div class="caption"><b>'+esc(c.title.split(' | ')[0])+'</b><small>'+esc(nameOf(j))+'</small>'+
 (page==='shorts'?pill(c.status,c.status==='Uploaded'?'good':c.status==='Local'?'':'wait'):'')+'</div></button>';
}
function shelf(){
 const recent=allClips().slice(0,5);
 if(!recent.length)return '';
 return '<section class="shelf">'+head('Latest shorts',link('shorts','Open library'))+'<div class="cards">'+recent.map(card).join('')+'</div></section>';
}
function library(){
 const groups=state.jobs.filter(typeMatch).map(j=>{
    const items=j.clips.filter(c=>(!$('visibility').value||$('visibility').value===c.status)&&matching([j.source,j.label,j.key,c]));
    return items.length?'<section>'+head(nameOf(j),'<small>'+items.length+' shorts</small>')+'<div class="cards">'+items.map(c=>card({j,c})).join('')+'</div></section>':'';
 }).join('');
 return '<div class="library">'+(groups||empty('shorts','No matching shorts','Rendered clips appear here after verification.'))+'</div>';
}
function player(key,n){
 const j=state.jobs.find(j=>j.key===key),c=j.clips[n-1];
 const next=j.clips[n],prev=j.clips[n-2];
 const nextBtn=(clip,text)=>clip?'<button data-clip="'+key+':'+clip.index+'">'+text+'</button>':'';
 dialog(c.title,'<div class="player"><video src="/video/'+key+'/'+n+'" controls playsinline preload="metadata"></video><div><h3>'+esc(nameOf(j))+'</h3>'+pill(c.status,c.status==='Uploaded'?'good':'')+'<p class="description">'+esc(c.description)+'</p><div class="line">'+jobLink(key)+'</div><div class="line">'+nextBtn(prev,'Previous')+nextBtn(next,'Next short')+'</div></div></div>');
 $('modal').classList.add('wide');
}
function applyTheme(name){
 document.documentElement.dataset.theme=name;
 $('theme').innerHTML=icon(name==='dark'?'sun':'moon',20);
 localStorage.setItem('afterframe-theme',name);
}
function palette(){
 if(!state)return;
 dialog('Search studio','<label class="search"><span>'+icon('search')+'</span><input id="lookup" autocomplete="off" placeholder="Movies, episodes, shorts or job IDs" aria-label="Search studio"></label><div id="matches"></div>');
 const input=$('lookup');
 input.oninput=()=>{
    const match=s=>s.toLowerCase().includes(input.value.toLowerCase().trim());
    const jobs=state.jobs.filter(j=>match(nameOf(j)+' '+j.source+' '+j.key)).slice(0,4);
    const cuts=allClips().filter(({j,c})=>match(c.title+' '+j.source)).slice(0,4);
    $('matches').innerHTML=jobs.map(j=>'<button class="result" data-episode="'+j.key+'">'+icon('queue')+esc(nameOf(j))+'</button>').join('')+
    cuts.map(({j,c})=>'<button class="result" data-clip="'+j.key+':'+c.index+'">'+icon('play')+esc(c.title)+'</button>').join('')+
    '<a class="result" data-close="1" href="#logs?job='+encodeURIComponent(input.value)+'">'+icon('logs')+'Search activity logs</a>';
 };
 input.onkeydown=e=>{if(e.key==='Enter')$('matches').firstElementChild.click()};
 input.oninput();
 input.focus();
}
function status(j){
 const style=j.active?'busy':j.stage==='Complete'?'good':['Failed','Source missing'].includes(j.stage)?'bad':'';
 return pill(j.stage,style);
}
function nameOf(j){return j.label||titlePlain(j.source)}
function typeMatch(j){return !$('mediaType').value||(j.kind||'tv')===$('mediaType').value}
function originName(k){return ({inbox:'Local inbox',movies:'Movie share',tv:'TV share'})[k]||'Inbox'}
function sources(){
 return '<section class="panel sourceStatus">'+head('Media sources','<small>Scanned '+age(state.scanned)+'</small>')+
   (state.sources||[]).map(r=>'<div class="between">'+icon('folder')+'<b>'+originName(r.origin)+'</b><small>'+fmt(r.count)+' files</small>'+
   pill(r.errors?'Read error':r.count?'Readable':'Empty',r.errors?'bad':r.count?'good':'')+'</div>').join('')+'</section>';
}
function mediaInfo(j){
 const details=[originName(j.origin),j.kind==='movie'?'Movie':'TV episode'];
 if(j.date)details.push(j.basis+' · '+j.date);
 if(j.transcript)details.push('Captions · '+j.transcript);
 return '<p>'+details.map(esc).join(' &nbsp; / &nbsp; ')+'</p>';
}
function table(list,summary){
 return '<section class="panel">'+head(summary?'Media queue':list.length+' videos',summary?link('queue','View all'):'')+
 (list.length?'<table><thead><tr><th>Title</th><th>Status</th><th>Shorts</th><th></th></tr></thead><tbody>'+list.map(j=>
 '<tr><td><button class="episode" data-episode="'+j.key+'">'+poster(j)+'<span><b>'+esc(nameOf(j))+'</b><small>'+(j.kind==='movie'?'Movie':'TV')+' · '+(j.duration?Math.round(j.duration/60)+' min · ':'')+esc(j.date||age(j.ts))+(j.transcript?' · '+esc(j.transcript):'')+'</small></span></button></td><td>'+status(j)+'</td><td>'+(j.clip?j.clip+'/'+j.total:j.clips.length||'—')+'</td><td><button class="icon" aria-label="Inspect video" data-episode="'+j.key+'">'+icon('next')+'</button></td></tr>').join('')+'</tbody></table>':empty('queue',summary?'No videos yet':'No matching videos',summary?'Add a movie or episode to a connected source.':'Check your inbox or search.'))+'</section>';
}
function nodes(summary){
 return '<section class="panel nodes">'+head('Server health',summary?link('system','Details'):'')+Object.keys(state.nodes).map(host).join('')+'</section>';
}
function matching(obj){return JSON.stringify(obj).toLowerCase().includes($('query').value.toLowerCase().trim())}
function journal(summary){
 const rows=events.map((e,i)=>({e,i})).filter(({e})=>summary||((!$('level').value||e.level===$('level').value)&&(!$('service').value||e.role===$('service').value)&&matching(e)));
 return '<section class="panel">'+head(summary?'Recent activity':rows.length+' events',summary?link('logs','View logs'):'')+'<div class="events">'+
 (rows.length?rows.slice(0,summary?5:500).map(({e,i})=>'<button class="event" data-event="'+i+'"><time>'+time(e.ts)+'</time><span class="level '+esc(e.level)+'">'+esc(e.level)+'</span><span class="muted">'+esc(e.role)+'</span><span class="ellipsis">'+esc(e.message)+(e.clip?' · '+esc(e.clip)+(e.total?' / '+esc(e.total):''):'')+(e.error?' · '+esc(e.error):'')+(e.elapsed_s!=null?' · '+esc(e.elapsed_s)+'s':'')+'</span><code>'+esc(e.job?.slice(0,8)||'—')+'</code></button>').join(''):empty('logs','No events here','New matching events will appear automatically.'))+'</div>'+(rows.length>500?'<div class="head">Showing the latest 500 matches. Narrow your search to see older events.</div>':'')+'</section>';
}
function clips(j,items){
 return items.map(c=>'<button class="clip" data-clip="'+j.key+':'+c.index+'"><div class="tile">'+icon('play')+'</div><div><b>'+esc(c.title)+'</b><small>Cut '+c.index+' · '+Math.round(c.seconds)+'s</small></div>'+pill(c.status,c.status==='Uploaded'?'good':c.status==='Local'?'':'wait')+'</button>').join('');
}
function system(){
 return '<div class="settings">'+sources()+nodes(false)+'<div class="panel">'+head('Controls')+
 ['processing','publishing'].map(k=>'<div class="between"><div><h3>'+(k==='processing'?'Video processing':'YouTube · '+esc(state.mode))+'</h3><p>'+(state.paused[k]?'Paused':k==='publishing'&&state.mode==='off'?'Disabled in configuration':'Enabled')+' · Active work finishes first.</p></div>'+toggle(k)+'</div>').join('')+'</div></div>';
}
function draw(){
 if(!state)return;
 $('alert').textContent=[(state.sources||[]).some(r=>r.errors)?'A media source reported read errors. Check the mounts in System.':'',failed?'Connection lost. Showing the last known state.':'',state.pending&&state.nodes.controller.stage!=='Uploading'?'Unconfirmed upload. Check YouTube Studio before resuming the queue.':'',state.paused.processing?'Processing paused. Active stages will finish.':'',state.paused.publishing?'Publishing paused.':''].filter(Boolean).join(' ');
 const h=state.nodes.controller;
 $('errors').classList.toggle('has-errors',events.some(e=>e.level==='error'));
 $('space').innerHTML=h.disk_total&&h.online?'<div class="left">'+icon('system',15)+'NAS storage</div><progress aria-label="NAS storage" max="'+Number(h.disk_total)+'" value="'+(h.disk_total-h.free)+'"></progress><small>'+bytes(h.free)+' available</small>':'';
 $('actions').innerHTML=page==='logs'||page==='system'?'<a href="/diagnostics" class="button">'+icon('download',16)+'Download diagnostics</a>':page==='shorts'?pill('YouTube · '+state.mode):toggle('processing');
 const body=page==='overview'?metrics()+shelf()+'<div class="grid">'+table(state.jobs.slice(0,6),true)+nodes(true)+'</div>'+journal(true):
 page==='queue'?table(state.jobs.filter(j=>typeMatch(j)&&matching(j)),false):page==='logs'?journal(false):page==='system'?system():library();
 if(body!==$('content')._body){
    $('content').innerHTML=body;
    $('content')._body=body;
 }
}
function route(){
 const [view,query]=location.hash.slice(1).split('?');
 page=Object.hasOwn(pages,view)?view:'overview';
 frozen=false;
 $('freeze').textContent='Freeze';
 $('query').value=new URLSearchParams(query).get('job')||'';
 $('visibility').value=$('service').value='';
 $('level').value=new URLSearchParams(query).get('errors')?'error':'';
 $('mediaType').value='';
 $('mediaType').hidden=!['queue','shorts'].includes(page);
 $('visibility').hidden=page!=='shorts';
 $('nav').innerHTML=Object.entries(pages).map(([k,[name]])=>(k==='overview'?'<label>Workspace</label>':k==='logs'?'<label>Operations</label>':'')+'<a class="'+(page===k?'on':'')+'" href="#'+k+'">'+icon(k,19)+'<span class="full">'+name+'</span><span class="short">'+({overview:'Overview',queue:'Queue',shorts:'Shorts',logs:'Logs',system:'System'})[k]+'</span>'+'</a>').join('');
 $('heading').textContent=pages[page][0];
 document.title=pages[page][0]+' · Afterframe';
 $('subtitle').textContent=pages[page][1];
 $('filters').hidden=!['queue','logs','shorts'].includes(page);
 $('query').placeholder=page==='logs'?'Search messages, job IDs, errors…':'Search movies and shows…';
 for(const id of ['service','level','freeze'])$(id).hidden=page!=='logs';
 $('modal').close();
 draw();
 window.scrollTo(0,0);
}
function dialog(label,html){
 $('modal').classList.remove('wide');
 $('detail').innerHTML='<div class="between"><h2>'+esc(label)+'</h2><button class="icon" aria-label="Close" data-close="1">'+icon('close',22)+'</button></div>'+html;
 if(!$('modal').open)$('modal').showModal();
}
function jobLink(id){return '<a class="link" href="#logs?job='+id+'" data-close="1">View video logs '+icon('arrow',15)+'</a>'}
async function request(path,method='GET'){
 const r=await fetch(path,{method,headers:{'X-Afterframe':'console'}});
 if(!r.ok)throw Error('HTTP '+r.status);
 return r.status===204?null:r.json();
}
async function update(){
 if(loading)return;
 loading=true;
 try{
   const [s,e]=await Promise.all([request('/api/state'),request('/api/logs')]);
   state=s;
   if(!frozen)events=e;
   failed=false;
   $('connection').innerHTML='<span class="online"><i class="dot"></i>Live</span><time>'+time(s.now)+'</time>';
   draw();
 }catch(err){
   failed=true;
   $('connection').textContent='Disconnected';
   $('alert').textContent='Cannot load live data. '+err.message+'. Retrying in 5s.';
 }finally{loading=false}
}
document.addEventListener('click',async ev=>{
 const b=ev.target.closest('button,a');
 if(!b)return;
 const d=b.dataset;
 if(d.close){
   $('modal').close();
   if(b.hash&&b.hash===location.hash)route();
 }
 if(d.episode){
    const j=state.jobs.find(j=>j.key===d.episode);
    dialog(nameOf(j),status(j)+mediaInfo(j)+'<p>Job <code>'+j.key+'</code></p>'+(j.reason?'<pre>'+esc(j.reason)+'</pre>':'')+
    '<div class="line">'+jobLink(j.key)+(j.retry?'<button data-retry="'+j.key+'">'+icon('refresh')+'Retry video</button>':'')+'</div>'+clips(j,j.clips));
 }
 if(d.event){
    const e=events[+d.event];
    dialog(e.message,'<p>'+esc(new Date(e.ts*1000).toLocaleString())+'</p><pre>'+esc(JSON.stringify(e,null,2))+'</pre>'+(/^[a-f0-9]{20}$/.test(e.job)?jobLink(e.job):''));
 }
 if(d.clip){
    const [key,n]=d.clip.split(':');
    player(key,Number(n));
 }
 if(d.toggle||d.retry){
   const path=d.toggle?d.toggle+'/'+(state.paused[d.toggle]?'resume':'pause'):'retry/'+d.retry;
   if(path==='publishing/resume'&&!confirm('Resume publishing under the current YouTube settings?'))return;
   b.disabled=true;
   try{await request('/api/'+path,'POST');$('modal').close();await update()}
   catch(err){dialog('Action failed','<p>'+esc(err.message)+' · Check state and exchange permissions, then refresh.</p>')}
   finally{b.disabled=false}
 }
});
$('modal').addEventListener('close',()=>{$('detail').replaceChildren()});
$('glass').innerHTML=icon('search');
$('filters').addEventListener('input',draw);
$('freeze').onclick=()=>{frozen=!frozen;$('freeze').textContent=frozen?'Resume':'Freeze';if(!frozen)update()};
$('theme').onclick=()=>applyTheme(document.documentElement.dataset.theme==='dark'?'light':'dark');
applyTheme(localStorage.getItem('afterframe-theme')||'dark');
$('magnifier').innerHTML=icon('search',17);
$('find').onclick=palette;
$('errors').innerHTML=icon('bell',20);
$('errors').onclick=()=>{location.hash='logs?errors=1';route()};
document.addEventListener('keydown',e=>{
 if(e.key==='/'&&!$('modal').open&&!e.target.matches('input,select')){
   e.preventDefault();
   palette();
 }
});
window.addEventListener('hashchange',route);
route();
update();
setInterval(()=>{if(!document.hidden)update()},5000);
