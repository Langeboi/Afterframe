'use strict';
function secondsLabel(n){
 if(n>=3600)return Math.floor(n/3600)+'h '+Math.floor(n%3600/60)+'m '+Math.floor(n%60)+'s';
 return n<60?n.toFixed(1)+'s':Math.floor(n/60)+'m '+Math.floor(n%60)+'s';
}
function clipTime(c,detail=false){
 const parts=[];
 if(c.elapsed_s!=null)parts.push('Ready after '+secondsLabel(c.elapsed_s));
 if(c.render_s!=null&&(detail||!parts.length))parts.push('Rendered in '+secondsLabel(c.render_s));
 return parts.length?'<small title="Time from the start of source processing through this Short">'+parts.join(' · ')+'</small>':'';
}
function timing(j){
 if(!j.elapsed_s||!j.clips.length)return '';
 return '<p>Processing time · '+secondsLabel(j.elapsed_s)+' total · '+secondsLabel(j.elapsed_s/j.clips.length)+' per short on average</p>';
}
function field(name,label,value,kind='text',extra=''){
 const attrs='name="'+name+'" '+extra;
 let control;
 if(kind==='check')return '<label class="check"><input type="checkbox" '+attrs+(value?' checked':'')+'>'+label+'</label>';
 if(typeof kind==='object'){
    const pairs=Array.isArray(kind)?kind.map(x=>[x,x==='auto'?'Automatic':x]):Object.entries(kind);
    control='<select '+attrs+'>'+pairs.map(([v,text])=>'<option value="'+esc(v)+'"'+(v===value?' selected':'')+'>'+esc(text)+'</option>').join('')+'</select>';
 }else if(kind==='textarea')control='<textarea rows="'+(name==='description'?8:4)+'" '+attrs+'>'+esc(value)+'</textarea>';
 else control='<input type="'+kind+'" '+attrs+' value="'+esc(value)+'">';
 return '<label class="field">'+label+control+'</label>';
}
function pair(...fields){return '<div class="pairs">'+fields.join('')+'</div>'}
function ytFields(d){
 return pair(field('privacy','Visibility',d.privacy,{private:'Private',unlisted:'Unlisted',public:'Public'}),
   field('audience','Audience',d.audience,{'':'Choose before upload',general:'Not made for kids',kids:'Made for kids'}))+
   pair(field('category','Category',d.category,'footer' in d?{...state.settings.categories,auto:'Automatic from genre'}:state.settings.categories),field('language','Language code',d.language,'text','placeholder="e.g. en or da"'))+
   field('tags','Tags',d.tags,'text','placeholder="Separate tags with commas"')+
   field('license','License',d.license,{youtube:'Standard YouTube license',creativeCommon:'Creative Commons Attribution'})+
   field('notify','Notify subscribers',d.notify,'check');
}
function pipelineFields(d){
 const s=state.settings;
 const number=(k,l,min,max)=>field(k,l,d[k],'number','required min="'+min+'" max="'+max+'"');
 return head('Local models')+'<div class="fields">'+
 field('speech','Whisper transcription',d.speech,s.speech)+
 pair(field('ranking','Scene selection',d.ranking,{auto:'Automatic',ollama:'Ollama required',lightweight:'Dialogue rules'}),
 field('model','Qwen model',d.model,s.models))+
 field('pull','Download missing local models',d.pull,'check')+'</div>'+
 head('Editing')+'<div class="fields">'+
 field('episodeOrder','TV episode order',d.episodeOrder,{chronological:'Pilot first · season and episode',newest:'Newest first'})+
 pair(number('minimum','Minimum seconds',30,58),number('maximum','Usual maximum (seconds)',31,59))+
 number('contextMax','Extra context limit (seconds)',59,120)+
 '<small>With a usual maximum of 59s, the editor can extend a scene for essential setup or a late answer. Set the context limit to 59s or choose a shorter usual maximum to disable extensions.</small>'+
 pair(number('score','Minimum score',0,100),number('limit','Shorts per video, up to',1,10))+
 field('style','Editing style',d.style,{close:'Close · Cinematic framing and lower captions',focus:'Focus · Shot framing and live captions',poster:'Poster · Full scene and headline'})+
 pair(field('fade','Ending fade',d.fade,{'1':'1 second','1.25':'1.25 seconds','1.5':'1.5 seconds',off:'Off'}),
 field('soundtrack','Background music',d.soundtrack,{auto:'Automatic · scene mood',ambient:'Ambient',tension:'Tension',off:'Original audio only'}))+
 '<small>The picture fades after the last line when possible. A quiet original score dips under dialogue. Turn it off for shows with a strong soundtrack.</small>'+
 '<small>TV and movies use English audio only. Whisper checks untagged tracks. Files without a verified English track are held for review.</small>'+
 field('profanity','Mask swear words and bleep speech',d.profanity,'check')+
 field('stories','Look for a three-scene story across each TV episode',d.stories,'check')+
 field('vision','Episode frame analysis',d.vision,{auto:'Automatic · installed vision models only',off:'Dialogue only','moondream:latest':'Moondream · download if allowed'})+
 '<small>Qwen looks for related events. Vision samples a frame every eight seconds and can take longer. Dialogue rules skip both passes.</small>'+
 field('brand','On-screen label',d.brand,'text','required maxlength="24"')+
 field('captions','Burn in timed captions',d.captions,'check')+
 number('captionLead','Show captions early (ms)',0,200)+
 '<small>Each phrase appears together. The default lead is 160 ms. Use a smaller value if captions appear too early. Exported SRT times stay tied to the audio.</small>'+
 '<small>Applies to new jobs. Saved transcripts and edit plans are reused on retries. Cuts follow dialogue boundaries and include brief padding.</small></div>';
}
function channelCard(destination,con,label){
 const ch=con.channel;
 const button=(op,text,primary=false)=>'<button data-account="'+op+'" data-destination="'+destination+'" class="'+(primary?'primary':'')+'">'+text+'</button>';
 return '<section class="panel">'+head(label,pill(ch.id?'Verified':'Local only',ch.id?'good':''))+
 '<div class="fields"><div class="channel"><span>'+icon('youtube',29)+'</span><div><h3>'+esc(ch.name||'No channel connected')+'</h3><small>'+esc(ch.id||'Studio exports are available offline.')+'</small></div></div>'+
 (ch.checked?'<small>Verified '+esc(new Date(ch.checked*1000).toLocaleString())+'</small>':'')+
 '<div class="line">'+(con.configured?button('connect',ch.id?'Reconnect':'Connect YouTube',!ch.id):'')+
 (con.token?button('verify','Check channel')+button('disconnect','Disconnect'):'')+'</div>'+
 '<output role="status" id="accountStatus-'+destination+'"></output></div></section>';
}
function connectionPanel(){
 const con=state.settings.connection,oauth=new URLSearchParams(location.hash.split('?')[1]).get('oauth');
 const feedback=oauth==='failed'?'<p class="bad">Connection failed. Choose a separate channel for each destination. Check the redirect URI and Activity logs.</p>':'';
 return '<section class="panel" id="publishMode"></section>'+feedback+
 (state.settings.pulse.pulseOnly?'':channelCard('media',con,'TV & movies'))+channelCard('pulse',state.settings.pulseConnection,'Pulse news')+
 '<section class="panel"><div class="fields"><p>Connect each channel separately. Pulse stays local until its own channel is verified. Connecting or disconnecting a channel turns off auto-upload.</p>'+
 '<details '+(!con.configured&&!con.token?'open':'')+'><summary>Google account setup</summary>'+
 '<ol><li>Enable YouTube Data API v3 in <a class="link" target="_blank" rel="noreferrer" href="https://console.cloud.google.com/apis/credentials">Google Cloud</a>. Create a Web application OAuth client.</li>'+
 '<li>Register this exact redirect URI and open Solo on the same origin.<code>'+esc(con.callback)+'</code></li>'+
 '<li>Save the downloaded JSON as <b>client_secret.json</b> in the server’s secrets folder. See the installation guide for permissions.</li>'+
 '<li>Refresh this page, then connect and select your channel.</li></ol></details></div></section>'+
 '<section class="panel">'+head('Local exports')+'<div class="fields"><p>Open a finished short to review its title, description and audience. Download the video and metadata as a Studio ZIP.</p>'+link('shorts','Open Shorts library')+'</div></section>';
}
function values(form){
 return Object.fromEntries([...form.elements].filter(el=>el.name).map(el=>[el.name,
 el.type==='checkbox'?el.checked:el.type==='number'?el.valueAsNumber:el.value]));
}
async function post(path,data={}){
 const r=await fetch('/api/'+path,{method:'POST',headers:{'X-Afterframe':'console','Content-Type':'application/json'},body:JSON.stringify(data)});
 const result=await r.json().catch(()=>({}));
 if(!r.ok)throw Error(result.error||'Request failed ('+r.status+').');
 return result;
}
function notice(el,text,err=false){
 el.textContent=text;
 el.className=err?'bad':'good';
}
let passwordChanged=false;
function passwordDialog(){
 const warning=window.isSecureContext?'':'<p class="wait">This HTTP connection is unencrypted. Use HTTPS or an SSH tunnel to localhost before entering a password.</p>';
 dialog('Change password',warning+
   '<form id="passwordForm" method="post"><div class="fields">'+
   '<input type="hidden" name="username" autocomplete="username" value="admin">'+
   '<label class="field">Current password<input type="password" name="current" autocomplete="current-password" required></label>'+
   '<label class="field">New password<input type="password" name="new" autocomplete="new-password" minlength="16" maxlength="128" required></label>'+
   '<small>Use 16 to 128 characters. Save this password in your password manager. The server will store only its hash.</small>'+
   '<label class="field">Confirm new password<input type="password" name="confirm" autocomplete="new-password" required></label></div>'+
   '<output role="status"></output><div class="line"><button type="button" data-close="1">Cancel</button>'+
   '<button type="submit" class="primary">Change password</button></div></form>');
 const form=$('passwordForm'),status=form.querySelector('output');
 form.elements.current.focus();
 form.onsubmit=async ev=>{
    ev.preventDefault();
    const {current,new:next,confirm}=values(form);
    if(next!==confirm){notice(status,'The new passwords do not match.',true);return}
    const button=form.querySelector('[type=submit]');
    button.disabled=true;
    try{
       await post('settings/password',{current,new:next,confirm});
       passwordChanged=true;
       form.reset();
       dialog('Password changed','<p>Sign in again as <b>admin</b> with your new password. Other devices will need it too.</p>'+
         '<div class="line"><button id="signInAgain" class="primary">Sign in again</button></div>');
       $('signInAgain').onclick=()=>location.reload();
       $('modal').addEventListener('close',()=>location.reload(),{once:true});
    }catch(err){
       notice(status,err.message,true);
       button.disabled=false;
    }
 };
}
function buildSettings(){
 const yt=page==='youtube',d=state.settings.youtube;
 const body=yt?head('Video defaults')+'<div class="fields">'+ytFields(d)+
 field('footer','Description footer',d.footer,'textarea')+
 '<small>Solo adds series and genre tags to your defaults. Save an individual draft to override them and keep the short manual.</small></div>':pipelineFields(state.settings.processing);
 $('content').innerHTML='<div class="setup"><div id="health">'+(yt?connectionPanel():system())+'</div>'+
 '<form class="panel" id="settingsForm">'+body+'<div class="save"><output role="status"></output><button class="primary">Save '+(yt?'defaults':'settings')+'</button></div></form></div>';
 const form=$('settingsForm'),status=form.querySelector('output');
 form.oninput=()=>{status.textContent='Unsaved changes';status.className='muted'};
 form.onsubmit=async ev=>{
    ev.preventDefault();
    const btn=form.querySelector('button');
    btn.disabled=true;
    try{
       state.settings=await post('settings/'+(yt?'youtube':'processing'),values(form));
       notice(status,'Saved locally');
       await update();
    }catch(err){notice(status,err.message,true)}
    finally{btn.disabled=false}
 };
 if(!yt)$('health').onclick=ev=>{
    if(ev.target.closest('#changePassword'))passwordDialog();
 };
 if(yt)$('health').onclick=async ev=>{
   const op=ev.target.closest('button')?.dataset.account;
   if(!op)return;
   if(op==='autopilot'){
     const a=state.settings.autopilot;
     if(!a.enabled){
        if(status.textContent==='Unsaved changes'){notice($('modeStatus'),'Save your defaults first.',true);return}
        return reviewMode();
     }
     try{
       notice($('modeStatus'),'Stopping after any current transfer…');
       state.settings=await post('settings/autopilot',{enabled:false});
       refreshMode();
       await update();
     }catch(err){notice($('modeStatus'),err.message,true)}
     return;
   }
   const destination=ev.target.closest('button').dataset.destination;
   const panel=$('health'),out=$('accountStatus-'+destination);
   if(op==='connect'&&location.origin!==new URL(state.settings.connection.callback).origin){
     notice(out,'Open Solo at the origin shown in the redirect URI.',true);return;
   }
   if(op==='connect'&&status.textContent==='Unsaved changes'&&!confirm('Leave without saving your changes?'))return;
   if(op==='disconnect'&&!confirm('Remove the saved token from Solo? You can also revoke access in your Google account.'))return;
   notice(out,'Working…');
   try{
     const result=await post('settings/'+op,{destination});
     if(op==='connect'){location.assign(result.url);return}
     state.settings=result;
     panel.innerHTML=connectionPanel();
     refreshMode();
     await update();
   }catch(err){notice(out,err.message,true)}
 };
}
function showEditor(j,c,buttons){
 const key=j.key,n=c.index,target=key+'/'+n,local=['Scheduled','Local'].includes(c.status);
 const channel=(j.destination==='pulse'?state.settings.pulseConnection:state.settings.connection).channel;
 const info='<div class="line">'+pill(c.status,local?'':'wait')+
 (c.genre?pill(c.genre):'')+
 clipTime(c,true)+jobLink(key)+'</div>'+editInfo(c)+syncInfo(c.sync);
 const formHtml=(c.status==='Scheduled'?'<p class="wait">Scheduled for Autopilot. Save a draft to switch this short to manual review.</p>':'')+'<form id="draftForm"><fieldset class="fields" '+(local?'':'disabled')+'>'+
 field('title','Video title',c.title,'text','maxlength="100" required')+
 field('description','Description',c.description,'textarea')+ytFields(c)+'</fieldset>'+
 '<div class="line">'+(local?'<button class="primary">Save draft</button>':'')+
 '<a class="button" download href="/video/'+target+'">'+icon('download',16)+'MP4</a>'+
 '<a class="button" id="bundle" download href="/export/'+target+'">'+icon('download',16)+'Studio ZIP</a></div>'+
 '<output role="status"></output></form>';
 dialog(nameOf(j)+' · Short '+n,'<div class="player"><div><video src="/video/'+target+'" controls playsinline preload="metadata"></video>'+
 '<div class="line">'+buttons+redoButton(j,c)+'<button class="danger" id="deleteLocal" '+(c.status==='Check Studio'?'disabled':'')+'>Delete Short</button></div>'+info+'</div><div>'+formHtml+
 (local&&channel.id?'<button id="review">'+icon('youtube')+'Review upload</button>':local?link('youtube','YouTube settings'):'')+'</div></div>');
 $('modal').classList.add('wide');
 const form=$('draftForm'),out=form.querySelector('output'),review=$('review'),bundle=$('bundle');
 const base='clip/'+target+'/';
 $('deleteLocal').onclick=()=>{
    if(!window.confirm('Delete local Short '+n+' “'+c.title+'” from '+nameOf(j)+'? This permanently removes its video, preview and local draft. The source and any YouTube upload stay intact.'))return;
    $('deleteLocal').disabled=true;
    post(base+'delete',{confirm:target}).then(async()=>{$('modal').close();await update()})
      .catch(err=>{notice(out,err.message,true);$('deleteLocal').disabled=false});
 };
 function dirty(flag){
    if(review)review.disabled=flag;
    if(flag)bundle.removeAttribute('href');else bundle.href='/export/'+target;
 }
 form.oninput=()=>{dirty(true);notice(out,'Save changes before exporting or uploading.',true)};
 form.onsubmit=async ev=>{
   ev.preventDefault();
   const btn=form.querySelector('button');
   btn.disabled=true;
   try{
     const result=await post(base+'draft',values(form));
     Object.assign(c,result);
     if(c.status==='Scheduled'){await update();player(key,n);return}
     for(const [name,value] of Object.entries(result)){
       if(typeof value==='string')form.elements.namedItem(name).value=value;
     }
     dirty(false);
     notice(out,'Draft saved locally.');
     await update();
   }catch(err){notice(out,err.message,true)}
   finally{btn.disabled=false}
 };
 if(review)review.onclick=()=>{
   const draft=values(form);
   if(!draft.audience){notice(out,'Choose an audience and save the draft first.',true);return}
   dialog('Confirm one upload','<p>'+esc(channel.name)+' · '+esc(channel.id)+'</p><pre>'+esc(draft.title)+'\n\n'+esc(draft.description)+'</pre>'+
     '<p>Visibility · <b>'+esc(draft.privacy)+'</b><br>Audience · '+(draft.audience==='kids'?'Made for kids':'Not made for kids')+
     '<br>Notify subscribers · '+(draft.notify?'Yes':'No')+'</p>'+
     '<p>This sends the selected video to Google now. Private videos are also transferred.</p>'+
     '<div class="fields">'+field('rights','I have permission to publish this clip.',false,'check')+'</div>'+
     '<div class="line"><button id="back">Back</button><button class="primary" id="sendOne" disabled>Upload this short</button></div><output role="status" id="transfer"></output>');
   const send=$('sendOne'),back=$('back'),check=$('detail').querySelector('input'),msg=$('transfer');
   back.onclick=()=>player(key,n);
   check.onchange=()=>{send.disabled=!check.checked};
   send.onclick=async()=>{
      if(!check.checked)return;
      send.disabled=back.disabled=check.disabled=true;
      notice(msg,'Uploading… Keep this window open.');
      try{
        const result=await post(base+'upload',{draft,channel:channel.id,confirm:true});
        notice(msg,'YouTube accepted the video. Video ID · '+result.id);
      }catch(err){notice(msg,err.message+' Check Studio before retrying.',true)}
      await update();
   };
 };
}
function refreshMode(){
 const panel=$('publishMode');
 if(!panel)return;
 const a=state.settings.autopilot;
 const ready=!!state.settings.connection.channel.id&&!!state.settings.youtube.audience;
 const when=a.next_at>state.now?'Next slot · '+new Date(a.next_at*1000).toLocaleString():'Waiting for an eligible short';
 const scope=state.settings.pulse.pulseOnly?'News station':a.includeQueue?'New files and waiting jobs':'New files only';
 const info=!a.available?'This installation only supports manual uploads.':
 a.enabled?scope+(a.includePulse?' · Pulse → '+esc(state.settings.pulseConnection.channel.name):'')+' · '+esc(state.settings.youtube.privacy)+' · One upload every '+a.interval+' min. Save a draft to hold a Short.':
 ready?'Review the channel, visibility and eligible sources before turning this on. Finished Shorts stay manual.':
 'Connect a channel and save the audience under Video defaults to enable auto-upload.';
 const action='<button type="button" class="uploadSwitch" data-account="autopilot" role="switch" aria-label="YouTube auto-upload" aria-checked="'+a.enabled+'" '+
 ((!a.available||!ready)&&!a.enabled?'disabled':'')+'><span aria-hidden="true"></span>'+(a.enabled?'On':'Off')+'</button>';
 const html=head('Auto-upload',action)+'<div class="fields"><p>'+info+'</p>'+
 (a.enabled?'<small>'+esc(when)+'</small>':'')+'<output id="modeStatus" role="status"></output></div>';
 if(panel._mode!==html){panel.innerHTML=html;panel._mode=html}
}
function reviewMode(){
 const ch=state.settings.connection.channel,defaults=state.settings.youtube,pulse=state.settings.pulseConnection.channel,only=state.settings.pulse.pulseOnly;
 dialog('Turn on auto-upload?', '<p>'+esc(ch.name)+' · '+esc(ch.id)+'</p>'+
 (only?'<p>New Pulse editions can publish automatically. Finished and in-progress jobs stay manual.</p>':'<p>New movies and episodes added to your shares or inbox will upload automatically. The first verified Short can go live immediately. Finished and in-progress jobs stay manual.</p>')+
 (pulse.id&&!only?'<p>Both channels share one interval. If both have uploads waiting, they take turns.</p>':'')+
 '<p>Visibility · <b>'+esc(defaults.privacy)+'</b><br>Audience · '+(defaults.audience==='kids'?'Made for kids':'Not made for kids')+
 '<br>Notify subscribers · '+(defaults.notify?'Yes':'No')+'</p>'+
 '<form id="activate"><div class="fields">'+field('interval','Minutes between uploads',300,'number','min="1" max="10080" required')+
 (only?'':field('includeQueue','Also include waiting files already in the media queue ('+fmt(state.jobs.filter(j=>!j.active&&j.stage==='Waiting').length)+' waiting).',false,'check'))+
 (pulse.id?field('includePulse','Publish future Pulse editions to '+esc(pulse.name)+' · '+esc(pulse.id),only,'check',only?'required':''):
 '<small>Pulse stays local. Connect the Pulse channel to include it.</small>')+
 field('rights','I have permission to publish all selected material.',false,'check','required')+
 field('confirm','Allow automatic '+esc(defaults.privacy)+' uploads to the selected channels.',false,'check','required')+
 '<button class="primary">Turn on auto-upload</button><output role="status"></output></div></form>');
 const form=$('activate');
 form.onsubmit=async ev=>{
    ev.preventDefault();
    const button=form.querySelector('button');
    button.disabled=true;
    try{
       state.settings=await post('settings/autopilot',{...values(form),enabled:true,channel:ch.id,pulseChannel:pulse.id,defaults});
       $('modal').close();
       refreshMode();
       await update();
    }catch(err){notice(form.querySelector('output'),err.message,true)}
    finally{button.disabled=false}
 };
}
