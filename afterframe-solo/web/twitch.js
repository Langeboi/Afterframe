'use strict';

const CONSOLE='https://dev.twitch.tv/console/apps/create';
function sourceControls(){
 const next=state.settings.next,job=next&&state.jobs.find(j=>j.key===next);
 const note=next?'Selected for the next available slot · '+(job?nameOf(job):'Waiting for source'):
   'Eligible videos run automatically. Twitch clips are short and go first. Select a title to make it next.';
 return '<div class="mediaRun"><strong>TV, movie and Twitch Shorts</strong><p>'+esc(note)+'</p>'+
   (state.paused.processing?'<small>Resume processing to start.</small>':'')+
   '<div class="line">'+(next?'<button data-media-run="">Clear selection</button>':'')+'</div>'+
   '<div class="sourceCounts">'+(state.sources||[]).map(r=>
     pill(originName(r.origin)+' · '+(r.errors?'Read error':fmt(r.count)+' files'),r.errors?'bad':r.count?'good':'')).join('')+
     link('system','Check sources')+'</div><small>Library folders include subfolders. The inbox takes files at the top level. Newly detected files wait for copying to finish.</small></div>';
}

// Replaces a section only when it changed, so a refresh never interrupts typing in it.
function show(id,html){
 const el=$(id);
 if(el._html!==html){el.innerHTML=html;el._html=html}
}
function outside(href,text,style='link'){
 return '<a class="'+style+'" target="_blank" rel="noopener noreferrer" href="'+esc(href)+'">'+text+'</a>';
}
function twitchState(t){
 return !t.connected?(t.flow?['Waiting for you','wait']:['Not connected','']):t.running?['Searching','busy']:t.queued?['Search queued','busy']:
   t.error?['Needs attention','wait']:t.config.enabled?['Searching automatically','good']:['Search on demand',''];
}
function searchTimes(t){
 const at=ts=>new Date(ts*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
 return [t.checked?'Last search '+age(t.checked):'',
   t.connected&&t.config.enabled&&t.next&&!t.running?(t.next<=state.now?'Next search due':'Next search '+at(t.next)):''].filter(Boolean).join(' · ');
}
function twitchAccount(t){
 const reconnect=t.clientId?'<small>Your Client ID is saved from last time.</small>':'';
 let body;
 if(t.flow)body='<p>Open Twitch, check that it shows this code and approve. This page updates on its own.</p>'+
   '<strong class="deviceCode">'+esc(t.flow.code)+'</strong>'+
   '<div class="line">'+outside(t.flow.uri,'Open Twitch to approve','button primary')+'<button data-twitch="disconnect">Cancel</button></div>'+
   '<small>The code works until '+esc(new Date(t.flow.expires*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}))+'.</small>';
 else if(t.connected)body='<div class="between"><div><h3>'+esc(t.name)+'</h3><small>twitch.tv/'+esc(t.login)+'</small></div>'+
   '<button data-twitch="disconnect">Disconnect</button></div>';
 else body='<ol class="steps"><li>Turn on two-factor sign-in for your Twitch account. Twitch requires it for the next step.</li>'+
   '<li>Open '+outside(CONSOLE,'Register an application')+'. Pick any name, enter <code>http://localhost</code> as the redirect URL, choose a category and set <b>Client Type</b> to <b>Public</b>.</li>'+
   '<li>Copy the <b>Client ID</b> and paste it here. No secret is needed.</li></ol>'+reconnect+
   '<label class="field">Client ID<input id="twitchClient" autocomplete="off" spellcheck="false" maxlength="40" value="'+esc(t.clientId)+'"></label>'+
   '<div class="line"><button class="primary" data-twitch="connect">Connect Twitch</button></div>';
 return head('Twitch account',pill(t.connected?'Connected':t.flow?'Waiting for approval':'Not connected',t.connected?'good':t.flow?'wait':''))+
   '<div class="fields">'+body+'</div>';
}
function foundClip(c){
 const facts=[c.streamer,c.game,fmt(c.views)+' views',Math.round(c.seconds)+'s',age(c.created)].filter(Boolean).join(' · ');
 const mode=c.error?'<small class="bad">'+esc(c.error)+'</small>':c.auto?'<small class="good">Downloads automatically</small>':'';
 return '<li class="foundClip"><div class="rowLabel"><b title="'+esc(c.title)+'">'+esc(c.title||'Untitled clip')+'</b><small>'+esc(facts)+'</small>'+mode+'</div>'+
   '<div class="line">'+outside(c.url,'Open on Twitch','button')+
   '<label class="button" title="Choose the MP4 you downloaded from Twitch">Add file<input type="file" accept="video/mp4,.mp4" hidden data-clip-file="'+esc(c.id)+'"></label>'+
   '<button data-twitch="hide" data-id="'+esc(c.id)+'" aria-label="Hide '+esc(c.title)+'">Hide</button></div></li>';
}
function foundList(t){
 return t.clips.length?'<ul class="foundClips">'+t.clips.map(foundClip).join('')+'</ul>'+
   (t.waiting>t.clips.length?'<small>'+(t.waiting-t.clips.length)+' more below these in popularity.</small>':''):
   '<p>'+(t.connected?t.checked?'No waiting clips. Lower the minimum views or add games and channels to find more.':'The first search is about to start.':'Connect Twitch to start looking for clips.')+'</p>';
}
function recentClips(t){
 const rows=t.recent.map(r=>{
   const job=state.jobs.find(j=>j.key===r.key);
   const done=job?.clips[0];
   return '<li class="foundClip"><div class="rowLabel"><b>'+esc(r.title||'Untitled clip')+'</b><small>'+esc(r.streamer+' · '+(r.how||''))+'</small></div><div class="line">'+
     (job?status(job):pill('Waiting for the next scan'))+(done?'<button data-clip="'+job.key+':'+done.index+'">Review</button>':job?'<button data-episode="'+job.key+'">Details</button>':'')+'</div></li>';
 }).join('');
 return rows?'<ul class="foundClips">'+rows+'</ul>':'<p>Clips show up here once their video is on the server.</p>';
}

