'use strict';

function gpuName(h){
 return (h.gpu_name||'').replace(/^(NVIDIA )?(GeForce )?/i,'');
}
function hardwareName(h){
 if(h.gpu_name)return gpuName(h)+(h.gpu_total?' · '+Math.round(h.gpu_total/1024)+' GB':'');
 return h.threads?h.threads+' CPU threads':'System details';
}

function trend(id,points,label,scale){
 const max=scale||Math.max(1,...points);
 const step=110/Math.max(1,points.length-1);
 const xy=points.map((v,i)=>[2+step*i,34-30*Math.max(0,Math.min(v/max,1))]);
 const line=xy.map(pair=>pair.join(',')).join(' ');
 if(!points.length)return '';
 const [x,y]=xy.at(-1);
 return '<svg class="spark" viewBox="0 0 115 38" role="img" aria-label="'+esc(label)+'"><title>'+esc(label)+'</title>'+
   '<defs><linearGradient id="'+id+'" x2="0%" y2="100%"><stop stop-color="currentColor" stop-opacity=".24"/><stop offset="1" stop-color="currentColor" stop-opacity=".02"/></linearGradient></defs>'+
   '<polygon points="2,38 '+line+' '+x+',38" fill="url(#'+id+')"/><polyline points="'+line+'" stroke="currentColor" stroke-width="2" stroke-linejoin="round" fill="none"/>'+
   '<circle cx="'+x+'" cy="'+y+'" r="2" fill="currentColor"/></svg>';
}
function overviewStats(){
 const h=state.nodes.controller;
 const midnight=new Date(state.now*1000).setHours(0,0,0,0)/1000;
 const completed=Array(24).fill(0),review=Array(24).fill(0);
 let today=0,local=0;
 for(const j of state.jobs){
    if(!j.clips.length)continue;
    const available=j.clips.filter(c=>c.status==='Local').length;
    local+=available;
    if(j.ts>=midnight)today+=j.clips.length;
    const index=23-Math.floor((state.now-j.ts)/3600);
    if(index>=0&&index<24){
       completed[index]+=j.clips.length;
       review[index]+=available;
    }
 }
 function tile(name,value,href,kind,chart){
    return '<a href="#'+href+'" class="stat '+kind+'"><div class="label">'+esc(name)+'</div><div class="between"><strong>'+value+'</strong>'+chart+'</div></a>';
 }
 function load(label,value,index,color){
    const live=h.online&&Number.isFinite(value);
    const samples=(h.loadHistory||[]).map(row=>row[index]).filter(Number.isFinite);
    return tile(label,live?Math.round(value)+'%':'—','system',color,
      live?trend('load'+index,samples.length?samples:[value],'Recent load sampled every ten seconds',100):'<small>Unavailable</small>');
 }
 return '<div class="stats">'+
   tile('Shorts today',fmt(today),'shorts','blue',trend('completed',completed,'Shorts in completed batches per hour over the last 24 hours'))+
   tile('Ready for review',fmt(local),'shorts?status=Local','mint',trend('local',review,'Local Shorts by completion hour over the last 24 hours'))+
   load((gpuName(h)||'GPU')+' load',h.utilization,1,'violet')+load('CPU load',h.cpu,0,'amber')+'</div>';
}

function episodeName(j){
 const label=nameOf(j);
 const match=j.kind==='tv'&&label.match(/^(.+?)\s*[·-]?\s*(S\d+E\d+)$/i);
 return match?[match[1],match[2]]:[label,typeName(j)];
}
function liveWork(job,upcoming){
 const h=state.nodes.controller;
 const wrap=(extra,body)=>'<section class="panel currentWork">'+head('Now processing',extra)+body+'</section>';
 if(!job){
    const [label,detail]=!h.online?['Waiting for server','Check the controller heartbeat in System.']:
      state.paused.processing?['Processing paused','Resume processing to continue the queue.']:
      upcoming.length?['Waiting to start','The controller checks for work between jobs.']:
      state.jobs.some(canPrioritize)?['Checking new files','Waiting for source files to finish copying.']:
      ['Queue clear','New videos appear here when the next job begins.'];
    return wrap(link(h.online?'queue':'system',h.online?'Media queue':'System'),empty('play',label,detail));
 }
 const [name,code]=episodeName(job);
 const pct=Number(job.percent||0);
 const phase=(job.phase||job.stage)+(job.clip?' Short '+job.clip+' of '+job.total:'');
 const elapsed=job.elapsed_s??Math.max(0,state.now-job.started||0);
 const control='<button class="link" data-episode="'+job.key+'">'+({movie:'Movie',twitch:'Clip'}[job.kind]||'Episode')+' controls'+icon('arrow',15)+'</button>';
 return wrap(control,'<div class="feature">'+poster(job)+'<div class="workInfo"><h3 title="'+esc(name)+'">'+esc(name)+'</h3>'+
    '<p>'+esc(code)+' &nbsp;·&nbsp; '+esc(phase)+'</p><progress aria-label="Estimated progress" max="100" value="'+pct+'"></progress>'+
    '<div class="between"><b>'+pct+'%</b><small>Elapsed &nbsp;<span data-clock="'+elapsed+'">'+secondsLabel(elapsed)+'</span></small></div></div></div>');
}

