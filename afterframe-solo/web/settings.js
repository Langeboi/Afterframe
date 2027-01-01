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
 const s=state.settings,auto=state.nodes.controller?.automatic||{};
 const number=(k,l,min,max)=>field(k,l,d[k],'number','required min="'+min+'" max="'+max+'"');
 return head('Local models')+'<div class="fields">'+
 field('speech','Whisper transcription',d.speech,modelOptions(s.speech,auto.speech,m=>m))+
 pair(field('ranking','Scene selection',d.ranking,{auto:'Automatic',ollama:'Ollama required',lightweight:'Dialogue rules'}),
 field('model','Qwen model',d.model,modelOptions(s.models,auto.llm)))+
 field('pull','Download missing local models',d.pull,'check')+
 '<small>Automatic picks by free GPU memory and RAM on the server. The name after Automatic is what new jobs will use.</small>'+
 '<small>Qwen 3 · 14B and 30B MoE do not fit in a 6 GB card. Ollama keeps the rest in system RAM (about 6 GB and 16 GB) and runs it on the CPU, so ranking takes several times longer. 30B MoE uses only 3B per word and is usually the faster of the two.</small></div>'+
 head('Editing')+'<div class="fields">'+
 field('episodeOrder','TV episode order',d.episodeOrder,{chronological:'Pilot first · season and episode',newest:'Newest first'})+
 pair(number('minimum','Minimum seconds',30,58),number('maximum','Usual maximum (seconds)',31,59))+
 number('contextMax','Extra context limit (seconds)',59,120)+
 '<small>With a usual maximum of 59s, the editor can extend a scene for essential setup or a late answer. Set the context limit to 59s or choose a shorter usual maximum to disable extensions.</small>'+
 pair(number('score','Minimum score',0,100),number('limit','Shorts per video, up to',1,10))+
 field('style','Editing style',d.style,{close:'Close · Cinematic framing and lower captions',focus:'Focus · Shot framing and live captions',poster:'Poster · Full scene and headline'})+
 field('framing','Picture size',d.framing,{medium:'Medium · most of the scene, larger than the old letterbox',large:'Large · full screen and close-ups'})+
 field('mirror','Mirror the picture',d.mirror,{always:'Back and forth every few cuts',alternate:'Every other Short',off:'Off'})+
 '<small>Flips the scene left to right so it looks different from the broadcast. Captions and labels stay readable. On-screen signs and text in the show appear reversed.</small>'+
 pair(field('fade','Ending fade',d.fade,{'1':'1 second','1.25':'1.25 seconds','1.5':'1.5 seconds',off:'Off'}),
 field('soundtrack','Background music',d.soundtrack,{auto:'Automatic · scene mood',ambient:'Ambient',tension:'Tension',off:'Original audio only'}))+
 '<small>The picture fades after the last line when possible. A quiet original score dips under dialogue. Turn it off for shows with a strong soundtrack.</small>'+
 '<small>TV and movies use English audio only. Whisper checks untagged tracks. Files without a verified English track are held for review.</small>'+
 field('profanity','Mask swear words and bleep speech',d.profanity,'check')+
 field('storyShorts','Experimental · make a story Short from each TV episode',d.storyShorts,'check')+
 pair(number('storyMax','Story Short length limit (seconds)',60,175),number('storyClips','Separate Shorts alongside a story',0,9))+
 '<small>The story Short follows one storyline through the episode: how it starts, what changes in the middle and how it pays off at the end. It can run past a minute, up to this limit. When no storyline turns up moment by moment, Qwen tries to stitch the best scenes together into one. Episodes with a story get the story plus this many separate Shorts. Episodes without one keep the usual number of Shorts.</small>'+
 field('audio','Listen for laughter, raised voices and sudden silences',d.audio,'check')+
 '<small>Measures the loudness of the English track to spot reactions after a line, shouting and dramatic pauses. These are hints for choosing scenes, never proof. When subtitles are reused it reads the audio once more.</small>'+
 field('vision','Episode frame analysis',d.vision,{auto:'Automatic · installed vision models only',off:'Dialogue only','moondream:latest':'Moondream · download if allowed'})+
 '<small>Qwen looks for related events. Vision samples a frame every eight seconds and can take longer. Dialogue rules skip both passes.</small>'+
 field('brand','On-screen label',d.brand,'text','required maxlength="24"')+
 field('captions','Burn in timed captions',d.captions,'check')+
 number('captionLead','Show captions early (ms)',0,200)+
 '<small>Each phrase appears together. The default lead is 160 ms. Use a smaller value if captions appear too early. Exported SRT times stay tied to the audio.</small>'+
 '<small>Applies to new jobs. Saved transcripts and edit plans are reused on retries. Cuts follow dialogue boundaries and include brief padding.</small></div>'+
 head('Storage')+'<div class="fields">'+
 field('deleteUploaded','Delete local copies of Shorts after they upload to YouTube',d.deleteUploaded,'check')+
 '<small>Checks every five minutes, including Shorts uploaded before you turn this on. Removes the local video, preview and draft once YouTube confirms the upload. Nothing is removed from YouTube, and Shorts waiting for a Studio check stay. Uploaded Shorts then leave the Shorts library.</small></div>';
}
function channelCard(destination,con,label){
 const ch=con.channel;
 const button=(op,text,primary=false)=>'<button data-account="'+op+'" data-destination="'+destination+'" class="'+(primary?'primary':'')+'">'+text+'</button>';
 return '<section class="panel">'+head(label,pill(ch.id?'Connected':'Local only',ch.id?'good':''))+
 '<div class="fields"><div class="channel"><span>'+icon('youtube',29)+'</span><div><h3>'+esc(ch.name||'No channel connected')+'</h3><small>'+esc(ch.id||(con.configured?'Sign in with Google and pick the channel for these videos.':'Add your Google client first. Studio exports work without it.'))+'</small></div></div>'+
 (ch.checked?'<small>Checked '+esc(new Date(ch.checked*1000).toLocaleString())+'</small>':'')+
 '<div class="line">'+(con.configured?button('connect',ch.id?'Switch channel':'Connect YouTube',!ch.id):'')+
 (con.token?button('verify','Check connection')+button('disconnect','Disconnect'):'')+'</div>'+
 '<output role="status" id="accountStatus-'+destination+'"></output></div></section>';
}
function setupSteps(){
 const con=state.settings.connection;
 const steps=[['Add your Google client',con.configured],['Connect your YouTube channel',!!con.channel.id],
   ['Choose the audience under Video defaults',!!state.settings.youtube.audience]];
 if(steps.every(([,done])=>done))return '';
 return '<section class="panel">'+head('Set up YouTube',pill(steps.filter(([,d])=>d).length+' of 3 done'))+'<div class="fields"><ol class="steps">'+
 steps.map(([text,done])=>'<li class="'+(done?'good':'')+'">'+(done?'✓ ':'')+esc(text)+'</li>').join('')+'</ol>'+
 '<small>Then upload a Short by hand from the Shorts library, or turn on auto-upload.</small></div></section>';
}
function clientPanel(){
 const con=state.settings.connection;
 const kind=con.client==='installed'?'Desktop app client':con.client==='web'?'Web application client':'';
 const guide='<ol><li>In <a class="link" target="_blank" rel="noreferrer" href="https://console.cloud.google.com/apis/library/youtube.googleapis.com">Google Cloud</a>, create or pick a project and enable <b>YouTube Data API v3</b>.</li>'+
 '<li>Open <a class="link" target="_blank" rel="noreferrer" href="https://console.cloud.google.com/auth/audience">Google Auth Platform</a>, choose <b>External</b> and add your own Google account as a test user. To stay connected for more than seven days, set the publishing status to <b>In production</b>. Google then warns that the app is unverified, which is fine for your own channel.</li>'+
 '<li>Under <a class="link" target="_blank" rel="noreferrer" href="https://console.cloud.google.com/auth/clients">Clients</a>, create a client of type <b>Desktop app</b> and download its JSON. No redirect URI is needed.</li>'+
 '<li>Choose that file below, or paste its contents, and save.</li></ol>';
 const form='<div class="field">Client JSON<textarea id="clientJson" rows="4" spellcheck="false" placeholder="{&quot;installed&quot;:{&quot;client_id&quot;:…}}"></textarea></div>'+
 '<div class="line"><label class="button">Choose file<input type="file" id="clientFile" accept=".json,application/json" hidden></label>'+
 '<button data-account="client" class="primary">Save client</button></div>';
 return '<section class="panel">'+head('Google client',pill(kind||'Not added',kind?'good':''))+'<div class="fields">'+
 (kind?'<p>'+esc(kind)+' · <small>'+esc(con.clientId)+'</small></p>'+
   (con.client==='web'?'<small>Web clients only work at '+esc(con.callback.replace(/\/youtube\/callback$/,''))+'. A Desktop app client works at any local address.</small>':'')+
   '<details><summary>Replace client</summary>'+guide+form+'<small>A different client disconnects every channel.</small></details>':
   '<p>Solo uploads through your own free Google Cloud client. This takes about five minutes, once.</p>'+guide+form)+
 '<output role="status" id="accountStatus-client"></output></div></section>';
}
// An extra TV & movies card appears once the channel before it is connected, or while it still holds a token.
function extraCard(name,con,label,previous){
 return con&&(previous||con.token)?channelCard(name,con,label):'';
}
function extraChannels(){
 return [['media2',state.settings.secondConnection],['media3',state.settings.thirdConnection]]
   .filter(([,con])=>con?.channel.id).map(([name,con])=>[name,con.channel]);
}
function connectionPanel(){
 const oauth=new URLSearchParams(location.hash.split('?')[1]).get('oauth');
 const feedback=oauth==='failed'?'<p class="bad">Connection failed. Tick both permissions, and pick a different channel for each destination. Activity logs have the details.</p>':
   oauth==='connected'?'<p class="good">Channel connected.</p>':'';
 return setupSteps()+feedback+'<section class="panel" id="publishMode"></section><section class="panel" id="uploadOrder"></section>'+clientPanel()+
 channelCard('media',state.settings.connection,'TV & movies')+
 extraCard('media2',state.settings.secondConnection,'TV & movies · second channel',state.settings.connection.channel.id)+
 extraCard('media3',state.settings.thirdConnection,'TV & movies · third channel',state.settings.secondConnection?.channel.id)+
 '<section class="panel"><div class="fields"><p>Up to three TV & movies channels share the same Shorts, and each Short goes to only one of them. Connecting, switching or disconnecting a channel turns off auto-upload.</p></div></section>'+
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
   if(op==='limits'){
     const limits=Object.fromEntries([...$('health').querySelectorAll('input[data-limit]')].map(el=>[el.dataset.limit,el.valueAsNumber]));
     const total=Object.values(limits).reduce((a,b)=>a+b,0);
     if(Object.values(limits).some(n=>!Number.isInteger(n)||n<1||n>100)){notice($('modeStatus'),'Choose between 1 and 100 Shorts a day for each channel.',true);return}
     if(total>100){notice($('modeStatus'),'The channels share 100 uploads a day. These add up to '+total+'.',true);return}
     try{
       state.settings=await post('settings/autopilot',{limits});
       refreshMode();
       notice($('modeStatus'),'Daily limits saved.');
     }catch(err){notice($('modeStatus'),err.message,true)}
     return;
   }
   if(op==='limit'){
     const perDay=$('perDayLimit').valueAsNumber;
     if(!Number.isInteger(perDay)||perDay<1||perDay>100){notice($('modeStatus'),'Choose between 1 and 100 Shorts a day.',true);return}
     try{
       state.settings=await post('settings/autopilot',{perDay});
       refreshMode();
       notice($('modeStatus'),'Daily limit saved. Uploads now run about every '+state.settings.autopilot.gapMinutes+' min per channel.');
     }catch(err){notice($('modeStatus'),err.message,true)}
     return;
   }
   const destination=ev.target.closest('button').dataset.destination;
   const panel=$('health'),out=$('accountStatus-'+(op==='client'?'client':destination));
   if(op==='client'&&!$('clientJson').value.trim()){notice(out,'Choose or paste the client JSON first.',true);return}
   if(op==='connect'&&status.textContent==='Unsaved changes'&&!confirm('Leave without saving your changes?'))return;
   if(op==='disconnect'&&!confirm('Remove the saved token from Solo? You can also revoke access in your Google account.'))return;
   notice(out,'Working…');
   try{
     const body=op==='client'?{json:$('clientJson').value}:op==='connect'?{destination,origin:location.origin}:{destination};
     const result=await post('settings/'+op,body);
     if(op==='connect'){location.assign(result.url);return}
     state.settings=result;
     panel.innerHTML=connectionPanel();
     refreshMode();
     await update();
     if(op==='client')notice($('accountStatus-client'),'Client saved. Now connect your channel.');
   }catch(err){notice(out,err.message,true)}
 };
 if(yt)$('health').onchange=async ev=>{
   if(ev.target.id!=='clientFile'||!ev.target.files[0])return;
   $('clientJson').value=await ev.target.files[0].text();
 };
}
function showEditor(j,c,buttons){
 const key=j.key,n=c.index,target=key+'/'+n,local=['Scheduled','Queued','Local'].includes(c.status);
 const extra=j.destination==='media'?extraChannels():[];
 const channel=j.destination==='retired'?{}:state.settings.connection.channel;
 const info='<div class="line">'+pill(c.status,local?'':'wait')+
 (c.genre?pill(c.genre):'')+(Number.isFinite(c.score)?pill('Score '+c.score):'')+
 clipTime(c,true)+jobLink(key)+'</div>'+editInfo(c)+syncInfo(c.sync);
 const formHtml=(c.status==='Scheduled'?'<p class="wait">Scheduled for Autopilot. Save a draft to switch this short to manual review.</p>':c.status==='Queued'?'<p class="wait">In the upload queue. Auto-upload sends it in its next free slot.</p>':'')+'<form id="draftForm"><fieldset class="fields" '+(local?'':'disabled')+'>'+
 field('title','Video title',c.title,'text','maxlength="100" required')+
 field('description','Description',c.description,'textarea')+ytFields(c)+'</fieldset>'+
 '<div class="line">'+(local?'<button class="primary">Save draft</button>':'')+
 '<a class="button" download href="/video/'+target+'">'+icon('download',16)+'MP4</a>'+
 '<a class="button" id="bundle" download href="/export/'+target+'">'+icon('download',16)+'Studio ZIP</a></div>'+
 '<output role="status"></output></form>';
 dialog(nameOf(j)+' · Short '+n,'<div class="player"><div><video src="/video/'+target+'" controls playsinline preload="metadata"></video>'+
 '<div class="line">'+buttons+redoButton(j,c)+'<button class="danger" id="deleteLocal" title="Delete key" '+(c.status==='Check Studio'?'disabled':'')+'>'+icon('trash',16)+'Delete Short</button></div>'+info+'</div><div>'+formHtml+
 (local&&channel.id?'<button id="review">'+icon('youtube')+'Review upload</button>':j.destination==='retired'?'<small>Made by a feature that has been removed. Download it to publish it yourself.</small>':local?link('youtube','YouTube settings'):'')+
 (c.status==='Check Studio'?'<div class="fields"><p class="wait">This upload did not finish. Look for it in YouTube Studio, then tell Solo what you found. Auto-upload stays paused until you do.</p><div class="line"><button id="studioFound">It is on YouTube</button><button id="studioMissing">It is not on YouTube</button></div><output id="studioStatus" role="status"></output></div>':'')+'</div></div>');
 $('modal').classList.add('wide');
 const form=$('draftForm'),out=form.querySelector('output'),review=$('review'),bundle=$('bundle');
 const base='clip/'+target+'/';
 for(const [id,found] of [['studioFound',true],['studioMissing',false]]){
   const b=$(id);
   if(b)b.onclick=async()=>{
     b.disabled=true;
     try{await post(base+'studio',{found});await update();player(key,n)}
     catch(err){notice($('studioStatus'),err.message,true);b.disabled=false}
   };
 }
 $('deleteLocal').onclick=()=>{
    // After deleting, carry on with the next Short so a batch can be reviewed in one pass.
    const i=j.clips.findIndex(x=>x.index===n),after=j.clips[i+1]||j.clips[i-1];
    deleteShorts([target],()=>{if(after)player(key,after.index)});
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
   const options={media:channel.name+' · '+channel.id};
   for(const [name,ch] of extra)options[name]=ch.name+' · '+ch.id;
   const choice=extra.length&&channel.id?'<div class="fields">'+field('destination','Channel','media',options)+'</div>':'<p>'+esc(channel.name)+' · '+esc(channel.id)+'</p>';
   dialog('Confirm one upload',choice+'<pre>'+esc(draft.title)+'\n\n'+esc(draft.description)+'</pre>'+
     '<p>Visibility · <b>'+esc(draft.privacy)+'</b><br>Audience · '+(draft.audience==='kids'?'Made for kids':'Not made for kids')+
     '<br>Notify subscribers · '+(draft.notify?'Yes':'No')+'</p>'+
     '<p>This sends the selected video to Google now. Private videos are also transferred.</p>'+
     '<div class="fields">'+field('rights','I have permission to publish this clip.',false,'check')+'</div>'+
     '<div class="line"><button id="back">Back</button><button class="primary" id="sendOne" disabled>Upload this short</button></div><output role="status" id="transfer"></output>');
   const send=$('sendOne'),back=$('back'),check=$('detail').querySelector('input[name=rights]'),msg=$('transfer'),pick=$('detail').querySelector('select[name=destination]');
   back.onclick=()=>player(key,n);
   check.onchange=()=>{send.disabled=!check.checked};
   send.onclick=async()=>{
      if(!check.checked)return;
      send.disabled=back.disabled=check.disabled=true;
      notice(msg,'Uploading… Keep this window open.');
      try{
        const destination=pick?pick.value:j.destination;
        const result=await post(base+'upload',{draft,destination,channel:(Object.fromEntries(extra)[destination]||channel).id,confirm:true});
        notice(msg,'YouTube accepted the video. Video ID · '+result.id);
      }catch(err){notice(msg,err.message+' Check Studio before retrying.',true)}
      await update();
   };
 };
}
function refreshMode(){
 drawUploadOrder();
 const panel=$('publishMode');
 if(!panel)return;
 const a=state.settings.autopilot;
 const ready=!!state.settings.connection.channel.id&&!!state.settings.youtube.audience;
 const when=a.next_at>state.now?'Next slot · '+new Date(a.next_at*1000).toLocaleString():'Waiting for an eligible short';
 const info=!a.available?'This installation only supports manual uploads.':
 a.enabled?'Every new Short'+(a.includeThird&&a.includeSecond?' · Three TV & movies channels':a.includeSecond||a.includeThird?' · Two TV & movies channels':'')+' · '+esc(state.settings.youtube.privacy)+
   (a.ownLimits?' · Own daily limit per channel':' · Up to '+a.perDay+' a day per channel, one about every '+a.gapMinutes+' min')+'. Save a draft to hold a Short.':
 ready?'Review the channel, visibility and eligible sources before turning this on. Shorts that are already finished can be added with Add to upload queue.':
 'Connect a channel and save the audience under Video defaults to enable auto-upload.';
 const action='<button type="button" class="uploadSwitch" data-account="autopilot" role="switch" aria-label="YouTube auto-upload" aria-checked="'+a.enabled+'" '+
 ((!a.available||!ready)&&!a.enabled?'disabled':'')+'><span aria-hidden="true"></span>'+(a.enabled?'On':'Off')+'</button>';
 const html=head('Auto-upload',action)+'<div class="fields"><p>'+info+'</p>'+
 (a.enabled?'<small>'+esc(when)+'</small>'+channelCounts(a)+
   '<div class="line"><label class="field">Shorts per day, per channel<input type="number" id="perDayLimit" min="1" max="100" value="'+Number(a.perDay)+'"></label>'+
   '<button type="button" data-account="limit">Same for all</button></div>'+
   (Object.keys(a.channels||{}).length>1?'<div class="line">'+Object.entries(a.channels).map(([k,c])=>
     '<label class="field">'+esc(channelName(k))+'<input type="number" data-limit="'+esc(k)+'" min="1" max="100" value="'+Number(c.perDay)+'"></label>').join('')+
   '<button type="button" data-account="limits">Split limits</button></div><small>All channels share one Google project, which allows 100 uploads a day in total.</small>':''):'')+'<output id="modeStatus" role="status"></output></div>';
 if(panel._mode!==html){panel.innerHTML=html;panel._mode=html}
}
// Which series uploads first. The list shows titles in the order auto-upload sends them.
function drawUploadOrder(){
 const panel=$('uploadOrder');
 if(!panel)return;
 const {titles,custom}=state.uploadOrder||{titles:[],custom:false};
 panel.hidden=!titles.length&&!custom;
 const button=(move,i,label,off)=>'<button type="button" class="icon" data-upload-move="'+move+'" data-title="'+titles[i].id+'" aria-label="'+label+' '+esc(titles[i].label)+'" title="'+label+'" '+(off?'disabled':'')+'>'+icon(move,17)+'</button>';
 const last=titles.length-1;
 const rows=titles.map((t,i)=>'<li><span class="place">'+(i+1)+'</span><span class="rowLabel"><b>'+esc(t.label)+'</b><small>'+t.count+(t.count===1?' Short':' Shorts')+' waiting</small></span>'+
   button('top',i,'Upload first',!i)+button('up',i,'Move up',!i)+button('down',i,'Move down',i===last)+'</li>').join('');
 const html=head('Upload order',custom?'<button type="button" class="link" data-upload-move="auto">Back to automatic</button>':'<small>Automatic</small>')+
   '<div class="fields"><p>'+(custom?'The top title uploads all its waiting Shorts before the next one starts. New titles join at the bottom.':
     'Shorts you added by hand go first, then newly finished ones. Move a title to choose the order yourself.')+
   (titles.length&&!state.settings.autopilot.enabled?' Nothing uploads until Auto-upload is on.':'')+'</p></div>'+
   (rows?'<ol class="uploadOrder">'+rows+'</ol>':'<div class="fields"><small>No Shorts are waiting to upload.</small></div>')+'<output id="orderStatus" role="status"></output>';
 if(panel._order!==html){panel.innerHTML=html;panel._order=html}
}
async function moveUpload(button){
 const {uploadMove:move,title}=button.dataset,list=state.uploadOrder.titles.map(t=>t.id);
 const from=list.indexOf(title);
 if(move!=='auto'){
   if(from<0)return;
   list.splice(from,1);
   list.splice(move==='top'?0:Math.max(0,from+(move==='up'?-1:1)),0,title);
 }
 $('uploadOrder').querySelectorAll('button').forEach(b=>{b.disabled=true});
 let error='';
 try{
   await post('settings/upload-order',{titles:move==='auto'?[]:list});
   await update(true);
 }catch(err){error=err.message}
 const panel=$('uploadOrder');
 if(!panel)return;
 panel._order=null;
 drawUploadOrder();
 if(error)notice($('orderStatus'),error,true);
 // Keep the keyboard on the title that moved.
 const again=[...panel.querySelectorAll('[data-title="'+title+'"]')];
 (again.find(b=>b.dataset.uploadMove===move&&!b.disabled)||again.find(b=>!b.disabled))?.focus();
}
function channelName(k){
 const names={media:state.settings.connection,media2:state.settings.secondConnection,media3:state.settings.thirdConnection};
 return names[k]?.channel.name||k;
}
function channelCounts(a){
 return Object.entries(a.channels||{}).map(([k,c])=>'<small>'+esc(channelName(k))+' · '+c.today+' of '+(c.perDay||a.perDay)+' in the last 24 hours</small>').join('');
}
function reviewMode(){
 const ch=state.settings.connection.channel,defaults=state.settings.youtube;
 const second=state.settings.secondConnection?.channel.id?state.settings.secondConnection.channel:null;
 const third=state.settings.thirdConnection?.channel.id?state.settings.thirdConnection.channel:null;
 dialog('Turn on auto-upload?', '<p>'+esc(ch.name)+' · '+esc(ch.id)+'</p>'+
 '<p>Every Short from a movie or episode that starts processing from now on uploads automatically. The first verified Short can go live immediately. Shorts that are already finished or rendering stay manual. Add them with Add to upload queue in the Shorts library.</p>'+
 '<p>Each channel uploads at most the daily number below, spread evenly over 24 hours. Manual uploads count too.</p>'+
 '<p>Visibility · <b>'+esc(defaults.privacy)+'</b><br>Audience · '+(defaults.audience==='kids'?'Made for kids':'Not made for kids')+
 '<br>Notify subscribers · '+(defaults.notify?'Yes':'No')+'</p>'+
 '<form id="activate"><div class="fields">'+field('perDay','Shorts per day, per channel',state.settings.autopilot.perDay||25,'number','min="1" max="100" required')+
 '<small>25 a day means one about every hour. YouTube allows 100 uploads a day per Google project.</small>'+
 (second?field('includeSecond','Also publish to '+esc(second.name)+' · '+esc(second.id)+'. Each Short goes to one channel only.',true,'check'):'')+
 (third?field('includeThird','Also publish to '+esc(third.name)+' · '+esc(third.id)+'. Each Short goes to one channel only.',true,'check'):'')+
 field('rights','I have permission to publish all selected material.',false,'check','required')+
 field('confirm','Allow automatic '+esc(defaults.privacy)+' uploads to the selected channels.',false,'check','required')+
 '<button class="primary">Turn on auto-upload</button><output role="status"></output></div></form>');
 const form=$('activate');
 form.onsubmit=async ev=>{
    ev.preventDefault();
    const button=form.querySelector('button');
    button.disabled=true;
    try{
       state.settings=await post('settings/autopilot',{...values(form),enabled:true,channel:ch.id,secondChannel:second?.id,thirdChannel:third?.id,defaults});
       $('modal').close();
       refreshMode();
       await update();
    }catch(err){notice(form.querySelector('output'),err.message,true)}
    finally{button.disabled=false}
 };
}

