'use strict';

function drawPulse(){
 const p=state.settings.pulse;
 const c=p.config;
 if(!$('pulseForm')){
   $('content').innerHTML='<div class="setup"><div><section class="panel" id="edition"></section>'+
     '<section class="panel">'+head('Review desk',link('shorts','Shorts library'))+
     '<div class="fields" id="pulseDesk"></div></section></div>'+
     '<form class="panel" id="pulseForm">'+head('Production')+'<div class="fields">'+
     field('enabled','Produce one draft daily',c.enabled,'check')+
     pair(field('hour','Start hour · UTC',c.hour,'number','min="0" max="23" required'),
          field('model','Local writer',c.model,{auto:'Automatic','qwen2.5:3b':'Qwen 2.5 · 3B','qwen2.5:7b':'Qwen 2.5 · 7B'}))+
     pair(field('voice','Kokoro · US English',c.voice,p.voices),field('brand','On-screen name',c.brand,'text','required maxlength="24"'))+
     field('detail','High-detail animation · 3× supersampling (slower)',c.detail,'check')+
     field('music','Original synth backing and transitions',c.music,'check')+
     '</div>'+head('News sources')+'<div class="fields">'+
     '<small>Choose at least two publishers. Pulse checks recent stories for a match and skips weak or duplicated coverage.</small>'+
     '<div class="pulseFeeds">'+p.publishers.map((name,i)=>field('feed'+i,esc(name),c.feeds.includes(name),'check')).join('')+
     '</div></div><div class="save"><output role="status"></output><button class="primary">Save settings</button></div></form></div>';
   const form=$('pulseForm'),message=form.querySelector('output');
   form.oninput=()=>{form.dataset.dirty='yes';notice(message,'Save changes before running.');$('runPulse').disabled=true};
   form.onsubmit=async ev=>{
     ev.preventDefault();
     const data=values(form);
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
 const label=running?(job.online?job.stage:'Waiting for controller'):p.queued?'Queued':s.stage||'Ready to start';
 const canRun=!busy&&!p.done&&!state.paused.processing&&!$('pulseForm').dataset.dirty;
 const schedule=c.enabled?'Daily at '+String(c.hour).padStart(2,'0')+':00 UTC':'On demand';
 $('edition').innerHTML='<div class="pulseBanner"><div>'+icon('pulse',29)+' '+esc(c.brand)+'</div><strong>'+esc(label)+'</strong><span>'+schedule+' · Manual publishing</span></div>'+
   '<div class="fields"><p>'+esc(s.note||'Create a narrated tech Short with six illustrated scenes. Each draft includes links to its sources.')+'</p>'+
   '<div class="between">'+pill(s.model||'Local AI',s.stage==='Failed'?'bad':'good')+
   '<button class="primary" id="runPulse" '+(canRun?'':'disabled')+'>'+(p.done?'Created today':busy?'In queue':'Create today’s draft')+'</button></div>'+
   '<output id="runMessage" role="status"></output></div>';
 $('runPulse').onclick=async ev=>{
   ev.currentTarget.disabled=true;
   try{state.settings=await post('settings/pulse-run');drawPulse()}
   catch(err){notice($('runMessage'),err.message,true)}
 };
 const recent=allClips().filter(({j})=>j.kind==='news');
 const html='<p>Check each claim and its source before approving an upload. Speaker timing is estimated within each sentence.</p>'+
   (s.timings?'<small>'+Object.entries(s.timings).map(([k,v])=>esc(k)+' '+secondsLabel(v)).join(' · ')+'</small>':'')+
   (s.sources||[]).map(row=>'<a class="link" target="_blank" rel="noopener noreferrer" href="'+esc(row.url)+'">'+esc(row.name+' · '+row.title)+icon('arrow',16)+'</a>').join('')+
   (recent.length?'<div class="pulseCards">'+recent.slice(0,2).map(card).join('')+'</div>':link('logs','View activity'));
 if($('pulseDesk').innerHTML!==html)$('pulseDesk').innerHTML=html;
}
