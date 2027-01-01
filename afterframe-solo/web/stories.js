'use strict';
// Long videos: idea, script, characters, narration, pictures and video, each open for review and small edits.
const TABS={brief:'Brief',script:'Script',look:'Characters',voice:'Narration',pictures:'Pictures',video:'Video'};
const REVIEW={script:'line',voice:'voice',pictures:'picture'};
let stories,storyOptions,story,storyId='',storyTab='brief',storyView='all',storyRaw='',storyBusy=0,storyError='';

const storyFile=(name,small)=>'/story/'+storyId+'/'+(small?name.replace('.jpg','-small.jpg'):name);
const lengthLabel=s=>{s=Math.round(s);return Math.floor(s/60)+':'+String(s%60).padStart(2,'0')};
const waitLabel=s=>s<90?'about '+Math.max(5,Math.round(s/5)*5)+' seconds':s<5400?'about '+Math.round(s/60)+' minutes':'about '+(s/3600).toFixed(s<36000?1:0)+' hours';
const plural=(n,one,many=one+'s')=>n+' '+(n===1?one:many);
const act=(name,text,extra='',style='')=>'<button data-do="'+name+'" '+(style?'class="'+style+'" ':'')+extra+'>'+text+'</button>';
const areaRows=(text,width=70)=>Math.min(14,Math.max(2,Math.ceil(String(text).length/width)));
function area(name,label,value,attrs='',rows){
 return '<label class="field">'+label+'<textarea data-field="'+name+'" rows="'+(rows||areaRows(value))+'" '+attrs+'>'+esc(value)+'</textarea></label>';
}
function setting(name,label,options){
 const value=story.settings[name],attrs='data-setting="'+name+'" ';
 if(options)return '<label class="field">'+label+'<select '+attrs+'>'+Object.entries(options).map(([k,v])=>'<option value="'+esc(k)+'"'+(k===value?' selected':'')+'>'+esc(v)+'</option>').join('')+'</select></label>';
 const range=storyOptions.ranges[name];
 if(range)return '<label class="field">'+label+'<input type="number" '+attrs+'min="'+range[0]+'" max="'+range[1]+'" step="'+(['minutes','takes','hold'].includes(name)?1:.05)+'" value="'+value+'"></label>';
 return '<label class="field">'+label+'<textarea '+attrs+'rows="'+areaRows(value,60)+'">'+esc(value)+'</textarea></label>';
}
const scenePictures=()=>Object.fromEntries(storyOptions.scenePictures.map(k=>[k,storyOptions.pictures[k].name]));
const heads=()=>story.scenes.filter(s=>!s.hold);
// The lines that are told over the picture of this scene.
function sharing(s){const i=story.scenes.indexOf(s);let end=i+1;while(story.scenes[end]?.hold)end++;return story.scenes.slice(i,end)}
const isDrama=()=>story.settings.kind==='drama';
const names=group=>Object.fromEntries(Object.entries(group).map(([k,v])=>[k,v.name||v]));

// Replace only the rows whose content changed. A row in which someone types or listens waits until they are done.
function patchRows(box,rows){
 const old=new Map([...box.children].map(el=>[el.dataset.row,el]));
 let at=box.firstElementChild;
 for(const [key,html,style] of rows){
    let el=old.get(key);
    old.delete(key);
    if(!el){el=document.createElement('div');el.dataset.row=key}
    if(style!==undefined&&el.className!==style)el.className=style;
    const typing=el.contains(document.activeElement)&&document.activeElement.matches('textarea,input,select');
    const playing=[...el.querySelectorAll('audio,video')].some(m=>!m.paused&&!m.ended);
    if(el._html!==html&&!typing&&!playing&&!el.querySelector('[data-unsaved]')){el.innerHTML=html;el._html=html}
    if(el===at)at=at.nextElementSibling;
    else box.insertBefore(el,at);
 }
 for(const el of old.values())el.remove();
}

async function sendStory(op,data={},id=storyId){
 storyBusy++;
 try{
    const r=await fetch('/api/stories/'+id+'/'+op,{method:'POST',headers:{'X-Afterframe':'console','Content-Type':'application/json'},body:JSON.stringify(data)});
    const answer=await r.json().catch(()=>({}));
    if(!r.ok)throw Error(answer.error||'The server answered with error '+r.status+'.');
    storyError='';
    if(answer.id&&id===storyId){story=answer;storyRaw=''}
    return answer;
 }finally{storyBusy--}
}
async function tryStory(op,data){
 try{await sendStory(op,data);drawStories();return true}
 catch(err){storyError=err.message;drawStories();return false}
}

async function loadStories(){
 if(page!=='stories'||document.hidden||storyBusy)return;
 const wanted=storyId;
 try{
    if(!storyOptions||!wanted){
       const all=await request('/api/stories');
       stories=all.stories;storyOptions=all.options;
    }
    if(wanted){
       const r=await fetch('/api/stories/'+wanted);
       if(r.status===404){location.hash='stories';return}
       if(!r.ok)throw Error('HTTP '+r.status);
       const raw=await r.text();
       // An answer from before an edit, or for a page that was left, must not replace newer content.
       if(storyBusy||wanted!==storyId)return;
       if(raw!==storyRaw){storyRaw=raw;story=JSON.parse(raw)}
    }
    drawStories();
 }catch(err){
    if(!$('story')&&!$('storyList'))$('content').innerHTML='<p>Cannot load stories. '+esc(err.message)+'</p>';
 }
}
function openStories(query){
 const id=query.get('id')||'';
 if(id!==storyId){story=null;storyRaw='';storyView='all';storyError=''}
 storyId=/^story-[0-9a-f]{8}$/.test(id)?id:'';
 storyTab=Object.hasOwn(TABS,query.get('tab'))?query.get('tab'):'brief';
 $('content').innerHTML='<p>Loading stories…</p>';
 loadStories();
 drawStories();
}

