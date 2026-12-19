'use strict';

function mediaControls(){
 const p=state.settings.pulse;
 if(p.pulseOnly)return '';
 const release=p.release,all=release==='all',selected=release&&!all;
 const paused=state.paused.processing;
 const current=selected&&state.jobs.find(j=>j.key===release);
 const busy=p.last.stage==='Running'||(p.queued&&p.config.pulseFirst);
 const note=selected?'Selected for the next available slot · '+(current?nameOf(current):'Waiting for source'):
   all?'TV and movie Shorts are enabled until midnight in '+p.config.zone+'.':
   p.hold?'Choose one video in Media queue or start all eligible TV and movies for today.':
   'Eligible videos run automatically. Select a title in Media queue to make it next.';
 return '<div class="mediaRun"><strong>TV &amp; movie Shorts</strong><p>'+esc(note)+'</p>'+
   (paused?'<small>Resume processing to start.</small>':busy?'<small>Media waits for the current Pulse attempt to finish.</small>':'')+
   '<div class="line">'+(p.hold?'<button class="primary" data-media-run="all" '+(paused?'disabled':'')+'>'+icon('play',15)+'Start all for today</button>':'')+
   (release?'<button data-media-run="">'+(all?'Restore schedule':'Clear selection')+'</button>':'')+
   (page==='pulse'?link('queue','Media queue'):'')+'</div>'+
   (page==='queue'?'<div class="sourceCounts">'+(state.sources||[]).map(r=>
     pill(originName(r.origin)+' · '+(r.errors?'Read error':fmt(r.count)+' files'),r.errors?'bad':r.count?'good':'')).join('')+
     link('system','Check sources')+'</div><small>Library folders include subfolders. The inbox takes files at the top level. Newly detected files wait for copying to finish.</small>':'')+'</div>';
}