function drawTwitch(){
 const t=state.settings.twitch,c=t.config;
 if(!$('twitchForm')){
   const number=(k,l,min,max)=>field(k,l,c[k],'number','required min="'+min+'" max="'+max+'"');
   const lines=(k,l,hint)=>'<label class="field">'+l+'<textarea rows="3" name="'+k+'" spellcheck="false" placeholder="'+hint+'">'+esc(c[k].join('\n'))+'</textarea></label>';
   $('content').innerHTML='<div class="setup"><div><section class="panel" id="twitchNow"></section>'+
     '<section class="panel">'+head('Popular clips found','<small id="foundCount"></small>')+'<div class="fields">'+
       '<small>For a channel that has not approved you, open the clip on Twitch, use Share and Download there, then choose Add file here.</small>'+
       '<form id="twitchLink" class="line"><input name="url" type="url" required placeholder="https://clips.twitch.tv/…" aria-label="Clip link"><button>Add clip by link</button></form>'+
       '<output id="clipStatus" role="status"></output><div id="foundClips"></div></div></section>'+
     '<section class="panel">'+head('In production',link('shorts','Shorts library'))+'<div class="fields" id="twitchRecent"></div></section></div>'+
     '<div><section class="panel" id="twitchAccount"></section>'+
     '<form class="panel" id="twitchForm">'+head('Search and downloads')+'<div class="fields">'+
     field('enabled','Search automatically',c.enabled,'check')+
     pair(number('every','Hours between searches',1,24),number('perDay','Automatic downloads a day',0,25))+
     pair(number('days','Clips from the last (days)',1,30),number('minViews','Minimum views',0,1000000))+
     number('minSeconds','Shortest clip (seconds)',5,45)+
     '<small>Only English clips are used, because captions are made in English.</small>'+
     lines('approved','Channels that made you an editor','One channel name per line')+
     '<small>Their popular clips download on their own, and so do clips from your own channel. The streamer adds you in their Twitch dashboard under Community, Roles Manager, with the Editor role.</small>'+
     lines('games','Games and categories','One per line, such as Just Chatting')+
     lines('watch','Other channels to search','One channel name per line')+
     '<small>With both lists empty, Solo searches the 12 most watched categories right now.</small>'+
     '</div><div class="save"><output role="status"></output><button class="primary">Save settings</button></div></form></div></div>';
   const form=$('twitchForm'),message=form.querySelector('output');
   form.oninput=()=>notice(message,'Unsaved changes');
   form.onsubmit=async ev=>{
     ev.preventDefault();
     const data=values(form);
     for(const k of ['approved','games','watch'])data[k]=data[k].split('\n').map(x=>x.trim()).filter(Boolean);
     try{
       state.settings=await post('settings/twitch-settings',data);
       for(const k of ['approved','games','watch'])form.elements[k].value=state.settings.twitch.config[k].join('\n');
       notice(message,'Settings saved. They apply from the next search.');
       drawTwitch();
     }catch(err){notice(message,err.message,true)}
   };
   $('twitchLink').onsubmit=async ev=>{
     ev.preventDefault();
     const button=ev.target.querySelector('button'),out=$('clipStatus');
     button.disabled=true;
     try{
       state.settings=await post('settings/twitch-add',{url:ev.target.elements.url.value});
       ev.target.reset();
       notice(out,'Clip added at the top of the list.');
       drawTwitch();
     }catch(err){notice(out,err.message,true)}
     finally{button.disabled=false}
   };
   $('foundClips').onchange=ev=>{
     const id=ev.target.dataset.clipFile,file=ev.target.files?.[0];
     if(id&&file)confirmClip(id,file);
     ev.target.value='';
   };
 }
 const [label,tone]=twitchState(t);
 const running=state.jobs.find(j=>j.active&&j.kind==='twitch');
 show('twitchNow','<div class="twitchBanner"><div>'+icon('twitch',28)+' Twitch clips</div><strong>'+esc(label)+'</strong><span>'+
   fmt(t.today)+' added in the last day'+(state.settings.autopilot.enabled&&state.settings.autopilot.includeTwitch?' · Auto-upload':' · Manual publishing')+'</span></div>'+
   '<div class="fields">'+(t.error?'<p class="'+(tone==='wait'?'wait':'')+'">'+esc(t.error)+'</p>':'')+
   (t.missing.length?'<p class="wait">Twitch does not know '+esc(t.missing.join(', '))+'. Check the spelling.</p>':'')+
   (running?meter(running):'')+
   '<div class="between"><small>'+esc(searchTimes(t))+'</small><button class="primary" data-twitch="run" '+(t.connected&&!t.running&&!t.queued?'':'disabled')+'>'+icon('search',16)+'Search now</button></div>'+
   '<output id="twitchStatus" role="status"></output></div>');
 show('twitchAccount',twitchAccount(t));
 $('foundCount').textContent=t.waiting?fmt(t.waiting)+' waiting':'';
 show('foundClips',foundList(t));
 show('twitchRecent',recentClips(t));
}