// List
function storyCard(s){
 const c=s.counts;
 const line=!c.scenes?'No script yet':plural(c.scenes,'scene')+' · '+lengthLabel(c.seconds)+' · '+c.picture+' of '+c.pictures+' pictures';
 return '<a class="clip" href="#stories?id='+s.id+'"><div class="cover">'+(s.cover?'<img loading="lazy" src="/story/'+s.id+'/'+s.cover.replace('.jpg','-small.jpg')+'" alt="">':'<div class="storyBlank">'+icon('stories',34)+'</div>')+
  '</div><div class="caption"><b>'+esc(s.title)+'</b><small>'+line+'</small>'+(s.problem?pill('Needs a look','bad'):s.videos.includes('full')?pill('Video ready','good'):'')+'</div></a>';
}
function storyList(){
 const work=storyNow();
 return '<div class="between storyIntro"><p>Narrated videos told in pictures: illustrated true stories, or realistic dramas with the same faces throughout. Check every piece, then make the video.</p>'+act('new',icon('plus',16)+'New story','','primary')+'</div>'+
   (work?'<section class="panel storyWork">'+work+'</section>':'')+
   (stories?.length?'<div class="cards">'+stories.map(storyCard).join('')+'</div>':empty('stories','No stories yet','Start with a topic, such as the tulip crash of 1637, or paste a finished script.'));
}
function newStory(){
 dialog('New story','<form id="newStory" class="fields plain">'+field('kind','Kind of story','illustrated',storyOptions.kinds)+
   '<div id="dramaNote" hidden><p>Describe an idea and Afterframe plans the plot for you to approve. Or open the ready example.</p><button type="button" id="tableNine">Create the example “Table Nine”</button></div>'+field('topic','What is the story about?','','textarea','maxlength="600" placeholder="The tulip crash in Holland, 1637. How a flower came to cost more than a house"')+
   pair(field('minutes','Length in minutes',12,'number','min="1" max="'+storyOptions.ranges.minutes[1]+'"'),field('from','Voice, models and look from',stories[0]?.id||'',{'':'Standard settings',...Object.fromEntries(stories.map(s=>[s.id,s.title]))}))+
   '<details><summary>Paste your own script instead</summary>'+field('script','Script','','textarea','placeholder="# First chapter&#10;Your narration…"')+'<small>Every sentence or two becomes a scene. In a drama, a few scenes in a row share one picture. Start a line with # to name a chapter. In a drama, start a line with “Clara:” when Clara says it.</small></details>'+
   '<output></output><div class="line"><button class="primary">Create story</button></div></form>');
 $('newStory').kind.onchange=ev=>{
    const drama=ev.target.value==='drama',f=$('newStory');
    $('dramaNote').hidden=!drama;
    f.minutes.value=storyOptions.presets[ev.target.value].minutes||storyOptions.defaults.minutes;
    f.topic.placeholder=drama?'A wedding planner finds out that the groom is the man who left her, and that her sister knew':'The tulip crash in Holland, 1637. How a flower came to cost more than a house';
 };
 $('tableNine').onclick=async ev=>{
    ev.target.disabled=true;
    try{const made=await sendStory('create',{sample:'table-nine'},'new');$('modal').close();location.hash='stories?id='+made.id+'&tab=look'}
    catch(err){$('newStory').querySelector('output').textContent=err.message;ev.target.disabled=false}
 };
 $('newStory').onsubmit=async ev=>{
    ev.preventDefault();
    const f=ev.target,button=f.querySelector('.primary');
    button.disabled=true;
    try{
       const made=await sendStory('create',{kind:f.kind.value,topic:f.topic.value,script:f.script.value,minutes:Number(f.minutes.value),from:f.from.value},'new');
       $('modal').close();
       location.hash='stories?id='+made.id+'&tab='+(made.scenes.length?'script':'brief');
    }catch(err){f.querySelector('output').textContent=err.message}
    finally{button.disabled=false}
 };
}

// What the server is doing right now, for this page and the overview.
function storyNow(link=true){
 const h=state?.nodes.controller;
 if(!h?.online||h.stage!=='Long video')return '';
 return '<div class="between"><b>'+esc(h.label)+' · '+esc(h.step)+'</b>'+(link?'<a class="link" href="#stories?id='+esc(h.story)+'">Open</a>':'')+'</div>'+
   '<progress aria-label="Progress of this step" max="'+Number(h.total||1)+'"'+(h.total?' value="'+Number(h.done)+'"':'')+'></progress><small>'+esc(h.phase||'Starting')+(h.total?' · '+h.done+' of '+h.total:'')+'</small>';
}

// Workspace
function stepCount(tab){
 const c=story.counts,n=c.scenes;
 if(tab==='script')return n?plural(n,'line'):'';
 if(tab==='look')return story.sheetState==='ready'?'Ready':story.sheetState==='changed'?'Changed':story.cast.length?'Not drawn':'';
 if(tab==='voice')return n?c.voice+'/'+n:'';
 if(tab==='pictures')return n?c.picture+'/'+c.pictures:'';
 if(tab==='video')return story.videos.full?(story.videos.full.changed?'Changed':'Ready'):story.videos.test?'Test ready':'';
 return '';
}
function storyHead(){
 const running=story.tasks,h=state?.nodes.controller,mine=h?.stage==='Long video'&&running.some(x=>x.id===h.task);
 const waiting=running.filter(x=>!(mine&&h.task===x.id));
 const n=story.scenes.length;
 return '<div class="between storyTitle"><a class="link" href="#stories">All stories</a><div class="line">'+
   (running.length?act('stop',icon('close',15)+'Stop'):act('test',icon('play',15)+'Test run')+act('full','Full run','','primary'))+
   '<button class="icon" data-do="delete" aria-label="Delete story" title="Delete story">'+icon('trash',17)+'</button></div></div>'+
   (mine?'<div class="storyWork">'+storyNow(false)+'</div>':'')+
   (waiting.length?'<div class="storyWaiting">'+waiting.map(x=>'<span class="pill">'+esc(x.name)+' · '+(state?.paused.processing?'processing is paused':'waiting')+' <button class="x" data-do="stop" data-task="'+x.id+'" aria-label="Remove from the list">'+icon('close',12)+'</button></span>').join('')+'</div>':'')+
   (story.problem?'<div class="storyProblem"><div><b>'+esc(storyOptions.tasks[story.problem.kind])+' did not finish</b><p>'+esc(story.problem.reason)+'</p><small>Everything made before that is saved. Start it again to continue.</small></div>'+act('dismiss','Dismiss')+'</div>':'')+
   (storyError?'<div class="storyProblem"><div><b>Not saved</b><p>'+esc(storyError)+'</p></div></div>':'')+
   '<nav class="storyTabs" aria-label="Steps">'+Object.entries(TABS).map(([k,name])=>'<a href="#stories?id='+story.id+'&tab='+k+'"'+(k===storyTab?' aria-current="page"':'')+'>'+name+'<small>'+stepCount(k)+'</small></a>').join('')+'</nav>'+
   (REVIEW[storyTab]&&n?'<div class="storyFilter">'+['all','review','changed',...(storyTab==='pictures'&&isDrama()?['faces']:[])].map(v=>act('view',{all:'All',review:'To review',changed:'Missing or changed',faces:'Check faces'}[v]+' '+inView(v).length,'data-view="'+v+'" aria-pressed="'+(v===storyView)+'"')).join('')+
     act('approve','Mark all shown as good')+'</div>':'');
}
function inView(view){
 const part=REVIEW[storyTab];
 if(view==='faces'&&(part!=='picture'||!isDrama()))view='all';
 return (part==='picture'?heads():story.scenes).filter(s=>view==='all'||(view==='faces'?['check','hidden','unchecked'].includes(s.faceState):view==='review'?!s.ok[part]&&(part==='line'||(part==='voice'?s.audio:s.takes.length)):
   part==='line'?s.doubt||!s.hold&&!s.shot:s[part+'State']!=='ready'));
}
const good=(s,part)=>act('good',(s.ok[part]?icon('check',14):'')+'Looks good','data-part="'+part+'" aria-pressed="'+s.ok[part]+'"','goodMark');
const stateMark=(s,what)=>s==='ready'?'':pill(s==='changed'?what+' is from before your edit':'No '+what.toLowerCase()+' yet',s==='changed'?'wait':'');
const number=s=>'<span class="sceneNumber">'+(story.scenes.indexOf(s)+1)+'</span>';