function durationLabel(seconds){
 const mins=Math.round(seconds/60);
 return mins<60?mins+' min':Math.floor(mins/60)+'h '+mins%60+'m';
}
function upcomingPanel(upcoming){
 const rows=upcoming.map((j,i)=>{
    const [name,code]=episodeName(j);
    const subtitle=[code,j.duration?durationLabel(j.duration):'',j.redo?'Redo':''].filter(Boolean).join(' · ');
    const status=state.paused.processing?'Paused':state.settings.next===j.key?'Selected':j.runFirst?'Run first':j.upNext?'Up next '+j.upNext:i?'Waiting':'Up next';
    return '<button class="nextJob" data-episode="'+j.key+'">'+poster(j)+'<span class="rowLabel"><b>'+esc(name)+'</b><small>'+esc(subtitle)+'</small></span><small>'+status+'</small>'+icon('next',16)+'</button>';
 }).join('');
 return '<section class="panel nextList">'+head('Up next',link('queue','Media queue'))+
   (rows||empty('folder','No upcoming jobs','Open the media queue to see your sources.'))+'</section>';
}

function twitchPanel(){
 const t=state.settings.twitch,b=t.batch,a=t.discovery,active=batchActive(b);
 const failed=b.jobs.filter(j=>j.status==='failed').length;
 const label=active||a.remaining?'Downloading':a.working?'Searching':failed||a.error?'Check downloads':a.config.enabled?'Auto on':'Ready';
 const note=!active&&a.config.enabled?(a.error||a.working||'Twitch discovery · '+a.today+' of '+a.config.perDay+' automatic downloads in the last 24 hours'):b.jobs.length?b.jobs.filter(j=>j.status==='ready').length+' saved · '+failed+' failed · '+b.jobs.filter(j=>j.status==='duplicate').length+' skipped':
    'Find Twitch clips automatically or paste public video links. No sign-in needed.';
 return '<section class="panel twitchPanel"><div class="head"><h2><a href="#twitch">'+icon('download',23)+'Clips</a></h2>'+pill(label,active||a.working?'busy':failed||a.error?'wait':'good')+'</div>'+
   '<p>'+esc(note)+'</p><div class="between"><small>'+fmt(t.today)+' added in the last day</small>'+link('twitch','Open downloader')+'</div></section>';
}

function channelsPanel(){
 const s=state.settings;
 const a=s.autopilot;
 function row(con,label,kind,dest){
    const ch=con.channel,count=a.enabled&&a.channels?.[dest];
    const sub=!ch.id?(con.token?'Check connection':'Connect YouTube'):count?label+' · '+count.today+' of '+a.perDay+' today':label;
    return '<a class="channelRow" href="#youtube"><span class="channelArt '+(kind==='twitch'?'violet':'blue')+'">'+icon(kind,22)+'</span>'+
     '<span class="rowLabel"><b>'+esc(ch.name||label)+'</b><small>'+esc(sub)+'</small></span>'+
     pill(ch.id?'Verified':'Local only',ch.id?'good':'')+'</a>';
 }
 const mode=s.autopilot.enabled?'On · '+(s.autopilot.includeTwitch||s.autopilot.includeSecond?'Several channels':'TV & movies'):'Off · Manual review';
 return '<section class="panel channelsPanel">'+head('YouTube channels',link('youtube','Manage'))+
   row(s.connection,'TV & movies','shorts','media')+(s.secondConnection?.token?row(s.secondConnection,'TV & movies · second','shorts','media2'):'')+(s.thirdConnection?.token?row(s.thirdConnection,'TV & movies · third','shorts','media3'):'')+row(s.twitchConnection,'Online clips','twitch','twitch')+
   '<div class="between"><small>Auto-upload</small><b>'+esc(mode)+'</b></div></section>';
}
function overview(){
 const upcoming=(state.upcoming||[]).map(key=>state.jobs.find(j=>j.key===key)).filter(Boolean);
 const active=state.jobs.find(j=>j.active);
 return overviewStats()+'<div class="controlGrid">'+liveWork(active,upcoming)+twitchPanel()+
    upcomingPanel(upcoming)+channelsPanel()+'</div>'+shelf()+journal(true);
}
