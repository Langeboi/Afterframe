'use strict';

let selectedSource='',seasonFilter='';
function sourceId(job){return job.redo?.source||job.key}
function versionName(job){
 if(!job.redo)return 'Original';
 const label=job.redo.clip?'Redo of Short '+job.redo.clip:'New selection';
 return label+' · '+new Date(job.redo.created*1000).toLocaleString();
}
function redoButton(job,clip){
 if(job.kind==='news'||job.offline||job.skipped||job.series?.skipped)return '';
 if(clip&&!job.canRedo)return '';
 if(!clip&&(job.previous||job.redo?.clip||!['Complete','Failed','Archived'].includes(job.stage)))return '';
 const name=clip?'Redo Short':job.kind==='movie'?'Restart movie':'Restart episode';
 return '<button data-redo="'+(clip?'short':'episode')+'" data-key="'+job.key+'"'+
   (clip?' data-index="'+clip.index+'"':'')+'>'+icon('refresh',14)+name+'</button>';
}
function confirmRedo(button){
 const {key,redo:scope,index,count}=button.dataset;
 const job=[...state.jobs,...state.removed].find(j=>j.key===key);
 if(!job)return;
 const clip=Number(index),total=Number(count||1),s=state.settings.processing;
 const title=scope==='series'?job.series.label:scope==='short'?job.clips.find(c=>c.index===clip)?.title:nameOf(job);
 const label=button.textContent.trim();
 const detail=scope==='short'?'Keep this scene and its original headline. Rebuild the picture, captions and audio using the current editing settings.':
   (scope==='series'?'Select new scenes across '+fmt(total)+' available episodes, starting with the earliest. Skipped episodes stay skipped.':
    'Select new scenes from the source and build a fresh set of Shorts.');
 const sent=scope==='short'&&['Uploaded','Check Studio'].includes(job.clips.find(c=>c.index===clip)?.status);
 const publishing=!state.settings.autopilot.enabled?'Auto-upload is off. Shorts made while it is off wait for you to upload or queue them.':
   sent?'This scene was already sent to YouTube, so the new version is not uploaded automatically. You can still add it to the upload queue.':
   'Auto-upload is on. The new '+(scope==='short'?'version joins':'Shorts join')+' the upload queue when finished.';
 if($('draftForm')&&$('draftForm').querySelector('#bundle')?.getAttribute('href')===null&&
    !confirm('Leave the unsaved draft changes behind?'))return;
 dialog(label+'?','<div class="redoConfirm"><b>'+esc(title)+'</b><p>'+esc(detail)+'</p>'+
   '<div class="line">'+pill(s.style)+pill(s.captions?'Captions · '+s.captionLead+' ms':'Captions off')+
   pill(s.profanity?'Bleeps on':'Bleeps off')+'</div>'+
   '<p>New versions use additional storage. Originals, saved drafts and YouTube uploads stay intact. The versions being replaced are no longer uploaded automatically.</p>'+
   '<p>'+esc(publishing)+'</p>'+
   '<p>Runs first after current work and any processing pause.</p></div>'+
   '<div class="line"><button data-close="1">Cancel</button><button class="primary" id="confirmRedo">'+esc(label)+'</button></div><output id="redoError" role="status"></output>');
 $('confirmRedo').onclick=async ev=>{
    const btn=ev.currentTarget;
    btn.disabled=true;
    try{
       const result=await post('settings/redo',{scope,key,clip:clip||undefined,confirm:scope+'/'+key+'/'+(clip||total)});
       if(scope==='series'){seasonFilter=selectedSource='';$('query').value=''}
       else selectedSource=sourceId(job);
       $('modal').close();
       await update();
       if(job.series&&folderId!==job.series.id)location.hash='queue?series='+job.series.id+'&source='+sourceId(job);
       else if(!folderId)location.hash='queue';
       if(folderId&&state.jobs.some(j=>j.key===result.key)){
          selectedSource=sourceId(state.jobs.find(j=>j.key===result.key));
          draw();
          $('episodeList')?.querySelector('[aria-current=true]')?.scrollIntoView({block:'nearest'});
       }
    }catch(error){if($('redoError'))notice($('redoError'),error.message,true);btn.disabled=false}
 };
}
function versionBlock(j){
 const cuts=j.clips.map(c=>'<div class="cutRow"><button class="cutOpen" data-clip="'+j.key+':'+c.index+'">'+
   (c.poster?'<img loading="lazy" src="/preview/'+j.key+'/'+c.index+'" alt="">':'<i>'+icon('play',17)+'</i>')+
   '<span><b>'+esc(c.title.split(' | ')[0])+'</b><small>Short '+c.index+' · '+Math.round(c.seconds)+'s · '+esc(c.status)+'</small></span></button>'+
   redoButton(j,c)+(c.status!=='Check Studio'?'<button class="icon" aria-label="Delete Short" title="Delete Short" data-trash="'+j.key+'/'+c.index+'">'+icon('trash',17)+'</button>':'')+'</div>').join('');
 return '<section class="version"><div class="between"><strong>'+esc(versionName(j))+'</strong>'+status(j)+'</div>'+
   (j.reason?'<p class="bad">'+esc(j.reason)+'</p>':'')+
   (j.redo?.clip?'<button class="link" data-episode="'+j.key+'">Job details '+icon('arrow',14)+'</button>':'')+
   cuts+(j.stage==='Complete'&&!j.canRedo&&!j.offline?'<small>Saved scene data unavailable. Restart this episode to choose new scenes.</small>':'')+'</section>';
}
function seriesPanel(){
 const rows=[...state.jobs,...state.removed].filter(j=>j.series?.id===folderId);
 const back='<button data-folder="">‹ All titles</button>';
 if(!rows.length)return back+empty('folder','Series unavailable','Check the source share and the media queue.');
 const bySource=new Map();
 for(const j of rows){
   const key=sourceId(j);
   if(!bySource.has(key))bySource.set(key,[]);
   bySource.get(key).push(j);
 }
 const episodes=[...bySource.values()].map(versions=>{
    const current=versions.find(j=>!j.previous&&!j.redo?.clip)||versions[0];
    versions.sort((a,b)=>(b.redo?.created||0)-(a.redo?.created||0));
    return {current,versions};
 }).sort((a,b)=>chronological(a.current,b.current));
 const group=queueRows(rows)[0],show=group.series;
 const eligible=episodes.filter(({current:j})=>!j.offline&&!j.skipped&&!show.skipped);
 const finished=episodes.filter(({current:j})=>['Complete','Archived'].includes(j.stage)).length;
 const key=episodes.find(({current:j})=>!j.offline)?.current.key;
 const actions=key?firstButton(group)+'<button data-group="'+key+'">'+(show.skipped?'Restore':'Skip')+' series</button>'+
   (eligible.length?'<button class="primary" data-redo="series" data-count="'+eligible.length+'" data-key="'+key+'">'+icon('refresh',16)+'Restart series</button>':''):'';
 const summary='<section class="panel showPanel"><div class="between"><div><small>Series controls</small><h2>'+esc(show.label)+'</h2></div><div class="line">'+actions+'</div></div>'+
   '<progress aria-label="Series completion" value="'+finished+'" max="'+episodes.length+'"></progress><div class="showStats"><span>'+finished+' / '+episodes.length+' episodes complete</span>'+
   '<span>'+group.clips.length+' Shorts</span>'+seriesTime(folderId)+(group.failures?pill(group.failures+' failed','bad'):'')+'</div></section>';
 const seasons=[...new Set(episodes.map(e=>String(e.current.priority?.[1]||0)))];
 const list=episodes.filter(e=>(!seasonFilter||String(e.current.priority?.[1]||0)===seasonFilter)&&matching(e.versions));
 const selected=list.find(e=>sourceId(e.current)===selectedSource)||list.find(e=>e.versions.some(v=>v.active))||list[0];
 if(selected)selectedSource=sourceId(selected.current);
 const picker='<div class="between"><h2>Episodes</h2><select id="seasonFilter" aria-label="Season"><option value="">All seasons</option>'+
   seasons.map(n=>'<option value="'+n+'" '+(n===seasonFilter?'selected':'')+'>'+(n==='0'?'Specials':'Season '+n)+'</option>').join('')+'</select></div>';
 const items=list.map(({current:j,versions})=>{
   const focus=versions.find(v=>v.active)||versions.find(v=>v.redo?.clip&&!v.skipped&&!['Complete','Archived'].includes(v.stage))||j;
   return '<button class="episodePick" aria-current="'+(selectedSource===sourceId(j))+'" data-source="'+sourceId(j)+'"><span><b>'+esc(nameOf(j))+'</b>'+
     '<small>'+versions.reduce((n,v)=>n+v.clips.length,0)+' Shorts'+(versions.length>1?' · '+versions.length+' versions':'')+'</small></span>'+status(focus)+'</button>';
 }).join('');
 const j=selected?.current;
 const detail=!j?empty('search','No matching episodes','Try a different season or search.'):
   '<div class="episodeHeading"><h2>'+esc(nameOf(j))+'</h2><p>'+esc(j.source)+'</p><div class="line"><button data-episode="'+j.key+'">Episode controls '+icon('next',14)+'</button>'+
   redoButton(j)+jobLink(j.key)+'</div></div>'+selected.versions.map(versionBlock).join('');
 return '<div class="queueNav">'+back+link('system','Editing settings')+'</div>'+summary+
   '<div class="seriesGrid"><section class="panel episodeRail">'+picker+'<div id="episodeList">'+items+'</div></section><section class="panel episodeDetail">'+detail+'</section></div>';
}
document.addEventListener('change',ev=>{
 if(ev.target.id==='seasonFilter'){seasonFilter=ev.target.value;selectedSource='';draw();if($('episodeList'))$('episodeList').scrollTop=0}
});