const plotText=(path,label,value,limit,rows)=>'<label class="field">'+label+'<textarea data-plot="'+path+'" maxlength="'+limit+'" rows="'+(rows||areaRows(value))+'">'+esc(value)+'</textarea></label>';
const plotLine=(path,label,value,limit)=>'<label class="field">'+label+'<input data-plot="'+path+'" maxlength="'+limit+'" value="'+esc(value)+'"></label>';
// The plan of a drama. Every field is saved on its own, and the script is written from what stands here.
function plotRows(){
 const p=story.plot,has=story.scenes.length,cards=p?.cards.length;
 const write=story.draft?act('script','Continue writing','','primary')+act('restart','Start the script over'):act('script',has?'Write a new script':'Write the script','',has?'':'primary');
 const rows=[['idea','<section class="panel">'+head('Idea')+'<div class="fields"><label class="field">Title<input data-field="title" maxlength="100" value="'+esc(story.title)+'"></label>'+area('topic','What the story is about',story.topic,'maxlength="600"')+
   area('notes','Wishes for the plot, such as people, twists or an ending it must have',story.notes,'maxlength="60000"',3)+
   pair(setting('minutes','Length in minutes'),setting('writer','Written by',storyOptions.writers))+setting('telling','Who tells it',storyOptions.telling)+
   '<div class="line">'+act('plot',p?'Plan another plot':'Plan the plot','',p?'':'primary')+(story.before?act('restore','Bring back the earlier script'):'')+'</div>'+
   '<small>The plot comes first: what is true, who hides what, and in which scene each clue and twist belongs. Read it, change it and approve it. The script is written from it.</small></div></section>']];
 if(!p)return rows;
 rows.push(['plot','<section class="panel">'+head('Plot',p.ok?pill('Approved','good'):pill('Waiting for you','wait'))+'<div class="fields">'+plotText('logline','In short',p.logline,400)+plotText('truth','What really happened',p.truth,1500)+plotText('ending','Ending',p.ending,900)+
   '<div class="line">'+(p.ok?write+act('approvePlot','Take back approval','data-ok=""'):act('approvePlot','Approve the plot','data-ok="1"','primary'))+'</div><small>'+plural(cards,'scene')+' of about '+waitLabel(story.settings.minutes*60/cards).replace('about ','')+' each. The plot gives away every twist.</small></div></section>']);
 rows.push(['plotPeople','<section class="panel">'+head('People and secrets')+'<div class="fields plotList">'+p.people.map((x,i)=>'<div class="fields">'+pair(plotLine('people.'+i+'.name','Name',x.name,40),plotLine('people.'+i+'.role','Who it is',x.role,160))+plotText('people.'+i+'.wants','Wants',x.wants,300)+plotText('people.'+i+'.hides','Hides',x.hides,300)+'</div>').join('')+'</div></section>']);
 rows.push(['plotTwists','<section class="panel">'+head('Twists')+'<div class="fields plotList">'+p.twists.map((x,i)=>'<div class="fields">'+plotText('twists.'+i+'.reveal','Twist '+(i+1),x.reveal,400)+plotText('twists.'+i+'.clues','Clues, one on each line',x.clues.join('\n'),800,Math.max(2,x.clues.length+1))+'</div>').join('')+
   '<small>Where a clue or twist appears is set in the scenes below.</small></div></section>']);
 p.cards.forEach((c,i)=>rows.push(['card-'+i,'<div class="sceneRow"><span class="sceneNumber">'+(i+1)+'</span><div class="sceneMain">'+pair(plotLine('cards.'+i+'.title','Scene',c.title,80),plotLine('cards.'+i+'.place','Place',c.place,80))+
   plotText('cards.'+i+'.happens','What happens',c.happens,700)+plotLine('cards.'+i+'.people','Who is there, with commas between',c.people.join(', '),240)+
   (c.clues.length?plotText('cards.'+i+'.clues','Clues to show in passing, one on each line',c.clues.join('\n'),900,c.clues.length+1):'')+(c.reveals.length?plotText('cards.'+i+'.reveals','What comes out',c.reveals.join('\n'),900,c.reveals.length+1):'')+
   '<div class="line sceneActions">'+act('cardAdd','Add scene after','data-n="'+i+'"')+(cards>1?act('cardRemove','Remove','data-n="'+i+'"'):'')+'</div></div></div>','scene']));
 return rows;
}
const speakers=(chosen,none)=>'<option value="">'+none+'</option>'+story.cast.filter(c=>c.kind==='person').map(c=>'<option value="'+c.id+'"'+(c.id===chosen?' selected':'')+'>'+esc(c.name)+'</option>').join('');
const speakerField=s=>isDrama()&&story.settings.telling!=='narrator'&&story.cast.some(c=>c.kind==='person')?'<label class="speaker">Said by <select data-field="by">'+speakers(s.by,'the narrator')+'</select></label>':'';
function briefTab(){
 const drafted=story.draft,has=story.scenes.length;
 const write=drafted?act('script','Continue writing','','primary')+act('restart','Start the script over'):act('script',has?'Write a new script':'Write the script','',has?'':'primary');
 if(isDrama())return plotRows();
 return [['idea','<section class="panel">'+head('Idea')+'<div class="fields">'+'<label class="field">Title<input data-field="title" maxlength="100" value="'+esc(story.title)+'"></label>'+area('topic','What the story is about',story.topic,'maxlength="600"')+
   pair(setting('minutes','Length in minutes'),setting('writer','Written by',storyOptions.writers))+
   setting('lookup','Facts from Wikipedia',{on:'Look up the topic. It is sent to Wikipedia as a search',off:'Use only my notes'})+
   '<div class="line">'+write+(story.before?act('restore','Bring back the earlier script'):'')+'</div>'+
   '<small>The script is written on your server. It also suggests the characters and a picture for every line. You can change all of it.</small></div></section>'],
  ['notes','<section class="panel">'+head('Notes and facts')+'<div class="fields">'+area('notes','Your notes. Articles, numbers or anything else the script should use',story.notes,'maxlength="60000"',6)+
   area('facts','Facts the script may use. Filled from your notes and Wikipedia when it is empty',story.facts,'maxlength="20000"',Math.max(5,areaRows(story.facts)))+
   (story.sources.length?'<div><b>Sources</b><ul class="sources">'+story.sources.map(s=>'<li><a class="link" target="_blank" rel="noreferrer" href="'+esc(s.url)+'">'+esc(s.title)+'</a></li>').join('')+'</ul></div>':'')+'</div></section>']];
}
function scriptTab(){
 if(!story.scenes.length)return [['none',empty('stories','No script yet','Write one from the Brief tab.')]];
 const undescribed=heads().filter(s=>!s.shot).length;
 const rows=[['tools','<div class="between storyTools"><small>'+plural(story.scenes.length,'line')+' · '+lengthLabel(story.counts.seconds)+' in total · '+story.counts.ok.line+' marked as good. Edits are saved when you leave a field.</small><div class="line">'+
   (undescribed?act('describe','Describe '+plural(undescribed,'picture')):'')+(isDrama()?story.plot?act('facts','Check against the plot again'):'':story.facts?act('facts','Check facts again'):'')+(story.before?act('restore','Bring back the earlier script'):'')+'</div></div>']];
 for(const s of inView(storyView)){
    const i=story.scenes.indexOf(s),opens=!i||story.scenes[i-1].chapter!==s.chapter;
    rows.push([s.id,(opens?'<input class="chapterName" data-field="chapter" aria-label="Chapter name" placeholder="Chapter name" maxlength="80" value="'+esc(s.chapter)+'">':'')+
     '<div class="sceneRow">'+number(s)+'<div class="sceneMain"><textarea data-field="line" aria-label="Line '+(i+1)+'" maxlength="600" rows="'+areaRows(s.line,95)+'">'+esc(s.line)+'</textarea>'+
     (s.doubt?'<div class="doubt"><span>Check this. '+esc(s.doubt)+'</span>'+act('undoubt','It is right')+'</div>':'')+
     '<div class="line sceneActions"><small>'+s.seconds.toFixed(1)+' s</small>'+speakerField(s)+act('rewrite','Rewrite…')+act('insert','Add line after')+act('split','Split at cursor')+
       (i+1<story.scenes.length?act('join','Join with next'):'')+(i?act('move','Up','data-by="-1"'):'')+(i+1<story.scenes.length?act('move','Down','data-by="1"'):'')+act('remove','Remove')+good(s,'line')+'</div></div></div>','scene']);
 }
 if(rows.length===1)rows.push(['none',empty('check','Nothing here','Every line is covered.')]);
 return rows;
}
const memberName=id=>story.cast.find(c=>c.id===id)?.name||'';
// Every face of one character in story order, so a slow change shows.
function faceStrip(c){
 const seen=story.scenes.flatMap((s,i)=>((s.hold?null:s.takes[s.pick])?.faces||[]).filter(f=>f.id===c.id&&f.file).map(f=>({...f,scene:i+1})));
 return seen.length?'<div><b>In the story</b><div class="faceStrip">'+seen.map(f=>'<button data-do="face" data-scene="'+f.scene+'" title="Scene '+f.scene+'"><img loading="lazy" src="'+storyFile(f.file)+'" alt="'+esc(c.name)+' in scene '+f.scene+'"><small>'+f.scene+' · '+f.score.toFixed(2)+'</small></button>').join('')+'</div></div>':'';
}
function castCard(c){
 const face=isDrama()&&c.kind==='person',picture=face?c.portraits[c.portrait]:c.picture;
 const twins=story.alike.filter(x=>face&&x.includes(c.id)).map(x=>memberName(x[0]===c.id?x[1]:x[0])).filter(Boolean);
 return '<section class="panel castCard"><div class="fields">'+(c.kind!=='person'||face?picture?'<button class="shot'+(face?' tall':'')+'" data-do="view" data-file="'+picture.file+'"><img src="'+storyFile(picture.file,true)+'" alt="'+esc(c.name)+'"></button>':'':'')+
  (face&&c.portraits.length>1?'<div class="takes">'+c.portraits.map((x,i)=>'<button data-do="portrait" data-n="'+i+'" aria-pressed="'+(i===c.portrait)+'" aria-label="Use portrait '+(i+1)+'"><img loading="lazy" src="'+storyFile(x.file,true)+'" alt=""></button>').join('')+'</div>':'')+
  '<label class="field">Name<input data-cast="name" maxlength="40" value="'+esc(c.name)+'"></label>'+
  (face?'<label class="field">Age, hair and face. Stays the same in every picture<textarea data-cast="face" maxlength="600" rows="'+areaRows(c.face,40)+'">'+esc(c.face)+'</textarea></label><label class="field">Lasting marks, drawn with extra care in every picture<input data-cast="marks" maxlength="200" placeholder="a pale scar that cuts through the left eyebrow" value="'+esc(c.marks)+'"></label>':'')+
  '<label class="field">'+(face?'Clothes':c.kind==='person'?'Hair and clothes':'What it is and how it looks')+'<textarea data-cast="looks" maxlength="600" rows="'+areaRows(c.looks,40)+'">'+esc(c.looks)+'</textarea></label>'+
  (face?'<label class="field">Voice<select data-cast="voice"><option value="own">Own voice, as described below</option>'+Object.entries(storyOptions.voices).map(([k,v])=>'<option value="'+k+'"'+(k===c.voice?' selected':'')+'>'+esc(v)+'</option>').join('')+'</select></label>'+
    (c.voice==='own'?'<label class="field">How the voice sounds<textarea data-cast="speech" maxlength="500" rows="'+areaRows(c.speech,40)+'" placeholder="A woman in her thirties with a warm, low voice and a light British accent">'+esc(c.speech)+'</textarea></label>':''):'')+
  (twins.length?'<div class="doubt"><span>Looks a lot like '+esc(twins.join(' and '))+'. Give one of them another age, hair colour or face shape, or the pictures may mix them up.</span></div>':'')+
  '<div class="line">'+(c.kind!=='person'||face?(c.state==='ready'?'':stateMark(c.state,face?'Portrait':'Picture'))+act('object',picture?(face?'Draw another portrait':'Draw again'):'Draw'):'')+act('uncast','Remove')+'</div>'+(face?faceStrip(c):'')+'</div></section>';
}
const castHeading=(title,about,kind,button,room=true)=>'<div class="between storyTools"><div><h2>'+title+'</h2>'+(about?'<small>'+about+'</small>':'')+'</div>'+(room?act('addCast',button,'data-kind="'+kind+'"'):'')+'</div>';
function styleRow(){
 return ['style','<section class="panel">'+head('Style of this story')+'<div class="fields">'+setting('world','Place and period')+setting('figure','How every person is drawn')+setting('look',isDrama()?'How the photographs look':'Drawing style')+
   pair(setting('sheet',isDrama()?'Model for portraits, places and objects':'Model for line-ups and objects',names(storyOptions.pictures)),setting('picture','Model for scenes',scenePictures()))+
   '<small>'+esc(storyOptions.pictures[story.settings.picture].about)+'</small><div class="line">'+act('standard',isDrama()?'Back to the standard film look':'Back to the standard stick figure style')+'</div></div></section>'];
}
function dramaTab(){
 const of=kind=>story.cast.filter(c=>c.kind===kind),people=of('person'),todo=story.cast.filter(c=>c.state!=='ready').length,f=story.counts.faces;
 const checked=f.good+f.check+f.hidden;
 return [['sheet','<section class="panel">'+head('Faces')+'<div class="fields"><p>Every picture copies each face from the portrait below. Choose portraits you like before drawing scenes, because another portrait marks that character’s pictures as changed.</p>'+
   setting('match','How closely a face must match its portrait',storyOptions.matches)+
   (checked?'<p><b>'+f.good+' of '+checked+'</b> pictures with people match their portraits.'+(f.check?' '+plural(f.check,'picture needs','pictures need')+' a look.':'')+(f.hidden?' '+f.hidden+' hide a face.':'')+'</p>':'')+
   '<div class="line">'+(todo?act('cast','Draw '+plural(todo,'missing or changed picture'),'','primary'):'')+(story.scenes.some(s=>s.takes.length)?act('recheck','Compare all faces again'):'')+'</div>'+
   '<small>A face that does not match is redrawn inside its picture, and then the whole picture up to three times. The best one is kept for you to judge. The number is the likeness: 1 is identical, and the same person is usually above 0.36.</small></div></section>'],
  ['people',castHeading('Characters','Invented adults only. Different ages, hair colours and face shapes help.','person','Add character',people.length<6)],
  ...people.map(c=>[c.id,castCard(c),'castCell']),
  ['places',castHeading('Places','Locations that return. Each scene there copies from this picture.','place','Add place')],
  ...of('place').map(c=>[c.id,castCard(c),'castCell']),
  ['things',castHeading('Objects','Things that matter in the plot, such as a letter.','thing','Add object')],
  ...of('thing').map(c=>[c.id,castCard(c),'castCell']),
  styleRow()];
}
function lookTab(){
 if(isDrama())return dramaTab();
 const people=story.cast.filter(c=>c.kind==='person'),things=story.cast.filter(c=>c.kind==='thing'),sheet=story.sheets[story.sheet];
 return [['sheet','<section class="panel">'+head('Character line-up',stateMark(story.sheetState==='none'?'ready':story.sheetState,'Line-up'))+'<div class="fields">'+
   (sheet?'<button class="shot wide" data-do="view" data-file="'+sheet.file+'"><img src="'+storyFile(sheet.file)+'" alt="All characters side by side"></button>':'')+
   (story.sheets.length>1?'<div class="takes">'+story.sheets.map((x,i)=>'<button data-do="sheet" data-n="'+i+'" aria-pressed="'+(i===story.sheet)+'" aria-label="Use line-up '+(i+1)+'"><img loading="lazy" src="'+storyFile(x.file,true)+'" alt=""></button>').join('')+'</div>':'')+
   '<div class="line">'+(people.length?act('cast',sheet?'Draw another line-up':'Draw the line-up','','primary'):'')+'</div>'+
   '<small>Every scene copies its characters from this picture, so check it before a full run. Another line-up marks the pictures with characters as changed.</small></div></section>'],
  ['people',castHeading('Characters','','person','Add character',people.length<6)],
  ...people.map(c=>[c.id,castCard(c),'castCell']),
  ['things',castHeading('Objects','Things that must look the same every time and are easy to get wrong.','thing','Add object')],
  ...things.map(c=>[c.id,castCard(c),'castCell']),
  styleRow()];
}
// What the face check says about one picture.
function faceMark(s){
 if(s.faceState==='none')return '';
 if(s.faceState==='unchecked')return pill('Faces not checked','wait');
 return (s.takes[s.pick].faces||[]).map(f=>f.score===null?pill(memberName(f.id)+': face not visible','wait'):
   pill(memberName(f.id)+' '+f.score.toFixed(2),f.score>=storyOptions.limits[story.settings.match]-(f.turned?storyOptions.turned:0)?'good':'bad')).join('');
}
function voiceTab(){
 if(!story.scenes.length)return [['none',empty('stories','No script yet','The narration follows the script.')]];
 const missing=story.scenes.filter(s=>s.voiceState!=='ready').length,samples=story.samples;
 const rows=[['voice','<section class="panel">'+head('Voice')+'<div class="fields">'+(isDrama()?'<label class="field">Who narrates<select data-field="narrator">'+speakers(story.narrator,'Someone outside the story, with the voice below')+'</select></label>'+setting('telling','Who tells it',storyOptions.telling):'')+
   pair(setting('voice',isDrama()?'Voice of an outside narrator':'Voice',storyOptions.voices),pair(setting('speed','Speed'),setting('pause','Pause after a line')))+setting('tone','How Ryan and Aiden should speak')+
   '<div class="line">'+act('record',missing?'Record '+plural(missing,'line'):'All lines are recorded',missing?'':'disabled','primary')+act('listen',icon('play',14)+'Listen to all')+act('voices','Compare all voices')+'</div>'+
   (Object.keys(samples).length?'<div class="samples">'+Object.entries(samples).map(([k,x])=>'<div><b>'+esc(storyOptions.voices[k])+'</b><audio controls preload="none" src="'+storyFile(x.file)+'"></audio>'+act('useVoice',k===story.settings.voice?'In use':'Use','data-voice="'+k+'" '+(k===story.settings.voice?'disabled':''))+'</div>').join('')+'</div>':'')+
   '<small>Another voice marks every line for recording again. Speed and pauses change without recording.</small></div></section>']];
 for(const s of inView(storyView))rows.push([s.id,'<div class="sceneRow">'+number(s)+'<div class="sceneMain"><p class="spoken">'+(s.by&&story.settings.telling!=='narrator'?'<b>'+esc(memberName(s.by))+':</b> ':'')+esc(s.line)+'</p>'+
   '<div class="line">'+(s.audio?'<audio controls preload="none" src="'+storyFile(s.audio.file)+'"></audio><small>'+s.audio.seconds.toFixed(1)+' s</small>':'')+stateMark(s.voiceState,'Recording')+'</div>'+
   '<div class="voiceFields"><label class="field">Say it like this instead<input data-field="say" maxlength="600" placeholder="For names the voice gets wrong, such as Haar-lem" value="'+esc(s.say)+'"></label>'+
   '<label class="field">Pause after<input data-field="pause" type="number" min="0" max="10" step="0.05" placeholder="'+story.settings.pause+'" value="'+(s.pause??'')+'"></label></div>'+
   '<div class="line sceneActions">'+act('record',s.audio?'Record again':'Record','data-scene="1"')+good(s,'voice')+'</div></div></div>','scene']);
 return rows;
}
function cameraChoices(s,x){
 const list=[['','the whole picture'],['left','the left'],['middle','the middle'],['right','the right'],...story.cast.filter(c=>c.kind==='person'&&(s.who.includes(c.id)||c.id===x.focus)).map(c=>[c.id,c.name]),['spot',x.focus.startsWith('at:')?'the spot you chose':'a spot you tap…']];
 const now=x.focus.startsWith('at:')?'spot':x.focus;
 return list.map(([k,v])=>'<option value="'+k+'"'+(k===now?' selected':'')+'>'+esc(v)+'</option>').join('');
}
function picturesTab(){
 if(!story.scenes.length)return [['none',empty('stories','No script yet','The pictures follow the script.')]];
 const c=story.counts,rows=[['tools','<section class="panel"><div class="fields">'+pair(setting('picture','Picture model',scenePictures()),setting('takes','Versions of each picture'))+setting('hold','Seconds that each picture stays. 0 gives every line its own')+
   '<div class="line">'+act('share','Share the lines out again')+act('drawAll',c.draw?'Draw '+plural(c.draw,'picture'):'All pictures are drawn',c.draw?'':'disabled','primary')+'</div>'+
   '<small>'+esc(storyOptions.pictures[story.settings.picture].about)+(c.kept?' '+plural(c.kept,'picture')+' marked as good will stay, although the description changed since.':'')+'</small></div></section>']];
 for(const s of inView(storyView)){
    const take=s.takes[s.pick],lines=sharing(s);
    rows.push([s.id,'<div class="sceneRow">'+number(s)+'<div class="sceneMain pictureRow"><div>'+(take?'<button class="shot" data-do="look"><img loading="lazy" src="'+storyFile(take.file,true)+'" alt="Picture of scene '+(story.scenes.indexOf(s)+1)+'">'+(s.takes.length>1?'<span class="duration">'+(s.pick+1)+' of '+s.takes.length+'</span>':'')+'</button>':'<div class="shot none">'+icon('stories',28)+'</div>')+'<div class="faceMarks">'+stateMark(s.pictureState,'Picture')+faceMark(s)+'</div></div>'+
     '<div class="pictureText"><ol class="told">'+lines.map((x,n)=>'<li><p class="spoken">'+(x.by&&story.settings.telling!=='narrator'?'<b>'+esc(memberName(x.by))+':</b> ':'')+esc(x.line)+'</p><div class="line"><label class="speaker">Camera on <select data-focus="'+x.id+'">'+cameraChoices(s,x)+'</select></label>'+
       (n?act('ownPicture','Own picture from here','data-id="'+x.id+'"'):story.scenes[0]===s?'':act('joinPicture','Use the picture above','data-id="'+x.id+'"'))+'</div></li>').join('')+'</ol>'+area('shot','What the picture shows',s.shot,'maxlength="1500"',areaRows(s.shot,62))+
     (story.cast.length?'<div class="who">'+story.cast.map(m=>'<label class="check"><input type="checkbox" data-who="'+m.id+'"'+(s.who.includes(m.id)?' checked':'')+'>'+esc(m.name)+'</label>').join('')+'</div>':'')+
     '<label class="field">Text label on the picture<input data-field="label" maxlength="60" placeholder="Usually empty" value="'+esc(s.label)+'"></label>'+
     '<div class="line sceneActions">'+act('describeOne',s.shot?'Describe again':'Describe')+act('redraw',take?'Draw again':'Draw')+(take?act('look','Change or compare…'):'')+good(s,'picture')+'</div></div></div></div>','scene']);
 }
 return rows;
}
function videoCard(kind,label){
 const v=story.videos[kind];
 if(!v)return '';
 const url=storyFile(kind+'.mp4')+'?v='+v.made;
 return '<section class="panel">'+head(label,v.changed?pill('Something changed since','wait'):'<small>'+esc(new Date(v.made*1000).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'short'}))+'</small>')+
   '<div class="fields"><video controls preload="metadata" src="'+url+'"></video><small>'+lengthLabel(v.seconds)+' · '+plural(v.scenes,'scene')+' · '+(v.size/1048576).toFixed(0)+' MB'+(v.saved?' · Also saved as Long videos/'+esc(v.saved):'')+'</small>'+
   '<div class="line"><a class="button" href="'+storyFile(kind+'.mp4')+'?download=1">'+icon('download',15)+'Video</a><a class="button" href="'+storyFile(kind+'.srt')+'?download=1">'+icon('download',15)+'Subtitles</a></div></div></section>';
}
function videoTab(){
 const c=story.counts,ready=c.scenes&&story.scenes.every(s=>s.audio)&&heads().every(s=>s.takes.length),p=story.publish;
 return [['full',videoCard('full','Full video')],['test',videoCard('test','Latest test')],
  ['make','<section class="panel">'+head('Make the video')+'<div class="fields">'+pair(setting('motion','Movement',{off:'Still pictures',slow:'Slow camera'}),setting('music','Music',{off:'None',ambient:'Calm',tension:'Tense'}))+
   setting('share','While a full run draws',{turns:'Make one TV or movie title every hour',first:'Finish the story first'})+
   '<div class="line">'+act('join','Join what is there',ready&&!story.tasks.length?'':'disabled')+'</div><small>Joining uses the recordings and pictures as they are, also those marked as changed. A full run brings everything up to date first.</small></div></section>'],
  ['publish','<section class="panel">'+head('Text for YouTube')+'<div class="fields">'+'<label class="field">Title<input data-field="publish-title" maxlength="100" value="'+esc(p.title)+'"></label>'+area('publish-description','Description',p.description,'maxlength="4800"',7)+
   (story.chapters.length?'<div class="chapters"><b>Chapters</b><pre>'+esc(chapterText())+'</pre></div>':'')+'<div class="line">'+act('copy','Copy description and chapters')+'</div><small>Long videos are not uploaded by Afterframe. Download the file and add it in YouTube Studio.</small></div></section>']];
}
const chapterText=()=>story.chapters.map(([at,name])=>at+' '+name).join('\n');

