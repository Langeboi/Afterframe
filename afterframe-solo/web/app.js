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
 stories:'M4 4h16v13H4z M4 14l5-5 4 4 2-2 5 5 M15.5 8h.2 M8 21h8',
 plus:'M12 5v14M5 12h14',
 logs:'M3 12h4l3-9 4 18 3-9h4',
 system:'M3 3h18v7H3z M3 14h18v7H3z M7 6.5h.2M7 17.5h.2',
 cpu:'M5 5h14v14H5z M9 9h6v6H9z M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3',
 pause:'M8 5v14M16 5v14', play:'M6 4l13 8-13 8z',
 arrow:'M4 12h16M14 6l6 6-6 6', next:'M9 6l6 6-6 6', close:'M6 6l12 12M18 6L6 18',
 download:'M4 15v5h16v-5M12 3v12M7 10l5 5 5-5',
 youtube:'M2 12Q2 5 5 5H19Q22 5 22 12T19 19H5Q2 19 2 12Z M10 9l5 3-5 3z',
 search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
 folder:'M2 6q0-2 2-2h6l2 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2Z',
 refresh:'M20 5v6h-6 M4 19v-6h6 M20 11a8 8 0 0 0-15-3M4 13a8 8 0 0 0 15 3',
 trash:'M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3',
 check:'M5 12l5 5 9-10',
 up:'M12 20V5M6 11l6-6 6 6', down:'M12 4v15M6 13l6 6 6-6', top:'M5 4h14M12 21V9M6 14l6-6 6 6'
};
function icon(name,size=18){
 return '<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[name]+'"/></svg>';
}
const pages={overview:['Overview','Local processing, clips and uploads.'],queue:['Media queue','Open a series to manage episodes, restart a show or redo individual Shorts.'],shorts:['Shorts library','Preview finished clips and their YouTube metadata.'],stories:['Stories','Long narrated videos, from idea to finished file.'],youtube:['YouTube','Manage your channels, publishing mode and video defaults.'],logs:['Activity logs','Inspect recent events on this server. Times are local to this browser.'],system:['System','Monitor the server and configure how new episodes are processed.']};
let state,events=[],page,frozen=false,loading=false,failed=false,again=false;
const fmt=(n)=>Number(n).toLocaleString();
const time=ts=>new Date(ts*1000).toLocaleTimeString('en-GB');
const bytes=b=>(b/1073741824).toFixed(1)+' GiB';
function age(ts){
 if(!ts)return 'No heartbeat yet';
 const s=Math.max(0,Math.floor(state.now-ts));
 return s<60?s+'s ago':s<3600?Math.floor(s/60)+'m ago':s<86400?Math.floor(s/3600)+'h ago':Math.floor(s/86400)+'d ago';
}
// "qwen3:4b" -> "Qwen 3 · 4B", "qwen3:30b-a3b" -> "Qwen 3 · 30B MoE". Other names pass through.
function modelName(m){
 const q=String(m||'').match(/^qwen([\d.]+):([\d.]+)b(-a[\d.]+b)?$/i);
 return q?'Qwen '+q[1]+' · '+q[2].toUpperCase()+'B'+(q[3]?' MoE':''):String(m||'');
}
// Models bigger than a 6 GB card. Ollama runs the part that does not fit from system RAM.
const LARGE_MODELS=['qwen3:14b','qwen3:30b-a3b','qwen3:32b'];
function modelLabel(m){return modelName(m)+(LARGE_MODELS.includes(m)?' · uses system RAM, slower':'')}
// Options for a model picker whose "auto" entry names what Automatic resolves to right now.
function modelOptions(list,auto,name=modelLabel){
 return Object.fromEntries(list.map(m=>[m,m==='auto'?(auto?'Automatic · '+name(auto):'Automatic'):name(m)]));
}
function pill(text,style=''){return '<span class="pill '+style+'"><i class="dot"></i>'+esc(text)+'</span>'}
function title(name){return esc(titlePlain(name))}
function titlePlain(name){return name.replace(/\.[^.]+$/,'').replace(/[._]/g,' ').replace(/(S\d+E\d+).*/i,' · $1')}
function poster(j){
 if(j.poster)return '<img class="poster" loading="lazy" src="/preview/'+j.key+'/0" alt="">';
 let seed=0;
 for(const c of j.source.split(/S\d+E/i)[0])seed=(seed*31+c.charCodeAt(0))>>>0;
 const art=j.kind==='news'?'chip':['coast','city','lake','skyline'][seed>>>30];
 return '<img class="poster" loading="lazy" src="/cover-'+art+'.webp" alt="">';
}
function link(target,label){return '<a class="link" href="#'+target+'">'+label+icon('arrow',15)+'</a>'}
function head(text,extra=''){return '<div class="head"><h2>'+esc(text)+'</h2>'+extra+'</div>'}
function empty(kind,a,b){return '<div class="empty">'+icon(kind,28)+'<b>'+esc(a)+'</b>'+esc(b)+'</div>'}
function toggle(k){
 const paused=state.paused[k],text=paused?'Resume':'Pause';
 return '<button data-toggle="'+k+'" class="'+(k==='processing'?'primary':'')+'">'+icon(paused?'play':'pause',16)+text+' '+k+'</button>';
}
function host(key){
 const h=state.nodes[key];
 const bar=(label,value,total,color)=>'<div class="resource"><div class="between"><b>'+label+'</b><span>'+esc(value)+'</span></div><progress class="'+color+'" aria-label="'+label+'" value="'+Number(total)+'" max="100"></progress></div>';
 const row=(label,value)=>'<div class="between config"><span>'+label+'</span><b>'+esc(value)+'</b></div>';
 const encoder=h.encoder?.startsWith('/dev/dri/')?'VAAPI · '+h.encoder.split('/').pop():h.encoder;
 let detail='<div class="between"><h3>Local processor</h3>'+pill(h.online?'Online':h.ts?'Stale':'Unknown',h.online?'good':h.ts?'bad':'')+'</div>';
 if(h.online){
   detail+=row('Stage',h.stage+(h.percent!=null?' · '+h.percent+'%':''));
   if(h.cpu!=null)detail+=bar("Host CPU load",h.cpu+"%",h.cpu,"amber");
   if(h.memory)detail+=bar('Memory', (h.available/1024).toFixed(1)+' of '+(h.memory/1024).toFixed(1)+' GiB available',100-100*h.available/h.memory,'blue');
   if(h.gpu_name&&h.utilization!=null)detail+=bar(esc(h.gpu_name),h.utilization+'%',h.utilization,'mint');
   if(h.disk_total)detail+=bar('Storage',bytes(h.free)+' available',100-100*h.free/h.disk_total,'violet');
   detail+=row('CPU threads',h.threads)+row('Encoder',encoder)+row('Transcription', (h.speech||'')+' · '+(h.device||'').toUpperCase())+row('Ranking model',h.llm?modelName(h.llm)+(state.settings.processing.model==='auto'?' · automatic':''):'Dialogue rules only')+
     (h.ranking&&h.ranking!==h.llm?row('Last ranked with',modelName(h.ranking)):'');
   if(h.gpu_total)detail+=row('GPU memory',h.gpu_free+' MiB free');
 }
 return '<div class="host">'+detail+'<small>Heartbeat · '+age(h.ts)+'</small></div>';
}
function allClips(){
 return state.jobs.flatMap(j=>j.clips.map(c=>({j,c})));
}
// Library selection for deleting several Shorts at once. null when not selecting.
let picking=null;
const deletable=c=>c.status!=='Check Studio';
const scoreLabel=c=>Number.isFinite(c.score)?' · Score '+c.score:'';
const byScore=(a,b)=>(Number.isFinite(b.score)?b.score:-1)-(Number.isFinite(a.score)?a.score:-1);
function card({j,c}){
 const art=c.poster?'<img loading="lazy" src="/preview/'+j.key+'/'+c.index+'" alt="">':poster(j);
 const id=j.key+'/'+c.index;
 if(picking&&page==='shorts'){
    const on=picking.has(id);
    return '<button class="clip pick'+(on?' picked':'')+'" data-pick="'+id+'" aria-pressed="'+on+'" '+(deletable(c)?'':'disabled title="Check YouTube Studio first"')+'><div class="cover">'+art+
    '<span class="tick">'+(on?icon('check',18):'')+'</span><span class="duration">'+Math.floor(c.seconds/60)+':'+String(Math.floor(c.seconds%60)).padStart(2,'0')+'</span></div>'+
    '<div class="caption"><b>'+esc(c.title.split(' | ')[0])+'</b><small>'+esc(nameOf(j))+scoreLabel(c)+'</small>'+pill(c.status,c.status==='Uploaded'?'good':c.status==='Local'?'':'wait')+'</div></button>';
 }
 return '<button class="clip" data-clip="'+j.key+':'+c.index+'"><div class="cover">'+art+
 '<span class="play">'+icon('play',22)+'</span><span class="duration">'+Math.floor(c.seconds/60)+':'+String(Math.floor(c.seconds%60)).padStart(2,'0')+'</span></div>'+
 '<div class="caption"><b>'+esc(c.title.split(' | ')[0])+'</b><small>'+esc(nameOf(j))+(page==='shorts'?scoreLabel(c):'')+'</small>'+clipTime(c)+
 (page==='shorts'?pill(c.status,c.status==='Uploaded'?'good':c.status==='Local'?'':'wait'):'')+'</div></button>';
}
function shelf(){
 const recent=allClips().slice(0,5);
 if(!recent.length)return '';
 return '<section class="shelf">'+head('Latest shorts',link('shorts','Open library'))+'<div class="cards">'+recent.map(card).join('')+'</div></section>';
}
function shown(){
 return state.jobs.filter(typeMatch).map(j=>({j,items:j.clips.filter(c=>(!$('visibility').value||$('visibility').value===c.status)&&matching([j.source,j.label,j.key,c]))}));
}
function learning(){
 const t=state.settings.taste;
 if(!t||!(t.counts.kept+t.counts.deleted))return '<small>Delete reasons and manual uploads teach the scene picker what you like.</small>';
 const base=state.settings.processing.score;
 return '<small>Learning from '+t.counts.kept+' uploaded and '+t.counts.deleted+' deleted Shorts'+
   (t.score!==base?' · minimum score '+base+' → '+t.score:'')+'</small>';
}
function queuedId(id){
 const [k,n]=id.split('/');
 return state.jobs.find(j=>j.key===k)?.clips.find(c=>c.index===Number(n))?.status==='Queued';
}
function pickBar(){
 if(!picking)return '<div class="pickBar"><button data-pick-mode="1">'+icon('check',16)+'Select Shorts</button>'+(state.uploadOrder?.titles.length>1?link('youtube','Change upload order'):'')+learning()+'</div>';
 const n=picking.size;
 return '<div class="pickBar active"><b>'+n+' selected</b><button data-pick-all="1">Select all shown</button>'+
   (n?'<button data-pick-none="1">Clear</button>':'')+
   '<button data-pick-queue="1" '+(n?'':'disabled')+'>'+icon('youtube',16)+'Add to upload queue</button>'+
   ([...picking].some(queuedId)?'<button data-pick-unqueue="1">Remove from queue</button>':'')+
   '<button data-pick-download="1" '+(n?'':'disabled')+'>'+icon('download',16)+'Download '+(n||'')+'</button>'+
   '<button class="danger" data-pick-delete="1" '+(n?'':'disabled')+'>'+icon('trash',16)+'Delete '+(n||'')+'</button><button data-pick-mode="1">Done</button></div>';
}
// Season and episode as a sortable pair, so a series reads in watching order.
function episodeOrder(j){
 const m=/S(\d+)E(\d+)/i.exec(j.source||'');
 return m?[Number(m[1]),Number(m[2])]:[Infinity,Infinity];
}
function bySeries(list){
 const groups=new Map();
 for(const {j,items} of list){
    const id=j.series?'s:'+j.series.id:'j:'+j.key;
    if(!groups.has(id))groups.set(id,{label:j.series?j.series.label:nameOf(j),episodes:[]});
    if(items.length)groups.get(id).episodes.push({j,items});
 }
 return [...groups.values()].filter(g=>g.episodes.length).map(g=>{
    g.episodes.sort((a,b)=>{
      const [x,y]=[episodeOrder(a.j),episodeOrder(b.j)];
      return x[0]-y[0]||x[1]-y[1]||(a.j.source||'').localeCompare(b.j.source||'')||(a.j.ts||0)-(b.j.ts||0);
    });
    return g;
 }).sort((a,b)=>a.label.localeCompare(b.label,undefined,{sensitivity:'base',numeric:true}));
}
function shortsSection(label,sub,noun,pairs){
 const ids=pairs.filter(({c})=>deletable(c)).map(({j,c})=>j.key+'/'+c.index);
 const all=picking&&ids.length&&ids.every(id=>picking.has(id));
 const extra='<small>'+sub+'</small>'+
   (picking&&ids.length?'<button class="link" data-pick-group="'+ids.join(' ')+'">'+(all?'Unselect':'Select')+' '+noun+'</button>':'');
 return pairs.length?'<section>'+head(label,extra)+'<div class="cards">'+pairs.map(card).join('')+'</div></section>':'';
}
function library(){
 const order=$('order').value,best=order==='score';
 const list=shown().map(({j,items})=>({j,items:best?[...items].sort(byScore):items}));
 if(best)list.sort((a,b)=>byScore(a.items[0]||{},b.items[0]||{}));
 const groups=order==='series'?bySeries(list).map(g=>{
    const pairs=g.episodes.flatMap(({j,items})=>items.map(c=>({j,c})));
    const sub=(g.episodes.length>1||g.episodes[0].j.series?g.episodes.length+' episode'+(g.episodes.length===1?'':'s')+' · ':'')+pairs.length+' Shorts';
    const j=g.episodes[0].j;
    return shortsSection(g.label,esc(sub),j.series?'series':j.kind==='movie'?'movie':'episode',pairs);
 }).join(''):list.map(({j,items})=>
    shortsSection(nameOf(j),esc(versionName(j))+' · '+items.length+' Shorts','episode',items.map(c=>({j,c})))).join('');
 return pickBar()+'<div class="library">'+(groups||empty('shorts','No matching shorts','Rendered clips appear here after verification.'))+'</div>';
}
function player(key,n){
 const j=state.jobs.find(j=>j.key===key),i=j?.clips.findIndex(c=>c.index===n);
 if(!j||i<0)return;
 const c=j.clips[i],next=j.clips[i+1],prev=j.clips[i-1];
 const nextBtn=(clip,text)=>clip?'<button data-clip="'+key+':'+clip.index+'">'+text+'</button>':'';
 showEditor(j,c,nextBtn(prev,'Previous')+nextBtn(next,'Next short'));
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
function meter(j){
 const n=Number(j.percent||0);
 const parts=[];
 if(j.window)parts.push('Dialogue window '+j.window+' of '+j.windows);
 if(j.speechPercent!=null)parts.push('Transcription '+j.speechPercent+'%');
 if(j.clip)parts.push('Short '+j.clip+' of '+j.total+' · '+(j.clipPercent||0)+'% of this Short');
 if(j.saved)parts.push(j.saved+' of '+j.total+' Shorts saved');
 if(j.frames)parts.push(fmt(j.frame)+' of '+fmt(j.frames)+' frames');
 if(j.stopped)parts.push('Stopped during '+(j.phase||j.stopped).toLowerCase());
 if(j.elapsed_s!=null||j.started&&!j.stopped)parts.push(secondsLabel(j.elapsed_s??Math.max(0,state.now-j.started))+' elapsed');
 return '<div class="jobMeter"><div class="between"><b>'+esc(j.stopped?'Failed':j.phase||j.stage)+'</b><strong>'+n+'%</strong></div>'+
 '<progress aria-label="Estimated progress" max="100" value="'+n+'"></progress><small>'+
 esc(parts.concat(n===100?[]:['Estimated progress']).join(' · '))+'</small></div>';
}
function syncInfo(s){
 if(!s)return '';
 const label={aligned:'Timing adjusted',checked:'Timing checked',review:'Review timing',unavailable:'Timing unchecked'};
 const parts=[label[s.status]||'Review captions'];
 if(s.coverage!=null)parts.push(s.matched+'/'+s.count+' words matched ('+s.coverage+'%)');
 if(s.shift_ms!=null)parts.push('Largest shift '+s.shift_ms+' ms');
 if(s.partial)parts.push(s.partial+' words corrected in matched passages');
 if(s.refined!=null)parts.push(s.refined+' words cross-checked');
 if(s.lead_ms!=null)parts.push('Caption lead '+s.lead_ms+' ms');
 if(s.audio_verified)parts.push('Final audio checked');
 if(s.reason)parts.push(s.reason);
 return '<small class="syncNote '+(['aligned','checked'].includes(s.status)&&!s.partial?'':'warnSync')+'">'+esc(parts.join(' · '))+'</small>';
}
function editInfo(c){
 const e=c.edit;
 if(!e)return '';
 const jump=(label,n)=>'<button type="button" data-seek="'+Number(n)+'">'+label+' · '+secondsLabel(n)+'</button>';
 const filters=(e.bleeps||[]).map(([a])=>jump('Bleep',a));
 const beats=Array.isArray(e.acts)&&e.acts.length?e.acts.map(([label,at])=>jump(esc(label),at)).join(''):
  jump('Opening',0)+jump(e.arc?'Setback':'Turn',e.turn)+jump(e.arc?'Payoff':'Closing line',e.payoff);
 const review=[];
 if(e.final_reason)review.push('Ranked #'+Number(e.final_rank||0)+' · '+e.final_reason);
 if(e.cut)review.push('Cut moved'+(e.cut.reason?' · '+e.cut.reason:''));
 if(e.complete===false)review.push('May lack a full setup or payoff');
 if(Array.isArray(e.captions_fixed)&&e.captions_fixed.length)review.push('Captions fixed · '+e.captions_fixed.map(([a,b])=>a+' → '+b).join(', '));
 return '<div class="editBeats">'+beats+'</div>'+(e.thread?'<small class="syncNote">Storyline · '+esc(e.thread)+'</small>':'')+
 review.map(x=>'<small class="syncNote">'+esc(x)+'</small>').join('')+
 (filters.length?'<div class="editBeats">'+filters.join('')+'</div>':'')+
 '<small class="syncNote">'+esc((e.editor==='rules'?'Dialogue rules':e.model?'Ranked by '+modelName(e.model):'Local model')+
 (e.arc?' · Story across '+Number(e.scenes||3)+' scenes'+(e.stitched?' · Stitched from the best scenes':''):'')+(e.visual?' · Frames and dialogue':'')+(e.context?' · Extra context for '+e.context:'')+(e.reframes?' · '+e.reframes+' framing cuts':'')+
 ' · '+secondsLabel(e.tail)+' after closing line'+(e.fade?' · '+esc(e.fade)+'s fade':'')+
 (e.soundtrack&&e.soundtrack!=='off'?' · Music · '+esc(e.soundtrack):'')+(e.cuts?' · '+e.cuts+' trims ('+secondsLabel(e.trim_s)+' removed)':''))+'</small>';
}
function status(j){
 const style=j.active?'busy':j.stage==='Complete'?'good':['Failed','Source missing'].includes(j.stage)?'bad':'';
 if(j.skipped)return pill('Removed')+(j.stage==='Failed'?pill('Failed','bad'):'');
 if(j.active||j.percent>0&&j.percent<100)return '<div class="jobCompact"><b>'+esc(j.stage==='Failed'?j.stage:j.phase||j.stage)+' · '+Number(j.percent)+'%</b><progress aria-label="Estimated progress" max="100" value="'+Number(j.percent)+'"></progress></div>';
 return pill(j.stage+(j.percent===100?' · 100%':''),style);
}
function nameOf(j){return j.label||titlePlain(j.source)}
function typeMatch(j){return !$('mediaType').value||(j.kind||'tv')===$('mediaType').value}
function typeName(j){return ({news:'Tech news',movie:'Movie',twitch:'Online clip'})[j.kind]||'TV episode'}
function originName(k){return ({inbox:'Local inbox',movies:'Movie share',tv:'TV share'})[k]||'Inbox'}
function sources(){
 return '<section class="panel sourceStatus">'+head('Media sources','<small>Scanned '+age(state.scanned)+'</small>')+
   (state.sources||[]).map(r=>'<div class="between">'+icon('folder')+'<b>'+originName(r.origin)+'</b><small>'+fmt(r.count)+' files</small>'+
   pill(r.errors?'Read error':r.count?'Readable':'Empty',r.errors?'bad':r.count?'good':'')+'</div>').join('')+'</section>';
}
function mediaInfo(j){
 const details=[originName(j.origin),typeName(j)];
 if(j.date)details.push(j.basis+' · '+j.date);
 if(j.transcript)details.push('Captions · '+j.transcript);
 return '<p>'+details.map(esc).join(' &nbsp; / &nbsp; ')+'</p>';
}
const queueSize=100;
let queuePage=0,folderId='',showRemoved=false;
function queueRows(jobs){
 const folders=new Map(),rows=[];
 for(const j of jobs){
    if(!j.series){rows.push(j);continue}
    const id=j.series.id;
    if(!folders.has(id)){
       const folder={...j,folder:true,label:j.series.label,episodes:0,sources:new Set(),waiting:0,seasons:new Set(),clips:[]};
       folders.set(id,folder);
       rows.push(folder);
    }
    const group=folders.get(id);
    group.sources.add(sourceId(j));
    group.episodes=group.sources.size;
    if(canPrioritize(j)&&!group.waitKey)group.waitKey=j.key;
    if(j.runFirst)group.runFirst=true;
    if(j.upNext)group.upNext=Math.min(group.upNext||Infinity,j.upNext);
    if(j.stage==='Failed')group.failures=(group.failures||0)+1;
    if(j.priority?.[1])group.seasons.add(j.priority[1]);
    if(!['Complete','Archived'].includes(j.stage))group.waiting++;
    if(j.active)Object.assign(group,{active:true,stage:j.stage,phase:j.phase,percent:j.percent});
    group.clips.push(...j.clips);
 }
 return rows;
}
function seriesTime(id){
 const elapsed=state.seriesElapsed?.[id]||0;
 const running=state.jobs[0]?.active&&state.jobs[0].series?.id===id;
 const clock=running?' data-clock="'+Number(elapsed)+'"':'';
 return '<small class="seriesTime" title="Total processing time across episodes, excluding idle time">Series time · <span'+clock+'>'+secondsLabel(elapsed)+'</span></small>';
}
function chronological(a,b){
 const [day,s,e,m]=a.priority||[0,0,0,0], [day2,s2,e2,m2]=b.priority||[0,0,0,0];
 return Number(!s)-Number(!s2)||s-s2||e-e2||day-day2||m-m2||a.key.localeCompare(b.key);
}
function canPrioritize(j){
 return !j.skipped&&!j.active&&['Waiting','Render queued','Ranking queued','Analysis queued'].includes(j.stage);
}
function firstButton(j){
 if(j.skipped)return '';
 const key=j.folder?j.waitKey:j.kind==='movie'&&canPrioritize(j)?j.key:'';
 if(!key)return '';
 const button=(mode,on,title,label)=>'<button class="folderAction firstAction" data-first="'+key+'" data-mode="'+mode+
   '" aria-pressed="'+on+'" title="'+title+'">'+label+'</button>';
 if(j.runFirst)return button('first',true,'Return to normal queue order','First · Undo');
 const first=button('first',false,'Start this title now. Active work pauses at its next safe point and resumes later','Run first');
 if(j.upNext)return first+button('next',true,'Take this title out of Up next','Up next '+j.upNext+' · Undo');
 return first+button('next',false,'Add this title to the end of Up next, after any Run first title','Add to Up next');
}
function folderRow(j){
 const count=j.seasons.size;
 const sub=j.episodes+' episode'+(j.episodes===1?'':'s')+(count?' · '+count+' season'+(count===1?'':'s'):'')+(j.waiting&& !j.series.skipped?' · '+j.waiting+' unfinished':'');
 const activity=j.active?status(j):j.series.skipped?pill('Skipped'):j.failures?pill(j.failures+' failed','bad'):
    j.runFirst?pill('Run first','busy'):j.upNext?pill('Up next '+j.upNext,'busy'):j.waiting?pill('In queue'):pill('Complete','good');
 return '<tr><td><button class="episode" data-folder="'+j.series.id+'"><i class="folderIcon">'+icon('folder',24)+'</i><span><b>'+esc(j.label)+'</b><small>'+sub+'</small>'+seriesTime(j.series.id)+'</span></button></td>'+
 '<td><div class="queueActions">'+activity+'</div>'+'</td><td>'+j.clips.length+'</td><td><button class="icon" aria-label="Manage series" title="Manage series" data-folder="'+j.series.id+'">'+icon('next')+'</button></td></tr>';
}
function queueTable(){
 if(folderId)return seriesPanel();
 const source=showRemoved?(state.removed||[]):state.jobs;
 const list=queueRows(source.filter(j=>typeMatch(j)&&matching(j)));
 const pages=Math.ceil(list.length/queueSize);
 queuePage=Math.max(0,Math.min(queuePage,pages-1));
 const start=queuePage*queueSize;
 const controls=pages<=1?'':'<div class="line pager">'+
   '<button class="icon" data-queue-page="'+(queuePage-1)+'" aria-label="Previous page" '+(queuePage?'':'disabled')+'>'+icon('next',16)+'</button>'+
   '<small>'+(queuePage+1)+' / '+pages+'</small>'+
   '<button class="icon" data-queue-page="'+(queuePage+1)+'" aria-label="Next page" '+(queuePage+1<pages?'':'disabled')+'>'+icon('next',16)+'</button></div>';
 const nav='<div class="queueNav">'+
   '<button data-removed="1">'+(showRemoved?'Back to queue':'Removed ('+(state.removed||[]).length+')')+'</button></div>';
 return nav+table(list.slice(start,start+queueSize),false,list.length,controls);
}
function table(list,summary,total=list.length,controls=''){
 return '<section class="panel">'+head(summary?'Media queue':fmt(total)+(total===1?' title':' titles'),summary?link('queue','View all'):controls)+
 (list.length?'<table><thead><tr><th>Title</th><th>Status</th><th>Shorts</th><th></th></tr></thead><tbody>'+list.map(j=>j.folder?folderRow(j):
 '<tr><td><button class="episode" data-episode="'+j.key+'">'+poster(j)+'<span><b>'+esc(nameOf(j))+'</b><small>'+typeName(j)+' · '+(j.duration?Math.round(j.duration/60)+' min · ':'')+esc(j.date||age(j.ts))+(j.redo?' · '+esc(versionName(j)):'')+(j.transcript?' · '+esc(j.transcript):'')+'</small></span></button></td><td><div class="queueActions">'+status(j)+firstButton(j)+'</div></td><td>'+(j.clip?j.clip+'/'+j.total:j.clips.length||'—')+'</td><td><button class="icon" aria-label="Inspect video" data-episode="'+j.key+'">'+icon('next')+'</button></td></tr>').join('')+'</tbody></table>':empty('queue',summary?'No videos yet':'No matching videos',summary?'Add a movie or episode to a connected source.':'Check your inbox or search.'))+'</section>';
}
function nodes(summary){
 return '<section class="panel nodes">'+head('Server health',summary?link('system','Details'):'')+Object.keys(state.nodes).map(host).join('')+'</section>';
}
function matching(obj){
 const q=$('query').value.toLowerCase().trim();
 return !q||JSON.stringify(obj).toLowerCase().includes(q);
}
let clockSync=0;
setInterval(()=>{
 for(const el of document.querySelectorAll('[data-clock]')){
   el.textContent=secondsLabel(Number(el.dataset.clock)+(performance.now()-clockSync)/1000);
 }
},1000);
function eventDetail(e){
 const parts=[e.label,e.stage,e.phase,e.percent!=null?e.percent+'%':'',
   e.window?'Window '+e.window+' / '+e.windows:'',e.reason||e.detail,e.hint,
   e.publisher,Array.isArray(e.publishers)?e.publishers.join(', '):'',
   Array.isArray(e.headlines)?e.headlines.join(' / '):'',e.model];
 for(const k of ['delay_min','attempt','official','articles','words','unpaced','rejected','candidates','suggestions','threshold','best_score','clips','exit','errno','http']){
   if(e[k]!=null)parts.push(k.replace('_',' ')+' '+e[k]);
 }
 return parts.filter(Boolean).join(' · ');
}
function eventDialog(e){
 dialog(e.message,'<p>'+esc(new Date(e.ts*1000).toLocaleString())+'</p><p>'+esc(eventDetail(e))+'</p><pre>'+esc(JSON.stringify(e,null,2))+'</pre>'+(/^[a-f0-9]{20}$/.test(e.job)?jobLink(e.job):''));
}
let knownErrors;
function notifyErrors(rows){
 const errors=rows.filter(e=>e.level==='error');
 const key=e=>[e.role,e.ts,e.job,e.message].join('|');
 const fresh=knownErrors?errors.filter(e=>!knownErrors.has(key(e))):[];
 knownErrors=new Set(errors.map(key));
 if(!fresh.length)return;
 const e=fresh[0],toast=$('toast');
 toast.innerHTML='<button class="toastBody"><b>'+esc(e.message)+(fresh.length>1?' +'+(fresh.length-1):'')+'</b><small>'+esc([e.error,eventDetail(e)].filter(Boolean).join(' · ')||e.role)+'</small><span>View details ›</span></button>'+
   '<button class="icon" aria-label="Dismiss error">'+icon('close',18)+'</button>';
 toast.hidden=false;
 toast.querySelector('.toastBody').onclick=()=>{toast.hidden=true;eventDialog(e)};
 toast.querySelector('.icon').onclick=()=>{toast.hidden=true};
 clearTimeout(toast.timer);
 toast.timer=setTimeout(()=>{toast.hidden=true},14000);
}
function journal(summary){
 const rows=events.map((e,i)=>({e,i})).filter(({e})=>summary||((!$('level').value||e.level===$('level').value)&&(!$('service').value||e.role===$('service').value)&&matching(e)));
 return '<section class="panel">'+head(summary?'Recent activity':fmt(rows.length)+(rows.length===1?' event':' events'),summary?link('logs','View logs'):'')+'<div class="events">'+
 (rows.length?rows.slice(0,summary?5:500).map(({e,i})=>'<button class="event" data-event="'+i+'"><time>'+time(e.ts)+'</time><span class="level '+esc(e.level)+'">'+esc(e.level)+'</span><span class="muted">'+esc(e.role)+'</span><span class="ellipsis'+(eventDetail(e)?' hasReason':'')+'">'+esc(e.message)+(e.clip?' · '+esc(e.clip)+(e.total?' / '+esc(e.total):''):'')+(e.error?' · '+esc(e.error):'')+(e.elapsed_s!=null?' · '+esc(e.elapsed_s)+'s':'')+(eventDetail(e)?'<small>'+esc(eventDetail(e))+'</small>':'')+'</span><code>'+esc(e.job?.slice(0,8)||'—')+'</code></button>').join(''):empty('logs','No events here','New matching events will appear automatically.'))+'</div>'+(rows.length>500?'<div class="head">Showing the latest 500 matches. Narrow your search to see older events.</div>':'')+'</section>';
}
function clips(j,items){
 return items.map(c=>'<button class="clip" data-clip="'+j.key+':'+c.index+'"><div class="tile">'+icon('play')+'</div><div><b>'+esc(c.title)+'</b><small>Cut '+c.index+' · '+Math.round(c.seconds)+'s</small>'+clipTime(c,true)+syncInfo(c.sync)+'</div>'+pill(c.status,c.status==='Uploaded'?'good':c.status==='Local'?'':'wait')+'</button>').join('');
}
function sourceControls(){
 const next=state.settings.next,job=next&&state.jobs.find(j=>j.key===next);
 const note=next?'Selected for the next available slot · '+(job?nameOf(job):'Waiting for source'):
   'Eligible videos run automatically. Select a title to make it next.';
 return '<div class="mediaRun"><strong>TV and movie Shorts</strong><p>'+esc(note)+'</p>'+
   (state.paused.processing?'<small>Resume processing to start.</small>':'')+
   '<div class="line">'+(next?'<button data-media-run="">Clear selection</button>':'')+'</div>'+
   '<div class="sourceCounts">'+(state.sources||[]).map(r=>
     pill(originName(r.origin)+' · '+(r.errors?'Read error':fmt(r.count)+' files'),r.errors?'bad':r.count?'good':'')).join('')+
     link('system','Check sources')+'</div><small>Library folders include subfolders. The inbox takes files at the top level. Newly detected files wait for copying to finish.</small></div>';
}
function system(){
 return '<div class="settings"><section class="panel">'+head('Dashboard access')+
 '<div class="between"><b>admin</b><button id="changePassword">Change password</button></div></section>'+sources()+nodes(false)+
 '<section class="panel">'+head('Finished Shorts')+'<div class="fields"><code class="outputPath">'+esc(state.settings.finishedDir)+'</code>'+
 '<small>To change the folder in Docker, set FINISHED_DIR in .env to an existing writable host folder and run python3 deploy.py up. Copy previous outputs first to keep them in the library.</small>'+
 '</div></section><div class="panel">'+head('Controls')+
 '<div class="between"><div><h3>Video processing</h3><p>Active work finishes before a pause.</p></div>'+toggle('processing')+'</div></div></div>';
}
function episodeBody(j){
    const next=state.settings.next===j.key;
    const canStart=!j.skipped&&!state.paused.processing&&!j.active&&j.kind!=='news'&&
      ['Waiting','Render queued','Ranking queued','Analysis queued'].includes(j.stage);
    const start=canStart?'<button class="primary" data-media-run="'+j.key+'" '+
      (next?'disabled':'')+'>'+icon('play',15)+(next?'Selected':'Make Shorts next')+'</button>':'';
    const remove=j.kind!=='news'&&!['Complete','Archived','Source missing'].includes(j.stage)?
       '<button data-'+(j.skipped==='series'?'group':'skip')+'="'+j.key+'">'+(j.skipped?'Restore '+j.skipped:'Remove from queue')+'</button>':'';
    return (j.active||j.percent>0&&j.percent<100?meter(j):status(j))+mediaInfo(j)+timing(j)+'<p>Job <code>'+j.key+'</code></p>'+(j.reason?'<pre>'+esc(j.reason)+'</pre>':'')+
    '<div class="line">'+firstButton(j)+start+remove+redoButton(j)+jobLink(j.key)+(j.retry&&!j.skipped?'<button data-retry="'+j.key+'">'+icon('refresh')+'Retry video</button>':'')+'</div>'+clips(j,j.clips);
}
function draw(){
 if(!state)return;
 const detail=$('mediaProgress');
 if(detail&&$('modal').open){
    const j=[...state.jobs,...(state.removed||[])].find(row=>row.key===detail.dataset.key);
    if(j){
       const html=episodeBody(j);
       if(html!==detail._body){detail.innerHTML=html;detail._body=html}
    }
 }
 $('alert').textContent=[(state.sources||[]).some(r=>r.errors)?'A media source reported read errors. Check the mounts in System.':'',state.settings.autopilot.stopped||'',state.mode==='autopilot'?'Autopilot is on · '+state.settings.youtube.privacy+' uploads for eligible Shorts.':'',failed?'Connection lost. Showing the last known state.':'',state.pending?'Transfer started or unconfirmed. Check YouTube Studio if it was interrupted.':'',state.paused.processing?'Processing paused. Active stages will finish.':''].filter(Boolean).join(' ');
 // Finished Shorts from removed features stay downloadable, so offer their filter only while some are left.
 for(const kind of ['twitch','news'])$('mediaType').querySelector('[value='+kind+']').hidden=!state.jobs.some(j=>j.kind===kind);
 const h=state.nodes.controller;
 $('hardware').textContent=hardwareName(h);
 if(page==='overview')$('subtitle').textContent=new Date(state.now*1000).toLocaleDateString('en-GB',{weekday:'long',day:'numeric',month:'long'});
 $('errors').classList.toggle('has-errors',events.some(e=>e.level==='error'));
 $('space').innerHTML=h.disk_total&&h.online?'<div class="left">'+icon('system',15)+'Output storage</div><progress aria-label="Output storage" max="'+Number(h.disk_total)+'" value="'+(h.disk_total-h.free)+'"></progress><small>'+bytes(h.free)+' available</small>':'';
 $('actions').innerHTML=page==='logs'||page==='system'?'<a href="/diagnostics" class="button">'+icon('download',16)+'Download diagnostics</a>':page==='youtube'?pill(state.mode==='autopilot'?'Autopilot on':'Manual only',state.mode==='autopilot'?'wait':'good'):page==='shorts'?link('youtube','YouTube settings'):toggle('processing');
 if(page==='youtube'||page==='system'){
   if(!$('settingsForm'))buildSettings();
   if(page==='system')$('health').innerHTML=system();
   if(page==='youtube')refreshMode();
   return;
 }
 if(page==='stories'){drawStories();return}
 const body=page==='overview'?overview():
 page==='queue'?(folderId?'':'<section class="panel runPanel">'+sourceControls()+'</section>')+queueTable():page==='logs'?journal(false):page==='system'?system():library();
 if(body!==$('content')._body){
    const scroll=$('episodeList')?.scrollTop;
    $('content').innerHTML=body;
    if(scroll&&$('episodeList'))$('episodeList').scrollTop=scroll;
    $('content')._body=body;
 }
}
function route(){
 queuePage=0;
 const [view,query]=location.hash.slice(1).split('?');
 $('content')._body=null;
 $('content').replaceChildren();
 page=Object.hasOwn(pages,view)?view:'overview';
 picking=null;
 const id=new URLSearchParams(query).get('series');
 folderId=page==='queue'&&/^[a-f0-9]{20}$/.test(id)?id:'';
 selectedSource=new URLSearchParams(query).get('source')||'';
 seasonFilter='';
 if(folderId)showRemoved=false;
 frozen=false;
 $('freeze').textContent='Freeze';
 $('query').value=new URLSearchParams(query).get('job')||'';
 $('service').value='';
 $('visibility').value=page==='shorts'&&new URLSearchParams(query).get('status')==='Local'?'Local':'';
 $('level').value=new URLSearchParams(query).get('errors')?'error':'';
 $('mediaType').value='';
 $('mediaType').hidden=!!folderId||!['queue','shorts'].includes(page);
 $('visibility').hidden=$('order').hidden=page!=='shorts';
 $('nav').innerHTML=Object.entries(pages).map(([k,[name]])=>(k==='overview'?'<label>Workspace</label>':k==='youtube'?'<label>Manage</label>':'')+'<a '+(page===k?'class="on" aria-current="page" ':'')+'href="#'+k+'">'+icon(k==='queue'?'folder':k==='logs'?'queue':k,19)+'<span class="full">'+name+'</span><span class="short">'+({overview:'Overview',queue:'Queue',shorts:'Shorts',stories:'Stories',youtube:'YouTube',logs:'Logs',system:'System'})[k]+'</span>'+'</a>').join('');
 $('heading').textContent=pages[page][0];
 document.title=pages[page][0]+' · Afterframe Solo';
 $('subtitle').textContent=pages[page][1];
 $('filters').hidden=!['queue','logs','shorts'].includes(page);
 $('query').placeholder=folderId?'Search this series…':page==='logs'?'Search messages, job IDs, errors…':'Search movies and shows…';
 for(const id of ['service','level','freeze'])$(id).hidden=page!=='logs';
 $('modal').close();
 if(page==='stories')openStories(new URLSearchParams(query));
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
async function update(fresh=false){
 if(passwordChanged)return;
 // A fresh refresh asked for during another one replaces it, so the view never
 // shows data read before a change such as a deletion.
 if(loading){again||=fresh;return}
 loading=true;
 try{
   const [s,e]=await Promise.all([request('/api/state'),request('/api/logs')]);
   if(again)return;
   state=s;
   clockSync=performance.now();
   if(!frozen)events=e;
   notifyErrors(e);
   failed=false;
   const online=s.nodes.controller.online;
   $('connection').innerHTML='<span class="'+(online?'online':'wait')+'"><i class="dot"></i>Server '+(online?'online':'offline')+'</span>';
   draw();
 }catch(err){
   failed=true;
   $('connection').textContent='Disconnected';
   $('alert').textContent='Cannot load live data. '+err.message+'. Retrying in 5s.';
 }finally{
   loading=false;
   if(again){again=false;update()}
 }
}
document.addEventListener('click',async ev=>{
 const b=ev.target.closest('button,a');
 if(!b)return;
 const d=b.dataset;
 if(d.seek!==undefined){
    const player=$('detail').querySelector('video');
    if(player)player.currentTime=Math.max(0,Number(d.seek)-.2);
    return;
 }
 if(d.close){
   $('modal').close();
   if(b.hash&&b.hash===location.hash)route();
 }
 if(d.redo){confirmRedo(b);return}
 if(d.pickMode){picking=picking?null:new Set();draw();return}
 if(d.pick){picking.has(d.pick)?picking.delete(d.pick):picking.add(d.pick);draw();return}
 if(d.pickGroup){
    const ids=d.pickGroup.split(' '),all=ids.every(id=>picking.has(id));
    for(const id of ids)all?picking.delete(id):picking.add(id);
    draw();return;
 }
 if(d.pickAll){
    for(const {j,items} of shown())for(const c of items.filter(deletable))picking.add(j.key+'/'+c.index);
    draw();return;
 }
 if(d.pickNone){picking.clear();draw();return}
 if(d.pickQueue||d.pickUnqueue){queueShorts([...picking],!!d.pickQueue);return}
 if(d.uploadMove){moveUpload(b);return}
 if(d.pickDownload){downloadShorts([...picking],b);return}
 if(d.pickDelete){deleteShorts([...picking],()=>{picking=null;draw()});return}
 if(d.trash){deleteShorts([d.trash]);return}
 if(d.source){selectedSource=d.source;draw();return}
 if(d.folder!==undefined){
    location.hash='queue'+(d.folder?'?series='+d.folder:'');
    return;
 }
 if(d.removed){
    showRemoved=!showRemoved;
    queuePage=0;
    $('query').value='';
    draw();
    return;
 }
 if(d.first){
    b.disabled=true;
    try{
       const clear=b.getAttribute('aria-pressed')==='true';
       await post('settings/run-first',{key:d.first,clear,mode:d.mode||'first'});
       if($('modal').open)$('modal').close();
       if(!clear)queuePage=0;
       await update();
    }catch(err){dialog('Queue priority','<p>'+esc(err.message)+'</p>')}
    finally{b.disabled=false}
    return;
 }
 if(d.group||d.skip){
    const j=[...state.jobs,...(state.removed||[])].find(row=>row.key===(d.group||d.skip));
    if(!j)return;
    const series=!!d.group,scope=series?'series':'video',op=(series?j.series.skipped:j.skipped)?'restore':'skip';
    const name=series?j.series.label:nameOf(j);
    const label=op==='restore'?'Restore '+scope:series?'Skip series':'Remove from queue';
    dialog(label+'?','<p><b>'+esc(name)+'</b></p><p>'+esc(op==='restore'?'This selection will be eligible for processing again.':
      (series?'Skip all unfinished seasons and future episodes of this show. ':'Remove this title until you restore it. ')+
      'Active work stops at the next checkpoint. Source files and finished Shorts stay in place.')+'</p>'+
      '<div class="line"><button data-close="1">Cancel</button><button id="confirmQueue" class="primary">'+label+'</button></div>');
    $('confirmQueue').onclick=async ev=>{
       ev.target.disabled=true;
       try{state.settings=await post('settings/'+op,{key:j.key,scope});$('modal').close();await update()}
       catch(err){dialog('Queue action failed','<p>'+esc(err.message)+'</p>')}
    };
    return;
 }
 if(d.queuePage!==undefined){
    queuePage=Number(d.queuePage);
    draw();
    return;
 }
 if(d.mediaRun!==undefined){
    b.disabled=true;
    try{
       state.settings=await post('settings/media-run',{target:d.mediaRun});
       $('modal').close();
       draw();
    }catch(err){dialog('Media queue','<p>'+esc(err.message)+'</p>')}
    finally{b.disabled=false}
    return;
 }
 if(d.episode){
    const j=[...state.jobs,...(state.removed||[])].find(j=>j.key===d.episode);
    dialog(nameOf(j),'<div id="mediaProgress" data-key="'+j.key+'">'+episodeBody(j)+'</div>');
 }
 if(d.event){
    eventDialog(events[+d.event]);
 }
 if(d.clip){
    const [key,n]=d.clip.split(':');
    player(key,Number(n));
 }
 if(d.toggle||d.retry){
   const path=d.toggle?d.toggle+'/'+(state.paused[d.toggle]?'resume':'pause'):'retry/'+d.retry;
   b.disabled=true;
   try{await request('/api/'+path,'POST');$('modal').close();await update()}
   catch(err){dialog('Action failed','<p>'+esc(err.message)+' · Check state and exchange permissions, then refresh.</p>')}
   finally{b.disabled=false}
 }
});
$('modal').addEventListener('close',()=>{$('detail').replaceChildren()});
$('glass').innerHTML=icon('search');
$('filters').addEventListener('input',()=>{queuePage=0;draw()});
$('freeze').onclick=()=>{frozen=!frozen;$('freeze').textContent=frozen?'Resume':'Freeze';if(!frozen)update()};
$('theme').onclick=()=>applyTheme(document.documentElement.dataset.theme==='dark'?'light':'dark');
applyTheme(localStorage.getItem('afterframe-theme')||'dark');
$('magnifier').innerHTML=icon('search',17);
$('find').onclick=palette;
$('errors').innerHTML=icon('bell',20);
$('errors').onclick=()=>{location.hash='logs?errors=1';route()};
document.addEventListener('keydown',e=>{
 // Delete key in the Short player opens the delete dialog.
 if(e.key==='Delete'&&$('modal').open&&$('deleteLocal')&&!$('deleteLocal').disabled&&!e.target.matches('input,select,textarea')){
   e.preventDefault();
   $('deleteLocal').click();
   return;
 }
 if(e.key==='/'&&!$('modal').open&&!e.target.matches('input,select,textarea')){
   e.preventDefault();
   palette();
 }
});
window.addEventListener('hashchange',route);
route();
update();
setInterval(()=>{if(!document.hidden)update()},5000);
