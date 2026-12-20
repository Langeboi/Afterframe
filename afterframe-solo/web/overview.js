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
 return match?[match[1],match[2]]:[label,j.kind==='movie'?'Movie':'TV episode'];
}
function liveWork(job,upcoming){
 const h=state.nodes.controller,p=state.settings.pulse;
 const wrap=(extra,body)=>'<section class="panel currentWork">'+head('Now processing',extra)+body+'</section>';
 if(!job){
    if(h.online&&p.last.stage==='Running'&&/Pulse/.test(h.stage)){
       return wrap(link('pulse','View Pulse'),'<div class="currentNews"><h3>'+esc(p.config.brand)+'</h3>'+meter(h)+'</div>');
    }
    const [label,detail]=!h.online?['Waiting for server','Check the controller heartbeat in System.']:
      state.paused.processing?['Processing paused','Resume processing to continue the queue.']:
      p.hold&&!upcoming.some(j=>j.key===p.release)?['Media on hold',p.hold]:
      p.pulseOnly?['News station idle',p.done?'Today’s draft is ready.':'Open Pulse to check the schedule.']:
      upcoming.length?['Waiting to start','The controller checks for work between jobs.']:
      state.jobs.some(canPrioritize)?['Checking new files','Waiting for source files to finish copying.']:
      ['Queue clear','New videos appear here when the next job begins.'];
    return wrap(link(!h.online?'system':p.hold||p.pulseOnly?'pulse':'queue',!h.online?'System':p.hold||p.pulseOnly?'Pulse':'Media queue'),empty('play',label,detail));
 }
 const [name,code]=episodeName(job);
 const pct=Number(job.percent||0);
 const phase=(job.phase||job.stage)+(job.clip?' Short '+job.clip+' of '+job.total:'');
 const elapsed=job.elapsed_s??Math.max(0,state.now-job.started||0);
 const control='<button class="link" data-episode="'+job.key+'">'+(job.kind==='movie'?'Movie':'Episode')+' controls'+icon('arrow',15)+'</button>';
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
    const {release,hold}=state.settings.pulse;
    const status=state.paused.processing?'Paused':release===j.key?'Selected':hold?'On hold':j.runFirst?'Run first':j.upNext?'Up next '+j.upNext:i?'Waiting':'Up next';
    return '<button class="nextJob" data-episode="'+j.key+'">'+poster(j)+'<span class="rowLabel"><b>'+esc(name)+'</b><small>'+esc(subtitle)+'</small></span><small>'+status+'</small>'+icon('next',16)+'</button>';
 }).join('');
 return '<section class="panel nextList">'+head('Up next',link('queue','Media queue'))+
   (rows||empty('folder','No upcoming jobs','Open the media queue to see your sources.'))+'</section>';
}

function newsPanel(){
 const p=state.settings.pulse,s=p.last,c=p.config;
 const h=state.nodes.controller;
 const running=s.stage==='Running'&&/Pulse/.test(h.stage)&&h.online;
 const pending=p.queued||s.stage==='Running'&&!p.done;
 const retry=p.nextSearch!=null;
 const missed=s.date===p.today&&['Failed','Skipped'].includes(s.stage);
 const tag=p.done?'Ready':running?'In production':pending?'Queued':retry?'Retry scheduled':missed?'Needs attention':c.enabled?'Scheduled':'On demand';
 const schedule=c.enabled?'Daily at '+String(c.hour).padStart(2,'0')+':00 · '+c.zone:'On demand';
 const note=p.done?'Today’s edition is ready.':running?h.stage:pending?'Pulse will run at the next available slot.':
    missed?s.note:'Create a narrated technology Short from your selected news feeds.';
 const action=p.done||pending||state.paused.processing||!h.online?link('pulse','Open Pulse'):
    '<button data-pulse-run="1">'+icon(missed?'refresh':'play',16)+(missed?'Retry now':'Run now')+'</button>';
 const when=retry&&!pending&&!p.done?(p.nextSearch<=state.now?'Retry due':'Retry after '+new Date(p.nextSearch*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})):schedule;
 return '<section class="panel newsPanel"><div class="head"><h2><a href="#pulse">'+icon('pulse',23)+'Pulse</a></h2>'+
   pill(tag,p.done?'good':missed&&!pending&&!retry?'wait':'busy')+'</div>'+
   '<p title="'+esc(note)+'">'+esc(note)+'</p><div class="between"><small>'+esc(when)+'</small>'+action+'</div></section>';
}

function channelsPanel(){
 const s=state.settings;
 const a=s.autopilot;
 function row(con,label,kind,dest){
    const ch=con.channel,count=a.enabled&&a.channels?.[dest];
    const sub=!ch.id?(con.token?'Check connection':'Connect YouTube'):count?label+' · '+count.today+' of '+a.perDay+' today':label;
    return '<a class="channelRow" href="#youtube"><span class="channelArt '+(kind==='pulse'?'violet':'blue')+'">'+icon(kind,22)+'</span>'+
     '<span class="rowLabel"><b>'+esc(ch.name||label)+'</b><small>'+esc(sub)+'</small></span>'+
     pill(ch.id?'Verified':'Local only',ch.id?'good':'')+'</a>';
 }
 const mode=s.autopilot.enabled?'On · '+(s.pulse.pulseOnly?'Pulse':s.autopilot.includePulse||s.autopilot.includeSecond?'Several channels':'TV & movies'):'Off · Manual review';
 return '<section class="panel channelsPanel">'+head('YouTube channels',link('youtube','Manage'))+
   (s.pulse.pulseOnly?'':row(s.connection,'TV & movies','shorts','media'))+(s.secondConnection?.token?row(s.secondConnection,'TV & movies · second','shorts','media2'):'')+(s.thirdConnection?.token?row(s.thirdConnection,'TV & movies · third','shorts','media3'):'')+row(s.pulseConnection,'Pulse news','pulse','pulse')+
   '<div class="between"><small>Auto-upload</small><b>'+esc(mode)+'</b></div></section>';
}
function overview(){
 const upcoming=(state.upcoming||[]).map(key=>state.jobs.find(j=>j.key===key)).filter(Boolean);
 const active=state.jobs.find(j=>j.active);
 return overviewStats()+'<div class="controlGrid">'+liveWork(active,upcoming)+newsPanel()+
    (state.settings.pulse.pulseOnly?'':upcomingPanel(upcoming))+channelsPanel()+'</div>'+shelf()+journal(true);
}