function drawStories(){
 if(page!=='stories'||!storyOptions)return;
 if(!storyId){
    if(!stories)return;
    if(!$('storyList'))$('content').innerHTML='<div id="storyList"></div>';
    const html=storyList();
    if($('storyList')._html!==html){$('storyList').innerHTML=html;$('storyList')._html=html}
    return;
 }
 if(!story)return;
 $('heading').textContent=story.title;
 if(!$('story'))$('content').innerHTML='<div id="story"><div id="storyHead"></div><div id="storyBody"></div></div>';
 $('storyBody').className='tab-'+storyTab;
 patchRows($('storyHead'),[['head',storyHead()]]);
 patchRows($('storyBody'),{brief:briefTab,script:scriptTab,look:lookTab,voice:voiceTab,pictures:picturesTab,video:videoTab}[storyTab]());
}

// Six lines, or more when they share fewer than three pictures.
function testEnd(){const at=heads().map(s=>story.scenes.indexOf(s)),n=story.scenes.length;return at.length===n?Math.min(6,n):at.find((x,i)=>i>=3&&x>=6)??n}
function runDialog(kind){
 const n=story.scenes.length,c=story.counts;
 const known=n&&!story.draft;
 dialog(kind==='test'?'Test run':'Full run','<form id="runForm" class="fields plain">'+
   (kind==='test'?'<p>Makes a short video from a few scenes. What it makes is kept and used in the full video.</p>'+(known?pair(field('first','From scene',1,'number','min="1" max="'+n+'"'),field('last','To scene',testEnd(),'number','min="1" max="'+n+'"')):''):
     '<p>Makes everything that is missing or changed, then the whole video. You can stop at any time and continue later. Pictures marked as good are left alone.</p>')+
   (known?'':'<p>The script is written first.</p>')+'<div id="estimate"></div><output></output><div class="line"><button class="primary">Start</button></div></form>');
 const f=$('runForm');
 const chosen=()=>kind==='test'&&known?story.scenes.slice(Math.max(0,Math.min(f.first.value,f.last.value)-1),Math.max(f.first.value,f.last.value)):story.scenes;
 const show=()=>{
    if(!known){$('estimate').innerHTML='';return}
    const list=chosen(),ids=new Set(list.map(s=>s.id)),draws=heads().filter(s=>sharing(s).some(x=>ids.has(x.id))).filter(s=>s.pictureState==='missing'||s.pictureState==='changed'&&!s.ok.picture).length*story.settings.takes;
    const voices=list.filter(s=>s.voiceState!=='ready');
    const speech=voices.reduce((t,s)=>t+s.seconds,0)*(story.speed.voice||0),drawing=draws*(story.speed.picture||0);
    const sure=(!draws||story.speed.picture)&&(!voices.length||story.speed.voice);
    $('estimate').innerHTML='<ul><li>'+plural(voices.length,'recording')+'</li>'+(['missing','changed'].includes(story.sheetState)?(isDrama()?'<li>The missing or changed portraits, places and objects</li>':'<li>A new character line-up. The pictures with characters are drawn from it</li>'):'')+'<li>'+plural(draws,'picture')+'</li><li>A video of '+lengthLabel(list.reduce((t,s)=>t+s.seconds,0))+'</li></ul>'+
      '<small>'+(sure?'Takes '+waitLabel(speech+drawing+list.length*2)+' at the speed measured on this server.'+(isDrama()?' Lasting marks and faces that do not match at first take extra drawings, up to six times as long.':''):'There is no time estimate until this model has been used once here. The first use also downloads it.')+(c.kept&&kind==='full'?' '+plural(c.kept,'changed picture')+' marked as good will stay.':'')+'</small>';
 };
 f.oninput=show;
 show();
 f.onsubmit=async ev=>{
    ev.preventDefault();
    const data={kind};
    if(kind==='test'&&known)data.scenes=chosen().map(s=>s.id);
    try{await sendStory('run',data);$('modal').close();drawStories();update()}
    catch(err){f.querySelector('output').textContent=err.message}
 };
}
function askDialog(title,label,button,send,extra=''){
 dialog(title,'<form id="askForm" class="fields plain">'+extra+field('note',label,'','textarea','maxlength="600" required')+'<output></output><div class="line"><button class="primary">'+button+'</button></div></form>');
 const f=$('askForm');
 f.note.focus();
 f.onsubmit=async ev=>{
    ev.preventDefault();
    try{await send(f.note.value);$('modal').close();drawStories();update()}
    catch(err){f.querySelector('output').textContent=err.message}
 };
}
function confirmStory(title,text,button,done){
 dialog(title,'<p>'+esc(text)+'</p><output></output><div class="line"><button data-close="1">Cancel</button><button id="confirmStory" class="primary">'+button+'</button></div>');
 $('confirmStory').onclick=async()=>{
    try{await done();$('modal').close();drawStories()}
    catch(err){$('detail').querySelector('output').textContent=err.message}
 };
}
function pictureDialog(s){
 const take=s.takes[s.pick],i=story.scenes.indexOf(s);
 if(!take)return;
 dialog('Scene '+(i+1),'<div class="fields plain"><div class="tapPicture"><img class="full" src="'+storyFile(take.file)+'" alt=""></div><a class="link" href="'+storyFile(take.file)+'" target="_blank">Open in full size</a>'+
   '<small>'+esc(storyOptions.pictures[take.model]?.name||take.model)+' · '+secondsLabel(take.seconds)+(take.change?' · Changed: '+esc(take.change):'')+(take.mended?' · Face mended: '+esc(take.mended.map(memberName).join(', ')):take.extra?' · Before the face was mended':'')+(take.tries>1?' · Best of '+take.tries+' drawings':'')+'</small>'+
   (s.takes.length>1?'<div class="takes">'+s.takes.map((x,n)=>'<button data-pick-take="'+n+'" aria-pressed="'+(n===s.pick)+'" aria-label="Use version '+(n+1)+'"><img src="'+storyFile(x.file,true)+'" alt=""></button>').join('')+'</div>':'')+
   '<form id="changeForm" class="fields plain">'+field('note','Change something in this picture','','textarea','maxlength="600" placeholder="'+(isDrama()?'The hand holds the menu upright by its edge':'Give the merchant a red hat. Remove the lamp on the table')+'"')+'<small id="spotNote">To repair a hand, a handle or another small thing, tap it in the picture first. Then only that spot is drawn again, enlarged.</small>'+
   pair(field('model','With this model',story.settings.picture,scenePictures()),field('count','Versions',1,'number','min="1" max="4"'))+
   '<output></output><div class="line"><button class="primary">Change this picture</button><button type="button" id="drawNew">Draw a new one instead</button></div>'+
   '<small>Both keep the versions you have. Pick another model to compare them on the same scene.</small></form></div>');
 $('modal').classList.add('wide');
 const f=$('changeForm');
 let spot=null;
 tapPicture(at=>{spot=at;$('spotNote').textContent=at?'Only the marked spot changes. Tap the mark to remove it.':'The change can touch the whole picture.'});
 const go=async kind=>{
    try{
       await sendStory('run',{kind,scenes:[s.id],count:Number(f.count.value),model:f.model.value,...(kind==='change'?{note:f.note.value,...(spot?{spot}:{})}:{})});
       $('modal').close();drawStories();update();
    }catch(err){f.querySelector('output').textContent=err.message}
 };
 f.onsubmit=ev=>{ev.preventDefault();go('change')};
 $('drawNew').onclick=()=>go('picture');
 for(const b of $('detail').querySelectorAll('[data-pick-take]'))b.onclick=async()=>{
    if(await tryStory('scene',{id:s.id,pick:Number(b.dataset.pickTake)}))pictureDialog(story.scenes.find(x=>x.id===s.id));
 };
}
// Lets someone point at a place in the picture of a dialog.
function tapPicture(done){
 const box=$('detail').querySelector('.tapPicture');
 box.onclick=ev=>{
    const old=box.querySelector('i'),area=box.getBoundingClientRect();
    old?.remove();
    if(ev.target===old)return done(null);
    const at=[(ev.clientX-area.left)/area.width,(ev.clientY-area.top)/area.height].map(v=>Math.round(Math.min(1,Math.max(0,v))*1000)/1000);
    const mark=document.createElement('i');
    mark.style.left=at[0]*100+'%';mark.style.top=at[1]*100+'%';
    box.append(mark);done(at);
 };
}
function spotDialog(s,id){
 const take=s.takes[s.pick],line=story.scenes.find(x=>x.id===id);
 if(!take)return dialog('Draw the picture first','<p>Then you can tap the spot that the camera should move to.</p>');
 dialog('Where should the camera go?','<div class="fields plain"><p>“'+esc(line.line)+'”</p><div class="tapPicture"><img class="full" src="'+storyFile(take.file)+'" alt=""></div><small>Tap the picture. It is saved at once.</small></div>');
 $('modal').classList.add('wide');
 tapPicture(async at=>{if(at&&await tryStory('scene',{id,focus:'at:'+at.join(',')}))$('modal').close()});
}
function listen(from){
 const list=story.scenes.filter(s=>s.audio),box=$('storyBody');
 const next=i=>{
    const el=list[i]&&box.querySelector('[data-row="'+list[i].id+'"] audio');
    if(!el)return;
    el.scrollIntoView({block:'center',behavior:'smooth'});
    el.playbackRate=story.settings.speed;
    el.onended=()=>setTimeout(()=>next(i+1),1000*(list[i].pause??story.settings.pause));
    el.play();
 };
 next(from);
}