async function twitchAction(b){
 const op=b.dataset.twitch;
 if(op==='disconnect'&&state.settings.twitch.connected&&!confirm('Remove the saved Twitch sign-in from Solo?'))return;
 const data=op==='connect'?{client:$('twitchClient').value}:op==='hide'?{clip:b.dataset.id}:{};
 b.disabled=true;
 try{
   state.settings=await post('settings/twitch-'+op,data);
   draw();
 }catch(err){
   dialog('Twitch','<p>'+esc(err.message)+'</p>');
 }finally{b.disabled=false}
}
function confirmClip(id,file){
 const clip=state.settings.twitch.clips.find(c=>c.id===id);
 if(!clip)return;
 dialog('Add this clip?','<p><b>'+esc(clip.title)+'</b><br>'+esc(clip.streamer)+' · '+esc(file.name)+'</p>'+
   '<p>The clip belongs to the streamer. Ask them before you publish it on your channel.</p>'+
   '<div class="fields">'+field('permission','The streamer lets me edit and publish this clip.',false,'check')+'</div>'+
   '<div class="line"><button data-close="1">Cancel</button><button class="primary" id="sendClip" disabled>Add to queue</button></div><output role="status" id="sendStatus"></output>');
 const send=$('sendClip'),check=$('detail').querySelector('input[name=permission]'),out=$('sendStatus');
 check.onchange=()=>{send.disabled=!check.checked};
 send.onclick=async()=>{
   send.disabled=check.disabled=true;
   notice(out,'Copying to the server…');
   try{
     const r=await fetch('/api/twitch/'+encodeURIComponent(id)+'?permission=yes',{method:'POST',headers:{'X-Afterframe':'console','Content-Type':'application/octet-stream'},body:file});
     const result=await r.json().catch(()=>({}));
     if(!r.ok)throw Error(result.error||'Request failed ('+r.status+').');
     state.settings=result;
     $('modal').close();
     draw();
   }catch(err){notice(out,err.message,true);send.disabled=check.disabled=false}
 };
}