// One dialog for deleting one or many local Shorts. The optional reason teaches the scene picker.
function deleteShorts(targets,done){
 if(!targets.length)return;
 const one=targets.length===1;
 const titleOf=t=>{const [k,n]=t.split('/');const j=state.jobs.find(x=>x.key===k);const c=j?.clips.find(x=>x.index===Number(n));return c?c.title.split(' | ')[0]+' · '+nameOf(j):t};
 const reasons=Object.entries(state.settings.reasons||{});
 dialog(one?'Delete this Short?':'Delete '+targets.length+' Shorts?',
  '<p><b>'+esc(one?titleOf(targets[0]):targets.slice(0,3).map(titleOf).join(', ')+(targets.length>3?' and '+(targets.length-3)+' more':''))+'</b></p>'+
  '<p>Removes the local video, preview and draft. The source and any YouTube upload stay.</p>'+
  (reasons.length?'<fieldset class="reasons"><legend>What was wrong? Optional, helps pick better scenes.</legend>'+
   reasons.map(([k,label])=>'<label class="chip"><input type="radio" name="reason" value="'+k+'">'+esc(label)+'</label>').join('')+'</fieldset>':'')+
  '<div class="line"><button data-close="1">Cancel</button><button class="danger" id="confirmDelete">'+icon('trash',16)+'Delete'+(one?'':' '+targets.length)+'</button></div><output role="status" id="deleteStatus"></output>');
 const go=$('confirmDelete');
 go.focus();
 go.onclick=async()=>{
   go.disabled=true;
   const picked=$('detail').querySelector('input[name=reason]:checked');
   const reason=picked?{reason:picked.value}:{};
   // The server takes a few hundred Shorts per request, so send big selections in parts.
   const size=500,sent=[];
   let skipped=0;
   try{
     for(let i=0;i<targets.length;i+=size){
       const part=targets.slice(i,i+size);
       if(targets.length>size)notice($('deleteStatus'),'Deleting '+Math.min(i+size,targets.length)+' of '+targets.length+'…');
       const r=await post('settings/delete-shorts',{shorts:part,...reason});
       skipped+=r.skipped||0;
       sent.push(...part);
     }
     $('modal').close();
     forget(sent);
     if(done)done();
     update(true);
     if(skipped)dialog('Shorts deleted','<p>Deleted '+(targets.length-skipped)+' Shorts. '+skipped+' were already gone or waiting for a YouTube Studio check, so they were left alone.</p><div class="line"><button data-close="1">OK</button></div>');
   }catch(err){
     // Keep what earlier parts already deleted out of view, then show the error.
     if(sent.length){forget(sent);update(true)}
     notice($('deleteStatus'),(sent.length?'Deleted '+sent.length+' of '+targets.length+'. ':'')+err.message,true);
     go.disabled=false;
   }
 };
 // Hide deleted Shorts at once and refresh in the background, so the next
 // Short opens without waiting for the full library state.
 function forget(ids){
   const gone=new Set(ids);
   for(const j of state.jobs)if(j.clips)j.clips=j.clips.filter(c=>!gone.has(j.key+'/'+c.index));
   if(picking)for(const id of ids)picking.delete(id);
   draw();
 }
}
// Download the selected Shorts as one zip. The server streams it, so the browser
// saves it straight to disk however many Shorts are selected.
async function downloadShorts(targets,button){
 if(!targets.length)return;
 if(button)button.disabled=true;
 try{
   const r=await post('settings/download-shorts',{shorts:targets});
   const a=document.createElement('a');
   a.href=r.url;a.download='';
   document.body.appendChild(a);a.click();a.remove();
   if(r.skipped)dialog('Downloading '+r.count+' Shorts','<p>'+r.skipped+' of the selected Shorts are no longer on the server, so the zip leaves them out.</p><div class="line"><button data-close="1">OK</button></div>');
 }catch(err){dialog('Could not download the Shorts','<p class="bad">'+esc(err.message)+'</p><div class="line"><button data-close="1">OK</button></div>')}
 finally{if(button)button.disabled=false}
}
function queueShorts(targets,add){
 if(!targets.length)return;
 const ap=state.settings.autopilot||{};
 post('settings/upload-queue',{shorts:targets,add}).then(async r=>{
   await update();
   let text;
   if(!add)text='Removed '+r.removed+' from the upload queue.';
   else{
     const skipped=Object.entries(r.skipped||{}).map(([why,k])=>k+' '+why).join(', ');
     text='Added '+r.added+' to the upload queue ('+r.queued+' waiting).'+(skipped?' Skipped: '+skipped+'.':'')+
       (ap.enabled?' About one every '+ap.gapMinutes+' minutes per channel.':' Turn on Auto-upload under YouTube to start sending.');
   }
   picking=null;draw();
   dialog(add?'Upload queue':'Removed from queue','<p>'+esc(text)+'</p><div class="line"><button data-close="1">OK</button></div>');
 }).catch(err=>dialog('Could not update the upload queue','<p class="bad">'+esc(err.message)+'</p><div class="line"><button data-close="1">OK</button></div>'));
}