function drawPulse(){
 const p=state.settings.pulse;
 const c=p.config;
 if(!$('pulseForm')){
   $('content').innerHTML='<div class="setup"><div><section class="panel" id="edition"></section>'+
     '<section class="panel">'+head('Review desk',link('shorts','Shorts library'))+
     '<div class="fields" id="pulseDesk"></div></section></div>'+
     '<form class="panel" id="pulseForm">'+head('Production')+'<div class="fields">'+
     field('enabled','Produce one Pulse draft daily',c.enabled,'check')+
     (p.pulseOnly?'':field('pulseFirst','Require Pulse to finish before TV and movie Shorts',c.pulseFirst,'check'))+
     (p.pulseOnly?'':'<small>Off by default. TV and movies can start at boot. Scheduled Pulse attempts run between media jobs. A manual Pulse request takes the next slot.</small>')+
     pair(field('hour','Start hour',c.hour,'number','min="0" max="23" required'),
          field('zone','Time zone',c.zone,'text','required maxlength="64" list="pulseZones"'))+
     '<datalist id="pulseZones">'+[...new Set(['UTC',c.zone,Intl.DateTimeFormat().resolvedOptions().timeZone,'Europe/Copenhagen',...(Intl.supportedValuesOf?.('timeZone')||[])])].map(z=>'<option value="'+esc(z)+'"></option>').join('')+'</datalist>'+
     field('autoRetry','Keep looking for a story after a missed search',c.autoRetry,'check')+
     '<small>With daily scheduling on, retry after 5, 15 and 30 minutes, then hourly. A saved draft stops the search for the day.</small>'+
     field('briefs','Allow a single official source if paired coverage fails',c.briefs,'check')+
     '<small>Eligible announcements, research and advisories are labeled for review. Disputed claims still require two publishers.</small>'+
     field('quality','Quality mode · extended script and voice review',c.quality,'check')+
     '<small>Try three openings and plain-language examples, check each rewrite against its sources and review five readings per scene. The four-hour limit includes retries within this attempt.</small>'+
     pair(field('model','Local writer',c.model,modelOptions(['auto','qwen2.5:3b','qwen2.5:7b','qwen3:4b','qwen3:8b'],state.settings.pulseWriterAuto)),
          field('pace','Speech speed (%)',c.pace,'number','min="90" max="120" required'))+
     pair(field('voice','Narrator · US English',c.voice,p.voices),field('brand','Closing credit',c.brand,'text','required maxlength="24"'))+
     '<div class="field"><span id="voiceLabel">Voice preview</span>'+
     '<audio controls preload="none" id="voicePreview" aria-labelledby="voiceLabel"></audio></div>'+
     field('cinematic','3D animation · moving parts and camera transitions',c.cinematic,'check')+
     '<small>With Quality mode also on, the writer designs a story model for each edition and uses it in up to three scenes. The review desk shows which one.</small>'+
     field('detail','High-detail animation · smoother motion, edges and shadows',c.detail,'check')+
     field('backgrounds','Scene backgrounds · dim scenery behind the subject',c.backgrounds,'check')+
     field('backgroundMotion','Animate scenery and background lights',c.backgroundMotion,'check')+
     field('music','Original synth backing and transitions',c.music,'check')+
     '</div>'+head('News sources','<button type="button" id="pulseAllFeeds">Select all</button>')+'<div class="fields">'+
     '<small>Choose at least two publishers. Feeds from the same company count once. Include security, hardware and research feeds for a wider search.</small>'+
     '<div class="pulseFeeds">'+p.publishers.map((name,i)=>field('feed'+i,esc(name),c.feeds.includes(name),'check')).join('')+
     '</div></div><div class="save"><output role="status"></output><button class="primary">Save settings</button></div></form></div>';
   const form=$('pulseForm'),message=form.querySelector('output');
   const scenery=form.elements.backgrounds;
   const movement=form.elements.backgroundMotion;
   scenery.onchange=()=>{movement.disabled=!scenery.checked};
   scenery.onchange();
   const preview=$('voicePreview'),{voice,pace}=form.elements;
   function sampleSpeed(){
     if(!pace.validity.valid)return;
     preview.defaultPlaybackRate=preview.playbackRate=pace.valueAsNumber/100;
     $('voiceLabel').textContent='Voice preview · '+p.voices[voice.value]+' · '+pace.value+'%';
   }
   function sampleVoice(){
     preview.pause();
     preview.src='/'+encodeURIComponent(voice.value)+'.mp3';
     sampleSpeed();
   }
   voice.onchange=sampleVoice;
   pace.oninput=sampleSpeed;
   sampleVoice();
   form.oninput=()=>{form.dataset.dirty='yes';notice(message,'Save changes before running.');$('runPulse').disabled=true};
   $('pulseAllFeeds').onclick=()=>{
     p.publishers.forEach((_,i)=>{form.elements['feed'+i].checked=true});
     form.oninput();
   };
   form.onsubmit=async ev=>{
     ev.preventDefault();
     const data=values(form);
     if(p.pulseOnly)data.pulseFirst=c.pulseFirst;
     data.feeds=p.publishers.filter((_,i)=>data['feed'+i]);
     p.publishers.forEach((_,i)=>delete data['feed'+i]);
     try{
       state.settings=await post('settings/pulse',data);
       delete form.dataset.dirty;
       notice(message,'Settings saved');
       drawPulse();
     }catch(error){notice(message,error.message,true)}
   };
 }
 const s=p.last,running=s.stage==='Running',job=state.nodes.controller;
 const busy=running||p.queued;
 const retrying=p.nextSearch!=null&&!busy&&!p.done;
 const label=running?(job.online?job.stage:'Waiting for controller'):p.queued?'Queued':retrying?'Looking for a story':s.stage||'Ready to start';
 const canRun=!busy&&!p.done&&!state.paused.processing&&!$('pulseForm').dataset.dirty;
 const canExtra=!busy&&p.done&&p.extras<p.extraLimit&&!state.paused.processing&&!$('pulseForm').dataset.dirty;
 const schedule=c.enabled?'Daily at '+String(c.hour).padStart(2,'0')+':00 '+esc(c.zone):'On demand';
 $('edition').innerHTML='<div class="pulseBanner"><div>'+icon('pulse',29)+' '+esc(c.brand)+'</div><strong>'+esc(label)+'</strong><span>'+schedule+(state.settings.autopilot.enabled&&state.settings.autopilot.includePulse?' · Auto-upload':' · Manual publishing')+'</span></div>'+
   '<div class="fields"><p>'+esc(s.note||'Create a narrated tech Short with six illustrated scenes. Each draft includes links to its sources.')+'</p>'+
   (retrying?'<small>Search '+(Number(s.retry||0)+1)+' complete · '+(state.paused.processing?'Processing paused':p.nextSearch>state.now?'Next search after '+esc(new Date(p.nextSearch*1000).toLocaleTimeString()):'Next search due')+'</small>':'')+
   (s.sources?.length===1?pill('Single official source · review attribution','wait'):'')+
   (['Skipped','Failed'].includes(s.stage)?link('logs?job=Pulse','View Pulse activity'):'')+
   (running&&job.online&&job.percent!=null?meter(job):s.stage==='Ready'?meter({stage:'Ready',percent:100}):'')+
   (running&&job.approach?'<small>Rewrite '+Number(job.attempt)+' of 3 · '+esc(job.approach)+'</small>':'')+
   (running&&job.take?'<small>Scene '+Number(job.scene)+' of 6 · Take '+Number(job.take)+' of '+Number(job.takes)+'</small>':'')+
   '<div class="between">'+pill(s.model?'Written by '+modelName(s.model):'Local AI',s.stage==='Failed'?'bad':'good')+
   '<button class="primary" id="runPulse" '+(canRun||canExtra?'':'disabled')+'>'+(busy?'In queue':p.done?(p.extras>=p.extraLimit?'Daily limit reached':'Create another draft'):['Skipped','Failed'].includes(s.stage)?'Retry Pulse':'Create today’s draft')+'</button></div>'+
   (p.done&&p.extras?'<small>'+Number(p.extras)+' extra '+(p.extras===1?'draft':'drafts')+' today · Extra drafts skip auto-upload</small>':'')+
   '<output id="runMessage" role="status"></output></div>'+mediaControls();
 $('runPulse').onclick=async ev=>{
   ev.currentTarget.disabled=true;
   try{state.settings=await post('settings/pulse-run',p.done?{extra:true}:undefined);drawPulse()}
   catch(err){notice($('runMessage'),err.message,true)}
 };
 const recent=allClips().filter(({j})=>j.kind==='news');
 const html='<p>Check the opening, the illustrated example and each claim against the sources before approving an upload.</p>'+
   (s.editing?'<small>'+Number(s.editing.accepted)+' of '+Number(s.editing.attempts)+' rewrites passed review · '+
      (s.editing.selected==='original'?'Kept the original script':'Selected the '+esc(s.editing.selected)+' opening')+'</small>':'')+
   (s.visuals?.length?'<small>Scene order · '+s.visuals.map(esc).join(' → ')+'</small>':'')+
   (s.timings?.animation?.scenes?'<small>'+Number(s.timings.animation.previews)+' camera previews · '+
      (s.timings.animation.connections?Number(s.timings.animation.connections)+' connected scene changes · ':'')+
      (s.timings.animation.moves!=null?Number(s.timings.animation.moves)+' smooth camera moves':
       Number(s.timings.animation.cuts||0)+' planned angle changes')+' · '+Number(s.timings.animation.samples)+' samples per 3D frame'+
      (s.timings.animation.story_model?' · Story model: '+esc(s.timings.animation.story_model.subject)+' ('+
        Number(s.timings.animation.story_model.parts)+' parts, '+(s.timings.animation.story_model.scenes||[]).map(esc).join(', ')+')':'')+
      (s.timings.animation.fallback_frame!=null?' · Switched to illustrations at frame '+Number(s.timings.animation.fallback_frame):'')+'</small>':'')+
   (s.check?.length?'<p>Double-check speech in scene '+esc(s.check.join(', '))+'. Whisper heard differences in the selected take.</p>':'')+
   syncInfo(s.timings?.sync)+
   (s.timings?'<small>'+Object.entries(s.timings).filter(([,v])=>typeof v==='number').map(([k,v])=>esc(k)+' '+secondsLabel(v)).join(' · ')+'</small>':'')+
   (s.sources||[]).map(row=>'<a class="link" target="_blank" rel="noopener noreferrer" href="'+esc(row.url)+'">'+esc(row.name+' · '+row.title)+icon('arrow',16)+'</a>').join('')+
   (recent.length?'<div class="pulseCards">'+recent.slice(0,2).map(card).join('')+'</div>':s.stage==='Skipped'?'':link('logs?job=Pulse','View Pulse activity'));
 if($('pulseDesk').innerHTML!==html)$('pulseDesk').innerHTML=html;
}