const storyActions={
 new:newStory,
 test:()=>runDialog('test'),full:()=>runDialog('full'),
 stop:b=>tryStory('stop',b.dataset.task?{task:b.dataset.task}:{}),
 dismiss:()=>tryStory('save',{problem:null}),
 delete:()=>confirmStory('Delete this story?','The script, recordings, pictures and test video are removed for good. Finished videos in the Long videos folder stay.','Delete',async()=>{await sendStory('delete');stories=null;location.hash='stories'}),
 view:b=>{if(b.dataset.file){dialog('Picture','<a href="'+storyFile(b.dataset.file)+'" target="_blank"><img class="full" src="'+storyFile(b.dataset.file)+'" alt=""></a>');$('modal').classList.add('wide')}else{storyView=b.dataset.view;drawStories()}},
 approve:()=>tryStory('approve',{part:REVIEW[storyTab],scenes:inView(storyView).map(s=>s.id)}),
 good:(b,s)=>tryStory('scene',{id:s.id,ok:{[b.dataset.part]:!s.ok[b.dataset.part]}}),
 script:()=>story.scenes.length&&!story.draft?confirmStory('Write a new script?','It replaces the current script, characters and scenes. You can bring the current one back afterwards.','Write a new script',()=>sendStory('run',{kind:'script'})):tryStory('run',{kind:'script'}),
 restart:()=>confirmStory('Start the script over?','The lines written so far are replaced.','Start over',async()=>{await sendStory('save',{draft:null});await sendStory('run',{kind:'script'})}),
 restore:()=>tryStory('save',{restore:true}),
 describe:()=>tryStory('run',{kind:'shots'}),
 describeOne:(b,s)=>tryStory('run',{kind:'shots',scenes:[s.id]}),
 facts:()=>tryStory('run',{kind:'facts'}),
 undoubt:(b,s)=>tryStory('scene',{id:s.id,doubt:''}),
 rewrite:(b,s)=>askDialog('Rewrite this line','What should be different?','Rewrite',note=>sendStory('run',{kind:'rewrite',scenes:[s.id],note}),'<p>'+esc(s.line)+'</p>'),
 insert:(b,s)=>askDialog('Add a line','New line','Add',line=>sendStory('insert',{id:s.id,line}),'<p>After: '+esc(s.line)+'</p>'),
 split:(b,s,row)=>tryStory('split',{id:s.id,at:row.querySelector('[data-field=line]').selectionStart}),
 join:(b,s)=>s?tryStory('join',{id:s.id}):tryStory('run',{kind:'video'}),
 move:(b,s)=>tryStory('move',{id:s.id,by:Number(b.dataset.by)}),
 remove:(b,s)=>confirmStory('Remove this scene?','“'+s.line+'” is removed together with its recording and pictures.','Remove',()=>sendStory('remove',{id:s.id})),
 cast:()=>tryStory('run',{kind:'cast'}),
 plot:()=>story.plot?confirmStory('Plan another plot?','It replaces this plot and your changes to it. The script stays until you write a new one.','Plan another plot',()=>sendStory('run',{kind:'plot'})):tryStory('run',{kind:'plot'}),
 approvePlot:b=>tryStory('save',{plot:{...story.plot,ok:!!b.dataset.ok}}),
 cardAdd:b=>{const cards=[...story.plot.cards];cards.splice(Number(b.dataset.n)+1,0,{title:'New scene',place:cards[b.dataset.n].place,happens:'',people:[],clues:[],reveals:[]});return tryStory('save',{plot:{...story.plot,cards}})},
 cardRemove:b=>{const n=Number(b.dataset.n),c=story.plot.cards[n];return confirmStory('Remove this scene?','“'+c.title+'” is taken out of the plot.'+(c.clues.length||c.reveals.length?' It holds clues or a twist that no other scene has.':''),'Remove',()=>sendStory('save',{plot:{...story.plot,cards:story.plot.cards.filter((x,i)=>i!==n)}}))},
 sheet:b=>tryStory('save',{sheet:Number(b.dataset.n)}),
 portrait:(b,s,row)=>{const c=story.cast.find(x=>x.id===row.dataset.row);return tryStory('cast-save',{id:c.id,name:c.name,looks:c.looks,face:c.face,portrait:Number(b.dataset.n)})},
 face:b=>{const s=story.scenes[Number(b.dataset.scene)-1];if(s)pictureDialog(s)},
 recheck:()=>tryStory('run',{kind:'faces'}),
 object:(b,s,row)=>tryStory('run',{kind:'object',object:row.dataset.row}),
 uncast:(b,s,row)=>confirmStory('Remove from the story?','It is also taken out of the scenes it appears in. The picture descriptions stay as they are.','Remove',()=>sendStory('cast-remove',{id:row.dataset.row})),
 addCast:b=>{
    const kind=b.dataset.kind,person=kind==='person',face=person&&isDrama();
    dialog(person?'Add a character':kind==='place'?'Add a place':'Add an object','<form id="castForm" class="fields plain">'+field('name','Name, as used in the script','','text','maxlength="40" required')+
      (face?field('face','Age, hair and face','','textarea','maxlength="600" required placeholder="a woman of 34 with dark curly hair, green eyes, light freckles"'):'')+
      field('looks',face?'Clothes':person?'Hair, hat and clothes':'What it is and how it looks','','textarea','maxlength="600" required')+'<output></output><div class="line"><button class="primary">Add</button></div></form>');
    $('castForm').onsubmit=async ev=>{
       ev.preventDefault();
       try{await sendStory('cast-add',{kind:b.dataset.kind,name:ev.target.elements.name.value,looks:ev.target.looks.value,...(face?{face:ev.target.face.value}:{})});$('modal').close();drawStories()}
       catch(err){ev.target.querySelector('output').textContent=err.message}
    };
 },
 standard:()=>tryStory('save',{settings:{look:storyOptions.presets[story.settings.kind].look,figure:storyOptions.presets[story.settings.kind].figure}}),
 record:(b,s)=>tryStory('run',{kind:'voice',...(b.dataset.scene?{scenes:[s.id]}:{})}),
 listen:()=>listen(0),
 voices:()=>tryStory('run',{kind:'voices',scenes:[story.scenes[0].id]}),
 useVoice:b=>tryStory('save',{settings:{voice:b.dataset.voice}}),
 share:()=>confirmStory('Share the lines out again?','Lines are spread over pictures that each stay about '+(story.settings.hold?story.settings.hold+' seconds':'one line')+'. Pictures whose lines change get a new description and are drawn again. The script and the recordings stay. You can go back with “Bring back the earlier script”.','Share out',()=>sendStory('run',{kind:'share'})),
 ownPicture:b=>tryStory('scene',{id:b.dataset.id,hold:false}),
 joinPicture:b=>tryStory('scene',{id:b.dataset.id,hold:true}),
 drawAll:()=>tryStory('run',{kind:'picture'}),
 redraw:(b,s)=>tryStory('run',{kind:'picture',scenes:[s.id]}),
 look:(b,s)=>pictureDialog(s),
 copy:async b=>{
    const text=story.publish.description+(story.chapters.length?'\n\n'+chapterText():'');
    try{await navigator.clipboard.writeText(text)}
    catch{
       // Browsers only offer the clipboard on https and localhost.
       const box=document.createElement('textarea');
       box.value=text;document.body.append(box);box.select();document.execCommand('copy');box.remove();
    }
    b.textContent='Copied';
    setTimeout(()=>{b.textContent='Copy description and chapters'},1500);
 }
};
document.addEventListener('click',async ev=>{
 const b=ev.target.closest('[data-do]');
 if(!b||page!=='stories')return;
 const row=b.closest('#storyBody>[data-row]');
 // Leaving a field saves it. Give that a moment, so the action works with the new text.
 for(let i=0;storyBusy&&i<50;i++)await new Promise(r=>setTimeout(r,60));
 const scene=story?.scenes.find(s=>s.id===row?.dataset.row);
 await storyActions[b.dataset.do](b,scene,row);
 if(['test','full','script','plot','record','drawAll','share','redraw','cast','object','recheck','stop'].includes(b.dataset.do))update();
});
document.addEventListener('input',ev=>{
 if(page==='stories'&&ev.target.closest('#storyBody')&&!ev.target.matches('[type=checkbox],select'))ev.target.dataset.unsaved='1';
});
document.addEventListener('change',async ev=>{
 const el=ev.target,d=el.dataset,row=el.closest('#storyBody>[data-row]');
 if(!row)return;
 let op='save',data;
 const numeric=el.type==='number',value=numeric?(el.value===''?null:Number(el.value)):el.value;
 if(d.focus){
    if(value==='spot'){const s=story.scenes.find(x=>x.id===row.dataset.row);el.blur();drawStories();spotDialog(s,d.focus);return}
    op='scene';data={id:d.focus,focus:value};
 }
 else if(d.setting)data={settings:{[d.setting]:value}};
 else if(d.cast){op='cast-save';data={id:row.dataset.row};for(const x of row.querySelectorAll('[data-cast]'))data[x.dataset.cast]=x.value}
 else if(d.plot){
    const plot=structuredClone(story.plot),path=d.plot.split('.'),last=path.pop(),into=path.reduce((o,k)=>o[k],plot);
    into[last]=Array.isArray(into[last])?value.split(last==='people'?',':'\n').map(x=>x.trim()).filter(Boolean):value;
    data={plot};
 }
 else if(d.who){op='scene';data={id:row.dataset.row,who:[...row.querySelectorAll('[data-who]:checked')].map(x=>x.dataset.who)}}
 else if(d.field?.startsWith('publish-'))data={publish:{title:row.querySelector('[data-field=publish-title]').value,description:row.querySelector('[data-field=publish-description]').value}};
 else if(d.field&&['title','topic','notes','facts','narrator'].includes(d.field))data={[d.field]:value};
 else if(d.field==='chapter'){await renameChapter(row.dataset.row,value,el);return}
 else if(d.field){op='scene';data={id:row.dataset.row,[d.field]:value}}
 else return;
 // Text that could not be saved stays on the page with a mark, instead of being replaced by the old text.
 try{
    await sendStory(op,data);
    delete d.unsaved;
    el.classList.remove('unsaved');
 }catch(err){storyError=err.message;d.unsaved='1';el.classList.add('unsaved')}
 drawStories();
});
async function renameChapter(id,name,el){
 const at=story.scenes.findIndex(s=>s.id===id),old=story.scenes[at].chapter;
 try{
    for(const s of story.scenes.slice(at)){
       if(s.chapter!==old)break;
       await sendStory('scene',{id:s.id,chapter:name});
    }
    delete el.dataset.unsaved;
 }catch(err){storyError=err.message}
 drawStories();
}
document.addEventListener('focusout',()=>setTimeout(drawStories,0));
setInterval(loadStories,3000);
