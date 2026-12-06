const $=id=>document.getElementById(id),v=$('video'),c=$('source'),ctx=c.getContext('2d'),pc=$('preview').getContext('2d');
let id=null,still=null,sourceW=0,sourceH=0,sourceDuration=0,mode='cam',layout='stack',style='karaoke',drag=null,highlights=[],words=null,wordRange='',pendingImport=null,importToken=0,selectedTime=0;
let inputMode='live',liveState=null;
let rectEdited=false,layoutClicked=false,layoutSpecs={},editingClip=null,layoutLoadSerial=0,savedRange=null;
let rect={cam:{x:0,y:0,w:.25,h:.3},game:{x:.25,y:0,w:.75,h:1}};
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const status=t=>$('status').textContent=t;
// A problem with the link field is said right under it and marked on the field; it goes away when the field holds a link.
function urlProblem(text){const m=$('url-msg');m.textContent=text;m.hidden=false;$('url').setAttribute('aria-invalid','true');$('url').setAttribute('aria-describedby','url-msg');}
function urlClear(){const m=$('url-msg');m.hidden=true;m.textContent='';$('url').removeAttribute('aria-invalid');$('url').removeAttribute('aria-describedby');}
// An error stays in a box under the Create clips header until it is closed; the status line only says that something failed.
// the server sends a plain message in `error` and the technical cause in `error_detail`: both reach the box
const jobError=s=>Object.assign(Error(s.error),{detail:s.error_detail});
const fail=e=>{status('Something went wrong.');showError($('composer-note')||$('status'),e);};
const failLibrary=e=>showError($('library-error')||$('status'),e);
// Opening a saved clip fails before the view changes: the error goes where the person is, in the host given, not in the hidden editor.
const failOpening=host=>e=>$('editor-view').checkVisibility()?fail(e):showError($(host)||$('status'),e);
async function request(path,body){let response;try{response=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});}catch(e){throw Error('Cannot reach the Pegao app. Its window was probably closed or it stopped. Start Pegao again from the desktop shortcut and try once more.');}const data=await response.json();if(!response.ok)throw Object.assign(Error(data.detail||'Request failed'),{status:response.status});return data;}
function signature(){return [id,Number($('start').value),Number($('end').value),$('language').value].join(':');}
function clearWords(){words=null;wordRange='';$('words').replaceChildren();}
function setRange(start,end){$('start').value=start;$('end').value=end;clearWords();}
function setSource(j,seek=0){editingClip=null;$('saved-edit').hidden=true;id=j.id;updatePrimary();sourceW=j.w;sourceH=j.h;sourceDuration=j.duration;still=null;v.onloadeddata=()=>{if(seek>0&&seek<v.duration)v.currentTime=seek;};v.src='/media/'+id;c.width=j.w;c.height=j.h;$('empty-source').hidden=true;$('source-mode').textContent='SOURCE READY';}
async function requireSource(){if(pendingImport&&!id){status('Source is downloading. Your layout is saved; this step will continue when ready.');await pendingImport;}if(!id)throw Error('Add a video link or upload a file first.');}
function showFrame(frame,meta,button){const image=new Image();image.onload=()=>{still=image;sourceW=image.naturalWidth;sourceH=image.naturalHeight;c.width=sourceW;c.height=sourceH;sourceDuration=meta.duration;selectedTime=frame.time;$('empty-source').hidden=true;$('source-mode').textContent=frame.kind.includes('storyboard')?'EARLY FRAME · LOW RES':'PREVIEW FRAME';v.pause();document.querySelectorAll('.frame-btn').forEach(b=>b.classList.remove('active'));button.classList.add('active');};image.src=frame.url;}
function addFrames(frames,meta){const current=$('frames').children.length;frames.slice(current).forEach((frame,index)=>{const button=document.createElement('button');button.className='frame-btn';const image=document.createElement('img');image.src=frame.url;image.alt='Source frame at '+frame.time+' seconds';const label=document.createElement('small');label.textContent=frame.time+'s';button.append(image,label);button.onclick=()=>showFrame(frame,meta,button);$('frames').append(button);if(current===0&&index===0&&!id){showFrame(frame,meta,button);if(Number($('end').value)>meta.duration)$('end').value=meta.duration;}});}
const hms=t=>{const p=String(t).trim().split(':').map(Number);if(!p.length||p.length>3||p.some(x=>!isFinite(x)||x<0))return NaN;return p.reduce((a,x)=>a*60+x,0);};
const fmt=s=>{s=Math.round(s);return Math.floor(s/3600)+':'+String(Math.floor(s%3600/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0');};
$('range-go').onclick=()=>{const a=hms($('range-start').value),b=hms($('range-end').value);if(!(b>a)){$('range-text').textContent='End must be later than start (use h:mm:ss).';return;}$('link').onclick(null,{start:a,end:b});};
$('link').onclick=async(_e,range)=>{
 const url=$('url').value.trim();if(!url){urlProblem('Paste a video link first.');$('url').focus();return;}$('range-pick').hidden=true;
 if(!range&&$('part-end').value.trim()){const a=hms($('part-start').value),b=hms($('part-end').value);if(!(b>a)){$('link-status').textContent='Part: To must be later than From (h:mm:ss).';return;}range={start:a,end:b};}
 const token=++importToken;id=null;updatePrimary();still=null;clearWords();$('frames').replaceChildren();$('link').disabled=true;$('progress-wrap').hidden=false;$('progress').style.width='2%';$('link-status').textContent='Getting early source frames…';
 const operation=(async()=>{const {job}=await request('/link',{url,source_height:Number(($('srcq')||{}).value)||1080,...(range||{})});let completed=false;
  for(;;){const s=await request('/status/'+job);if(token!==importToken)return;if(s.preview_frames)addFrames(s.preview_frames,s.preview_meta);
   $('link-status').textContent=s.status==='done'?'Source ready. Your selected areas are preserved.':(s.message||s.stage||'Importing source');$('progress').style.width=(s.status==='done'?100:Math.min(95,(s.progress||.05)*300))+'%';
   if(s.status==='error')throw jobError(s);
   if(s.status==='needs_range'){$('range-pick').hidden=false;$('range-title').textContent='This video is '+fmt(s.duration_total)+' long';$('range-text').textContent='Downloading all of it would be huge. Choose the part you need (up to '+fmt(s.max_range)+'); only that part is downloaded, at about real-time speed (a 30-minute part takes roughly 15 to 20 minutes). Preview frames above still show the whole video.';$('range-end').value=fmt(Math.min(s.duration_total,1800));$('link-status').textContent='Pick the part of this long video to import.';status('Long video: pick the part to import.');$('progress-wrap').hidden=true;return;}
   if(s.status==='done'&&!completed){completed=true;setSource(s,selectedTime);if(!Number($('end').value)||Number($('end').value)>s.duration)$('end').value=Math.min(30,s.duration);$('link-status').textContent='Source ready. Your selected areas are preserved.';status('Source ready. Find highlights or export your selected range.');}
   if(completed&&(s.preview_status!=='loading'||s.preview_frames?.length>=4))break;
   await sleep(700);
  }
 })();pendingImport=operation;
 try{await operation;}catch(e){showError($('link-status'),e);}finally{if(token===importToken){pendingImport=null;$('link').disabled=false;}}
 if(token===importToken&&id&&$('auto-analyze').checked&&!$('analyze').disabled)await $('analyze').onclick();
};
$('upload-video').onclick=()=>$('file').click();
$('file').onchange=async()=>{try{if(!$('file').files[0])return;++importToken;pendingImport=null;id=null;updatePrimary();still=null;$('link').disabled=false;$('frames').replaceChildren();status('Uploading source…');const form=new FormData();form.append('file',$('file').files[0]);const response=await fetch('/upload',{method:'POST',body:form});const j=await response.json();if(!response.ok)throw Error(j.detail);$('url').value='';urlClear();setSource(j);setRange(0,Math.min(30,j.duration));$('link-status').textContent='File ready';status('Draw the facecam and set areas.');}catch(e){fail(e);}};
function showHighlights(jobs){highlights=jobs.flatMap(job=>(job.clips||[]).map(clip=>({...clip,job:job.job||job.id,video:job.title})));highlights=highlights.filter(h=>Number.isFinite(h.start)&&Number.isFinite(h.end));const select=$('recent');select.replaceChildren();if(!highlights.length){const option=document.createElement('option');option.textContent='No highlights yet — add a video and Find highlights';select.append(option);}highlights.forEach((h,index)=>{const option=document.createElement('option');option.value=index;option.textContent=h.start.toFixed(1)+'–'+h.end.toFixed(1)+'s · '+h.title+(h.score!==undefined?' · activity '+h.score:'');option.dataset.i18n='off';select.append(option);});}
async function openHighlight(){const h=highlights[Number($('recent').value)];if(!h)return;const j=await request('/highlight-source',{job:h.job});setSource(j,h.start);setRange(h.start,h.end);status('Moment loaded. Review the source and selected areas.');}
$('import').onclick=()=>openHighlight().catch(fail);
$('analyze').onclick=async()=>{const button=$('analyze');button.disabled=true;try{if(!id&&!pendingImport&&$('url').value.trim()){await $('link').onclick();}await requireSource();status('Finding activity highlights locally…');const {job}=await request('/analyze',{id,url:undefined,source_height:Number(($('srcq')||{}).value)||1080,count:Number($('count').value),length:Number($('length').value),min_len:Number($('minlen').value)});for(;;){const s=await request('/analysis/'+job);status((s.stage||s.status)+' · '+Math.round((s.progress||0)*100)+'%');if(s.status==='error')throw jobError(s);if(s.status==='done'){showHighlights([s]);await openHighlight();status('Highlights ready. Choose a moment, review it and export.');break;}await sleep(900);}}catch(e){fail(e);}finally{button.disabled=false;}};
['cam','game'].forEach(k=>$(k).onclick=()=>{mode=k;['cam','game'].forEach(x=>$(x).classList.toggle('active',x===k));});
function point(e){const b=c.getBoundingClientRect();return{x:Math.max(0,Math.min(1,(e.clientX-b.left)/b.width)),y:Math.max(0,Math.min(1,(e.clientY-b.top)/b.height))};}
c.onpointerdown=e=>{if(!still&&v.readyState<2)return;drag=point(e);c.setPointerCapture(e.pointerId);};c.onpointermove=e=>{if(!drag)return;rectEdited=true;if($('cam-auto'))$('cam-auto').checked=false;const p=point(e);rect[mode]={x:Math.min(p.x,drag.x),y:Math.min(p.y,drag.y),w:Math.max(.01,Math.abs(p.x-drag.x)),h:Math.max(.01,Math.abs(p.y-drag.y))};};c.onpointerup=()=>drag=null;c.onpointercancel=()=>drag=null;
$('save').onclick=()=>{localStorage.setItem('ajay-crop',JSON.stringify({rect,top:$('top').value,layout}));status('Layout saved in this browser.');};$('load').onclick=()=>{try{const j=JSON.parse(localStorage.getItem('ajay-crop')||'null');if(j){rect=j.rect;rectEdited=true;if($('cam-auto'))$('cam-auto').checked=false;$('top').value=j.top;setLayout(j.layout||'stack');status('Saved layout loaded.');}else status('No saved layout yet.');}catch(e){status('Saved layout could not be read.');}};
function setLayout(value){layout=value;if($('edit-top'))$('edit-top').value=$('top').value;document.querySelectorAll('[data-layout]').forEach(b=>b.classList.toggle('active',b.dataset.layout===layout));$('height-control').hidden=['blur','fill','game'].includes(layout);}
document.querySelectorAll('[data-layout]').forEach(b=>b.onclick=()=>{layoutClicked=true;setLayout(b.dataset.layout);});document.querySelectorAll('[data-style]').forEach(b=>b.onclick=()=>{style=b.dataset.style;document.querySelectorAll('[data-style]').forEach(x=>x.classList.toggle('active',x===b));});
v.onplay=()=>still=null;v.ontimeupdate=()=>{const end=Number($('end').value);if(end>Number($('start').value)&&v.currentTime>end&&end<v.duration)v.pause();};
['start','end','language'].forEach(key=>$(key).addEventListener('change',()=>{clearWords();if(key==='start'&&id)v.currentTime=Math.max(0,Math.min(v.duration||Infinity,Number($('start').value)));}));
function cover(source,r,x,y,w,h){const sw=r.w*sourceW,sh=r.h*sourceH,ratio=Math.max(w/sw,h/sh),cw=w/ratio,ch=h/ratio;pc.drawImage(source,r.x*sourceW+(sw-cw)/2,r.y*sourceH+(sh-ch)/2,cw,ch,x,y,w,h);}
function captionPreview(){if(!$('captions').checked)return;let line='TU PRÓXIMO GRAN MOMENTO';if(words&&wordRange===signature()&&words.length){const time=Math.max(0,v.currentTime-Number($('start').value));let index=words.findIndex(w=>time>=w.start&&time<=w.end);if(index<0)index=0;line=words.slice(Math.floor(index/3)*3,Math.floor(index/3)*3+3).map(w=>w.text).join(' ');}const spec=layoutSpecs[layout];if(!spec)return;const scale=pc.canvas.width/spec.width,fs=(style==='clean'?58:72)*Math.min(spec.width/1080,spec.height/1920)*scale;pc.save();pc.textAlign='center';pc.textBaseline='middle';pc.font='900 '+fs+'px Arial';const max=pc.canvas.width*.9;while(pc.measureText(line).width>max){const size=parseFloat(pc.font.match(/(\d+(?:\.\d+)?)px/)[1]);pc.font='900 '+Math.max(8,size-1)+'px Arial';if(size<=8)break;}const position=Number($('caption-y').value)===1450?spec.caption_y:Number($('caption-y').value)/1920*spec.height;pc.lineWidth=3;pc.strokeStyle='#160b22';pc.shadowBlur=style==='gta'?8:0;pc.shadowColor='#ff4ba5';pc.strokeText(line,pc.canvas.width/2,position*scale);pc.fillStyle=style==='gta'?'#58e8f7':style==='bold'?'#d4fb58':'white';pc.fillText(line,pc.canvas.width/2,position*scale);pc.restore();}
function hookPreview(){const text=$('hook').value.trim();if(!text||($('hook-enabled')&&!$('hook-enabled').checked))return;const spec=layoutSpecs[layout];if(!spec)return;const duration=Number($('hook-duration')?.value||8);if(!still&&v.currentTime-Number($('start').value)>duration)return;const factor=pc.canvas.width/spec.width,scale=Math.min(spec.width/1080,spec.height/1920);let raw=text.slice(0,60).toUpperCase(),lines=[],line='';const width=Math.max(12,Math.floor(spec.width/(82*scale*.6)));for(const word of raw.split(/\s+/)){if(line&&(line+' '+word).length>width){lines.push(line);line=word;}else line+=(line?' ':'')+word;}if(line)lines.push(line);lines=lines.slice(0,3);const size=Math.round((lines.length===1?78:lines.length===2?72:66)*scale)*factor,pad=Math.max(8,Math.round(26*scale))*factor,lh=Math.round(size*1.22);pc.save();pc.font='900 '+size+'px Arial';pc.textAlign='center';pc.textBaseline='top';const boxW=Math.min(pc.canvas.width*.94,Math.max(...lines.map(t=>pc.measureText(t).width))+pad*2),boxH=lh*lines.length+pad*2,y=Math.max(pad,Math.min(spec.hook_y*factor,pc.canvas.height-boxH-pad));if($('hook-background')?.checked!==false){pc.fillStyle='rgba(0,0,0,.88)';pc.fillRect((pc.canvas.width-boxW)/2,y,boxW,boxH);}pc.fillStyle='white';pc.strokeStyle='black';pc.lineWidth=2*factor;lines.forEach((value,i)=>{pc.strokeText(value,pc.canvas.width/2,y+pad+i*lh);pc.fillText(value,pc.canvas.width/2,y+pad+i*lh);});pc.restore();}
function paint(){const source=still||(v.readyState>=2?v:null);if(source){if(!still){sourceW=v.videoWidth;sourceH=v.videoHeight;}if(sourceW&&sourceH){ctx.drawImage(source,0,0,c.width,c.height);['cam','game'].forEach(k=>{const r=rect[k];ctx.strokeStyle=getComputedStyle(document.documentElement).getPropertyValue(k==='cam'?'--hue-1':'--hue-5').trim();ctx.lineWidth=Math.max(2,c.width/350);ctx.strokeRect(r.x*c.width,r.y*c.height,r.w*c.width,r.h*c.height);});pc.clearRect(0,0,540,960);drawNativeLayout(source);captionPreview();hookPreview();}}$('height-value').textContent=$('top').value+'%';requestAnimationFrame(paint);}paint();
function collectWords(){if(words&&wordRange===signature()){const duration=Number($('end').value)-Number($('start').value);if(words.some(w=>!Number.isFinite(w.start)||!Number.isFinite(w.end)||w.start<0||w.end<=w.start||w.end>duration+.1))throw Error('Check edited subtitle start/end times before exporting.');return words;}return null;}
function renderWords(){const editor=$('words');editor.replaceChildren();const timing=$('timing-editor')?.checked;editor.classList.toggle('timing',timing);for(const word of words||[]){const input=document.createElement('input');input.value=word.text;input.title=word.start.toFixed(2)+'–'+word.end.toFixed(2)+'s';input.oninput=()=>word.text=input.value;if(!timing){editor.append(input);continue;}const row=document.createElement('div');row.className='word-timing';row.append(input);for(const key of ['start','end']){const field=document.createElement('input');field.type='number';field.step='.01';field.min='0';field.value=Math.round(word[key]*1000)/1000;field.setAttribute('aria-label',key+' '+word.text);field.onchange=()=>{word[key]=Number(field.value);field.setAttribute('aria-invalid',String(!Number.isFinite(word[key])||word.start<0||word.end<=word.start));};row.append(field);}const merge=document.createElement('button');merge.textContent='Merge next';const index=words.indexOf(word);merge.disabled=index===words.length-1;merge.onclick=()=>{const next=words[index+1];words.splice(index,2,{start:Math.min(word.start,next.start),end:Math.max(word.end,next.end),text:word.text+' '+next.text});renderWords();};const split=document.createElement('button');split.textContent='Split words';split.onclick=()=>{const tokens=word.text.trim().split(/\s+/);if(tokens.length<2){status('Type two or more words in this row to split it.');return;}const total=tokens.reduce((n,t)=>n+t.length+1,0);let time=word.start;const parts=tokens.map(t=>{const start=time;time+=(word.end-word.start)*(t.length+1)/total;return{start,end:time,text:t};});words.splice(index,1,...parts);renderWords();status('Words split with estimated within-cue timings; review them before applying.');};row.append(merge,split);editor.append(row);}}
async function generateSubtitles(){await requireSource();status('Starting local subtitles…');const range=signature();const {job}=await request('/transcribe',{id,start:Number($('start').value),end:Number($('end').value),language:$('language').value});for(;;){const s=await request('/status/'+job);status(s.message||s.status);if(s.status==='error')throw jobError(s);if(s.status==='done'){if(signature()!==range)throw Error('Selected range changed. Generate subtitles for the current range.');words=s.words;wordRange=range;renderWords();const text=words.map(w=>w.text).join(' ');if(!$('clip-title').value)$('clip-title').value=text.split(/\s+/).slice(0,9).join(' ');if(!$('post-caption').value)$('post-caption').value=text.slice(0,220)+(text.length>220?'…':'')+'\n\n#Clips #EnVivo';status(words.length?'Subtitles ready. Edit any word before exporting.':'No speech detected in this range.');return;}await sleep(1100);}}
$('transcribe').onclick=async()=>{$('transcribe').disabled=true;try{await generateSubtitles();}catch(e){fail(e);}finally{$('transcribe').disabled=false;}};
function exportSettings(source,start,end){const b={id:source,...rect,layout,aspect:$('aspect').value,resolution:Number($('resolution').value),fps:Number($('fps').value),top:Number($('top').value)/100,start,end,captions:$('captions').checked,caption_style:style,caption_y:Number($('caption-y').value),language:$('language').value,hook:$('hook').value,title:$('clip-title').value,post_caption:$('post-caption').value};if(source===id&&start===Number($('start').value)&&end===Number($('end').value)){const edited=collectWords();if(edited!==null)b.words=edited;}return b;}
async function runExport(body,prefix=''){const {job}=await request('/export',body);for(;;){const s=await request('/status/'+job);status(prefix+(s.message||'Rendering…'));if(s.status==='error')throw jobError(s);if(s.status==='done')return s;await sleep(1000);}}
function showDownload(s){const title=s.title||$('clip-title').value;$('vtt').hidden=!s.srt;if(s.srt){$('vtt').href='/text/'+s.file+'/vtt';$('vtt').download=fileName(title,s.file,'vtt');}$('download').href='/media/'+s.file;$('download').download=fileName(title,s.file,'mp4');$('download').hidden=false;$('srt').hidden=!s.srt;if(s.srt){$('srt').href=s.srt;$('srt').download=fileName(title,s.file,'srt');}}
$('export').onclick=async()=>{const button=$('export');button.disabled=true;$('download').hidden=true;$('srt').hidden=true;try{await requireSource();const s=await runExport(exportSettings(id,Number($('start').value),Number($('end').value)));showDownload(s);status('Ready · '+s.meta.w+' × '+s.meta.h+' · '+s.encoder+' · '+s.caption_words+' caption words');await refreshLibrary();}catch(e){fail(e);}finally{button.disabled=false;}};
$('batch').onclick=async()=>{const button=$('batch');button.disabled=true;$('export').disabled=true;try{await requireSource();const selected=highlights[Number($('recent').value)];if(!selected)throw Error('Find highlights first.');const candidates=highlights.filter(h=>h.job===selected.job);const source=await request('/highlight-source',{job:selected.job});for(let i=0;i<candidates.length;i++){const h=candidates[i],body=exportSettings(source.id,h.start,h.end);body.title=($('clip-title').value||'Highlight')+' '+(i+1);const s=await runExport(body,'Clip '+(i+1)+' / '+candidates.length+' · ');showDownload(s);await refreshLibrary();}status(candidates.length+' clips exported. Open My clips to preview and download.');}catch(e){fail(e);}finally{button.disabled=false;$('export').disabled=false;}};
// Library with many clips: only fetch a video's metadata once it scrolls near the screen.
const lazyObserver=('IntersectionObserver' in window)?new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){e.target.preload='metadata';e.target.load();lazyObserver.unobserve(e.target);}}),{rootMargin:'400px'}):null;
function ratingMessage(result){return 'Saved · '+result.ratings+' different moment'+(result.ratings===1?'':'s')+' · '+(result.message||(result.fitted?'Preferences updated.':'Rate at least eight different moments.'));}
function appendVisualReview(parent,review){if(!review?.frames?.length)return;const details=document.createElement('details'),title=document.createElement('summary');title.textContent='AI frame observations';details.append(title);const grid=document.createElement('div');grid.className='vision-grid';review.frames.forEach((frame,index)=>{const figure=document.createElement('figure'),image=document.createElement('img'),caption=document.createElement('figcaption');image.loading='lazy';if(/^\/vision\/frame\/[a-f0-9]{64}\/[012]$/.test(frame.image||''))image.src=frame.image;image.alt='Scene sample '+(index+1);caption.textContent=frame.description;caption.dataset.i18n='off';figure.append(image,caption);grid.append(figure);});details.append(grid);parent.append(details);}
function lazyVideo(v){if(lazyObserver){v.preload='none';lazyObserver.observe(v);}else v.preload='metadata';}
function campaignButton(game, tags = []) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'mini-btn';
  const gta = Array.isArray(tags) && tags.some(tag => typeof tag === 'string' && /^gta/i.test(tag));
  button.dataset.campaignClip = game || (gta ? 'GTA' : '');
  button.setAttribute('aria-haspopup', 'dialog');
  button.textContent = 'Submit to a campaign';
  return button;
}
// A "⋯" button that opens a small menu of actions. Esc closes it and returns focus to the button, Up/Down/Home/End move between
// items, a click outside or on an item closes it. The items are links or buttons the caller built.
function overflowMenu(label, items) {
  const wrap = document.createElement('div');
  wrap.className = 'card-menu';
  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.className = 'btn-secondary menu-trigger';
  trigger.textContent = '⋯';
  trigger.title = label;
  trigger.setAttribute('aria-label', label);
  trigger.setAttribute('aria-haspopup', 'menu');
  trigger.setAttribute('aria-expanded', 'false');
  const menu = document.createElement('div');
  menu.className = 'menu';
  menu.setAttribute('role', 'menu');
  menu.hidden = true;
  for (const item of items) { item.setAttribute('role', 'menuitem'); menu.append(item); }
  const close = back => { menu.hidden = true; trigger.setAttribute('aria-expanded', 'false'); if (back) trigger.focus(); };
  wrap.closeMenu = () => close(false);
  trigger.onclick = () => {
    const opening = menu.hidden;
    document.querySelectorAll('.card-menu').forEach(w => w.closeMenu());
    if (!opening) return;
    menu.hidden = false;
    trigger.setAttribute('aria-expanded', 'true');
    menu.firstElementChild.focus();
  };
  menu.addEventListener('click', event => { if (event.target.closest('[role=menuitem]')) close(true); }); // the focused item is about to be hidden: focus goes back to the button
  wrap.addEventListener('focusout', () => setTimeout(() => { if (!menu.hidden && !wrap.contains(document.activeElement)) close(false); })); // Tab out closes it, also when focus leaves the page (no related element)
  wrap.addEventListener('keydown', event => {
    if (menu.hidden) return;
    if (event.key === 'Escape') { event.stopPropagation(); close(true); return; }
    const list = [...menu.children], at = list.indexOf(document.activeElement);
    const to = { ArrowDown: (at + 1) % list.length, ArrowUp: (at - 1 + list.length) % list.length, Home: 0, End: list.length - 1 }[event.key];
    if (to !== undefined) { event.preventDefault(); list[to].focus(); }
  });
  wrap.append(trigger, menu);
  return wrap;
}
document.addEventListener('click', event => document.querySelectorAll('.card-menu').forEach(w => { if (!w.contains(event.target)) w.closeMenu(); }));

function clipCard(clip) {
  const settings = clip.settings || {};
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text) n.textContent = text; return n; };
  const card = el('article', 'clip-card');
  const video = el('video');
  video.src = '/media/' + clip.id;
  video.controls = true;
  lazyVideo(video);
  const title = el('h3', '', clip.title);
  title.title = clip.title;
  title.dataset.i18n = 'off';
  const meta = el('p', '', (clip.meta.duration || 0).toFixed(1) + ' seconds · ' + (settings.layout || 'stack') + ' · ' + new Date(clip.created * 1000).toLocaleDateString());
  const scores = el('div', 'viral lib');
  if (clip.score != null) {
    const pill = (tone, text) => { const p = el('span', 'pill', text); p.dataset.tone = tone; return p; };
    scores.append(pill('muted', '🔥 Viral ' + clip.score), clip.score >= 70 ? pill('ok', 'Ready to post') : pill('warn', 'Review first'));
    const parts = clip.score_parts || {};
    const grid = el('div', 'vparts');
    for (const [key, name] of [['hook', 'Hook'], ['engagement', 'Engagement'], ['value', 'Value'], ['shareability', 'Share']]) {
      const value = parts[key] == null || parts[key] === '' ? NaN : Number(parts[key]);
      if (!Number.isFinite(value)) continue;
      const fill = el('em');
      fill.style.width = Math.round(Math.max(0, Math.min(25, value)) * 4) + '%';
      const row = el('span', 'vp');
      row.append(el('i', '', name), fill, el('small', '', String(value)));
      grid.append(row);
    }
    if (grid.children.length) scores.append(grid);
  }
  const download = el('a', 'btn-secondary', 'Download MP4');
  download.href = '/media/' + clip.id;
  download.download = fileName(clip.title, clip.id, 'mp4');
  download.dataset.act = 'download';
  download.dataset.cover = 'menu'; // the cover link lives in the menu, not beside this one
  const copy = el('button', 'btn-secondary', 'Copy text');
  copy.type = 'button';
  copy.dataset.act = 'copy';
  copy.onclick = async () => {
    if (await copyText(captionText(settings.title || clip.title, settings.post_caption))) toast('Copied');
    else failLibrary(new Error('Could not copy the text.'));
  };
  const edit = el('button', '', 'Edit clip');
  edit.type = 'button';
  edit.onclick = () => openSavedClip(clip.id).catch(failOpening('library-error'));
  const cover = el('a', '', 'Cover');
  cover.href = '/cover/' + clip.id;
  cover.download = fileName(clip.title, clip.id, 'jpg', 'portada');
  const items = [edit, cover];
  if (clip.srt) {
    const srt = el('a', '', 'SRT subtitles');
    srt.href = '/text/' + clip.id + '/srt';
    srt.download = fileName(clip.title, clip.id, 'srt');
    items.push(srt);
  }
  const campaign = campaignButton(settings.game_name, settings.hashtags);
  campaign.className = '';
  const del = el('button', 'danger', 'Delete');
  del.type = 'button';
  del.onclick = () => window.removeClips([clip.id], clip.title, { withSources: false });
  items.push(campaign, del);
  const actions = el('div', 'card-actions');
  actions.append(download, copy, overflowMenu('More actions', items));
  card.append(video, title, scores, meta, actions);
  appendVisualReview(card, settings.visual_review);
  if (settings.features && !clip.live) liveStars(card, clip.id);
  return card;
}
async function refreshLibrary() {
  const host = $('library');
  const first = !host.children.length;
  if (first) host.replaceChildren(...[1, 2, 3].map(() => { const s = document.createElement('div'); s.className = 'skeleton clip-skeleton'; s.setAttribute('aria-hidden', 'true'); return s; }));
  let clips;
  try { clips = await request('/library'); } catch (e) { if (first) host.replaceChildren(); throw e; }
  const lerr = $('library-error');
  if (lerr) lerr.replaceChildren();
  $('library-count').textContent = clips.length;
  $('library-view').classList.toggle('no-clips', !clips.length); // the tools below the grid need a clip to work on
  host.replaceChildren();
  if (!clips.length) {
    const empty = document.createElement('div');
    empty.className = 'empty-state empty-library';
    const sentence = document.createElement('p');
    sentence.textContent = 'Your first clip belongs here. Export a moment to start your library.';
    const go = document.createElement('button');
    go.type = 'button';
    go.className = 'btn-primary';
    go.textContent = 'Create clips';
    go.onclick = () => document.querySelector('[data-view="editor"]').click();
    empty.append(sentence, go);
    host.append(empty);
  }
  for (const clip of clips) host.append(clipCard(clip));
}
document.querySelectorAll('[data-view]').forEach(button => {
  button.onclick = () => {
    const view = button.dataset.view;
    document.querySelectorAll('[data-view]').forEach(nav => nav.classList.toggle('active', nav === button));
    $('side-live')?.classList.remove('active');
    for (const key of ['editor', 'library', 'youtube', 'creators']) {
      $(key + '-view').hidden = key !== view;
    }
    lightLiveNav();
    if (view === 'library') refreshLibrary().catch(failLibrary);
    if (view === 'creators') loadCreators(true).catch(error => showError($('creator-note'), error));
    if (view === 'youtube' || view === 'creators') window.scrollTo(0, 0);
  };
});$('refresh-library').onclick=()=>refreshLibrary().catch(failLibrary);
request('/highlights').then(showHighlights).catch(fail);refreshLibrary().catch(failLibrary);

function makeStepsMarkup(phase) {
  const steps = [['source', 'Source'], ['analyze', 'Find moments'], ['prepare', 'Prepare captions'], ['render', 'Export']];
  const active = phase === 'complete' ? steps.length : steps.findIndex(([key]) => key === phase);
  if (active < 0) return '';
  return '<ol class="make-steps" aria-label="Processing steps">' + steps.map(([, label], index) => {
    const state = index < active ? 'done' : index === active ? 'running' : 'waiting';
    const icon = state === 'done' ? '&#10003;' : state === 'running' ? '&#9654;' : '&#183;';
    return '<li class="' + state + '" aria-label="' + label + ' ' + state + '"><b aria-hidden="true">' + icon + '</b>' + label + '</li>';
  }).join('') + '</ol>';
}
const clipReady = clip => !clip.error && !clip.review_reason && Number(clip.viral ?? clip.score ?? 0) >= 70;

async function restoreSkipped(job, index, button, message) {
  button.disabled = true;
  message.textContent = 'Preparing restore…';
  try {
    const settings = {
      layout: makeLayout(), caption_style: style, resolution: Number($('resolution').value),
      aspect: $('aspect').value, fps: Number($('fps').value), language: $('language').value,
      top: Number($('top').value) / 100, cam: rect.cam, game: rect.game,
    };
    const result = await request('/make/' + job + '/restore/' + index, settings);
    for (;;) {
      const progress = await request('/make/' + result.job);
      if (progress.status === 'done') {
        message.textContent = 'Restored to My clips.';
        await refreshLibrary();
        return;
      }
      if (progress.status === 'error') throw Error(progress.error || 'Restore failed.');
      message.textContent = progress.stage || 'Restoring…';
      await sleep(1500);
    }
  } catch (error) {
    showError(message, error);
    button.disabled = false;
  }
}

function showResultsOverview(batch, job) {
  const overview = $('make-overview');
  const clips = (batch.clips || []).filter(clip => !clip.error);
  const dropped = batch.dropped_frozen || [];
  if (!clips.length && !dropped.length) return;
  const ready = clips.filter(clipReady).length;
  const duration = Math.max(.1, Number(batch.meta?.duration || 0), ...clips.map(clip => clip.end), ...dropped.map(clip => clip.end));
  const seconds = Math.round(duration);
  overview.hidden = false;
  overview.innerHTML = '<div class="result-controls"><strong>Clips across the source</strong>' +
    '<button type="button" class="mini-btn refine-moments">Refine search</button>' +
    '<label>Show <select><option value="all">All (' + clips.length + ')</option><option value="ready">Ready (' + ready + ')</option><option value="review">Review (' + (clips.length - ready) + ')</option></select></label></div>' +
    '<div class="result-source-map" aria-label="Clips on the source timeline"></div>' +
    '<div class="result-source-labels"><span>0:00</span><span>' + Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2,'0') + '</span></div>';
  const track = overview.querySelector('.result-source-map');
  overview.querySelector('.refine-moments').onclick = () => {
    const focus = $('focus-brief');
    if (!focus) return;
    if (focus.closest('.pane')?.hidden) document.querySelector('#adv .tab[data-key=options]')?.click();
    const details = focus.closest('details');
    if (details) details.open = true;
    focus.focus();
  };
  for (const clip of clips) {
    const marker = document.createElement('button');
    marker.type = 'button';
    marker.className = 'result-marker' + (clipReady(clip) ? ' ready' : '');
    marker.style.left = (100 * clip.start / duration) + '%';
    marker.style.width = Math.max(1.6, 100 * (clip.end - clip.start) / duration) + '%';
    marker.title = clip.title;
    marker.dataset.i18n = 'off';
    marker.setAttribute('aria-label', 'See ' + clip.title);
    marker.onclick = () => {
      select.value = 'all';
      filter();
      const card = $('make-grid').querySelector('[data-file="' + CSS.escape(clip.file) + '"]');
      if (card) card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    };
    track.append(marker);
  }
  const select = overview.querySelector('select');
  function filter() {
    $('make-grid').querySelectorAll('.mk').forEach(card => {
      card.hidden = select.value !== 'all' && card.dataset.review !== select.value;
    });
  }
  select.onchange = filter;
  if (!dropped.length) return;
  const list = document.createElement('details');
  const title = document.createElement('summary');
  title.textContent = 'Skipped frozen moments (' + dropped.length + ')';
  list.append(title);
  dropped.forEach((clip, index) => {
    const row = document.createElement('div');
    const label = document.createElement('span');
    const button = document.createElement('button');
    const message = document.createElement('small');
    row.className = 'result-dropped';
    label.textContent = clip.title + ' · ' + Math.round(clip.start) + '–' + Math.round(clip.end) + 's';
    label.dataset.i18n = 'off';
    button.type = 'button';
    button.className = 'mini-btn';
    button.textContent = 'Restore clip';
    button.onclick = () => restoreSkipped(job, index, button, message);
    message.setAttribute('role', 'status');
    row.append(label, button, message);
    list.append(row);
  });
  overview.append(list);
}
async function showMake(resumeId){const url=$('url').value.trim();
 if(!resumeId&&!url&&!id){urlProblem('Paste a video link or upload a file first.');$('url').focus();return;}
 if(!resumeId&&!id&&!looksLikeLink(url)){urlProblem('Paste a full YouTube, Twitch or Kick video URL.');$('url').focus();return;}
 const b=$('make');const held=[b,$('resume-make')].includes(document.activeElement);b.disabled=true;updatePrimary();$('make-results').hidden=false;if(held)$('make-results').focus({preventScroll:true});   // the button that started the batch is disabled or hidden now: keep a keyboard user's place at the results
 $('make-grid').replaceChildren();$('make-overview').hidden=true;$('make-progress').style.width='2%';$('make-steps').innerHTML=makeStepsMarkup('source');
 try{const {job}=resumeId?await request('/make/'+resumeId+'/resume',{}):await request('/make',{...(url?{url}:{id}),count:Number($('count').value),mode:$('mode').value,source_height:Number(($('srcq')||{}).value)||1080,accurate:$('accurate').value,min_len:Number($('minlen').value),max_len:Number($('length').value),layout:makeLayout(),aspect:$('aspect').value,resolution:Number($('resolution').value),fps:Number($('fps').value),cam:rect.cam,game:rect.game,top:Number($('top').value)/100,caption_style:style,language:$('language').value==='auto'?'':$('language').value,...(()=>{const pe=$('part-end')&&$('part-end').value.trim();if(!pe)return {};const a0=hms($('part-start').value||'0'),b0=hms(pe);return b0>a0?{from_s:a0,to_s:b0}:{};})()});
  localStorage.setItem('neon-last-make',job);refreshResume();
  const shown=new Set();
  for(;;){const s=await request('/make/'+job);$('make-status').textContent=(s.stage||s.status)+' · '+Math.round((s.progress||0)*100)+'%';$('make-progress').style.width=Math.max(2,(s.progress||0)*100)+'%';$('make-steps').innerHTML=makeStepsMarkup(s.phase);
   (s.clips||[]).forEach(c=>{if(shown.has(c.file))return;shown.add(c.file);const d=document.createElement('div');d.className='mk';d.dataset.file=c.file;d.dataset.review=clipReady(c)?'ready':'review';
    if(c.error){showError(d,c.error);}else{const vid=document.createElement('video');vid.src='/media/'+c.file;vid.controls=true;vid.preload='metadata';const t=document.createElement('b');t.textContent=c.title;t.dataset.i18n='off';const m=document.createElement('small');m.textContent=Math.round(c.start)+'–'+Math.round(c.end)+'s · score '+c.score;if(c.hook){const hk=document.createElement('span');hk.dataset.i18n='off';hk.textContent=' · "'+c.hook+'"';m.append(hk);}const a=document.createElement('a');a.href='/media/'+c.file;a.download=fileName(c.title,c.file,'mp4');a.textContent='Download MP4';const rs=document.createElement('small');const why=document.createElement('span');why.dataset.i18n='off';why.textContent=[c.reason,c.review_reason].filter(Boolean).join(' · ');rs.append(why);if(c.flags&&c.flags.length){rs.append(document.createElement('br'));const fl=document.createElement('span');fl.className='vflag';fl.textContent='Check before posting: '+c.flags.join(', ');rs.append(fl);}const vb=document.createElement('div');vb.className='viral';const ax=c.axes||{};const fmt=v=>v==null?'–':v;vb.title='Viral score is a heuristic: loudness, shouting, what is said, on-screen action and a local AI read. Your star ratings tune it.';const pt=c.parts||{},bar=(k,n)=>pt[k]==null?'':'<span class="vp"><i>'+n+'</i><em style="width:'+Math.round(Math.max(0,Math.min(25,pt[k]))*4)+'%"></em><small>'+pt[k]+'</small></span>';vb.innerHTML='<b>🔥 Viral '+(c.viral??c.score??'–')+'</b><span class="vr '+(clipReady(c)?'ok':'rv')+'">'+(clipReady(c)?'Ready to post':'Review first')+'</span>'+(Object.keys(pt).length?'<div class="vparts">'+bar('hook','Hook')+bar('engagement','Engagement')+bar('value','Value')+bar('shareability','Share')+'</div>':'<span>Energy '+fmt(ax.energy)+'</span><span>Action '+fmt(ax.action)+'</span><span>Words '+fmt(ax.words)+'</span><span>AI '+fmt(ax.ai)+'</span>');
    const metrics=document.createElement('div');
    metrics.innerHTML=[['Energy',ax.energy],['Action',ax.action],['Words',ax.words],['AI',ax.ai]].map(([label,value])=>'<div class="result-metric"><b>'+label+'</b><span><i style="width:'+Math.max(0,Math.min(100,Number(value)||0))+'%"></i></span><small>'+fmt(value)+'</small></div>').join('');const stars=document.createElement('div');stars.className='stars';stars.title='Rate this clip: it teaches Pegao what a good clip is';
    for(let n=1;n<=5;n++){const sb=document.createElement('button');sb.textContent='★';sb.setAttribute('aria-label','Rate '+n+' star'+(n===1?'':'s'));sb.onclick=async()=>{try{const r=await request('/feedback',{file:c.file,rating:n});[...stars.children].forEach((x,i)=>x.classList.toggle('on',i<n));fb.textContent=ratingMessage(r);}catch(e){showError(fb,e);}};stars.append(sb);}
    const fb=document.createElement('small');fb.className='fb';fb.textContent='Rate this clip ↑';const edit=document.createElement('button');edit.textContent='Edit clip';edit.onclick=()=>openSavedClip(d.dataset.file).catch(fail);d.append(vid,t,vb,metrics,m,rs,a,edit,campaignButton(s.game,c.hashtags),stars,fb);}
    appendVisualReview(d,c.visual_review);$('make-grid').append(d);});
   if(s.status==='error')throw jobError(s);if(s.status==='done'){showResultsOverview(s,job);if(!(s.clips||[]).length){$('make-status').textContent=s.stage||'No moments matched. Broaden your filters and try again.';break;}$('make-status').textContent='Done · '+(s.clips||[]).length+' clips in '+s.elapsed_seconds+'s · also in My clips ('+(s.engine||'')+')';break;}
   await sleep(1000);}}catch(e){showError($('make-status'),e);}finally{b.disabled=false;refreshResume();updatePrimary();}}
$('make').onclick=()=>showMake(null);
async function refreshResume(){const job=localStorage.getItem('neon-last-make');const button=$('resume-make');button.hidden=true;if(job)try{const row=await request('/make/'+job);button.hidden=!row.can_resume;button.onclick=()=>showMake(job);}catch{}updatePrimary();}
refreshResume();

const PRESETS={tl:{cam:{x:0,y:0,w:.24,h:.32},game:{x:.24,y:0,w:.76,h:1}},tr:{cam:{x:.76,y:0,w:.24,h:.32},game:{x:0,y:0,w:.76,h:1}},
 bl:{cam:{x:0,y:.68,w:.24,h:.32},game:{x:.24,y:0,w:.76,h:1}},br:{cam:{x:.76,y:.68,w:.24,h:.32},game:{x:0,y:0,w:.76,h:1}},bc:{cam:{x:.37,y:.68,w:.26,h:.32},game:{x:0,y:0,w:1,h:.68}}};
let preset=null;
function applyPreset(k,save=true){preset=k;document.querySelectorAll('[data-preset]').forEach(b=>b.classList.toggle('on',b.dataset.preset===k));
 if(k==='none'){$('preset-note').textContent='Blurred full frame, no separate facecam.';document.querySelector('[data-layout=blur]')?.click();}
 else{rectEdited=true;if($('cam-auto'))$('cam-auto').checked=false;rect={cam:{...PRESETS[k].cam},game:{...PRESETS[k].game}};$('preset-note').textContent='Preset set. Fine-tune by drawing in Frame & layout (Advanced) if your cam sits a bit differently.';document.querySelector('[data-layout=stack]')?.click();}
 if(save)try{localStorage.setItem('neonclipping-preset',k);}catch(e){}}
document.querySelectorAll('[data-preset]').forEach(b=>b.onclick=()=>applyPreset(b.dataset.preset));
try{const k=localStorage.getItem('neonclipping-preset');if(k)applyPreset(k,false);}catch(e){}

// Make clips uses what the user set up: preset or drawn boxes -> that layout; else the layout they clicked; else blurred full frame.
function makeLayout(){return (layoutClicked||rectEdited)?layout:'blur';}

async function loadNativeLayouts(){
 const serial=++layoutLoadSerial;const entries=await request('/layouts?top='+Number($('top').value)/100+'&aspect='+$('aspect').value+'&resolution='+$('resolution').value);if(serial!==layoutLoadSerial)return;pc.canvas.width=540;pc.canvas.height=Math.round(540*entries[0].height/entries[0].width);
 layoutSpecs=Object.fromEntries(entries.map(x=>[x.id,x]));
 for(const host of [$('layouts'),$('edit-layouts')].filter(Boolean)){host.replaceChildren();
 for(const entry of entries){const button=document.createElement('button');button.className='choice';button.dataset.layout=entry.id;
 const icon=document.createElement('span');icon.className='mini native-layout-mini';icon.style.width=(52*entry.width/entry.height)+'px';icon.setAttribute('aria-hidden','true');
 if(entry.mode==='blur'){const backdrop=document.createElement('i');backdrop.className='layout-backdrop';const inset=document.createElement('i');inset.className='layout-inset';icon.append(backdrop,inset);}
 else for(const layer of entry.layers){const shape=document.createElement('i');shape.className='layout-'+layer.source+(layer.circle?' layout-circle':'');Object.assign(shape.style,{left:(layer.x/entry.width*100)+'%',top:(layer.y/entry.height*100)+'%',width:(layer.w/entry.width*100)+'%',height:(layer.h/entry.height*100)+'%'});icon.append(shape);}
 const name=document.createElement('b');name.textContent=entry.name;const desc=document.createElement('small');desc.textContent=entry.description;
 button.append(icon,name,desc);button.onclick=()=>{layoutClicked=true;setLayout(entry.id);};host.append(button);}}
 setLayout(layout);
}
function drawNativeLayout(source){
 const spec=layoutSpecs[layout];if(!spec)return;const pw=pc.canvas.width,ph=pc.canvas.height,sx=pw/spec.width,sy=ph/spec.height;
 if(spec.mode==='blur'){pc.save();pc.filter='blur(16px)';cover(source,{x:0,y:0,w:1,h:1},-15,-15,pw+30,ph+30);pc.restore();const ratio=Math.min(pw/sourceW,ph/sourceH),w=sourceW*ratio,h=sourceH*ratio;pc.drawImage(source,0,0,sourceW,sourceH,(pw-w)/2,(ph-h)/2,w,h);}
 else{pc.fillStyle='#000';pc.fillRect(0,0,pw,ph);for(const layer of spec.layers){pc.save();if(layer.circle){pc.beginPath();pc.arc((layer.x+layer.w/2)*sx,(layer.y+layer.h/2)*sy,Math.min(layer.w*sx,layer.h*sy)/2,0,Math.PI*2);pc.clip();}pc.filter=layer.source==='cam'?camFilter():'none';cover(source,layer.source==='full'?{x:0,y:0,w:1,h:1}:rect[layer.source],layer.x*sx,layer.y*sy,layer.w*sx,layer.h*sy);pc.filter='none';pc.restore();}}
 if($('safe-zones')?.checked){pc.save();pc.fillStyle='#ff4ba52b';pc.fillRect(0,0,pw,ph*.05);pc.fillRect(0,ph*.875,pw,ph*.125);pc.fillRect(pw*.87,ph*.26,pw*.13,ph*.615);pc.restore();}
}
$('top').addEventListener('input',()=>loadNativeLayouts().catch(fail));
loadNativeLayouts().catch(fail);

async function openSavedClip(file){
 const saved=await request('/clips/'+file+'/edit'),s=saved.settings;
 if(saved.file&&saved.file!==file){swapEditedCards([{previous:file,file:saved.file}]);file=saved.file;}
 document.querySelector('[data-view=editor]').click();
 setSource(saved.source,Number(s.start));setRange(s.start,s.end);savedRange={start:Number(s.start),end:Number(s.end)};rect={cam:{...s.cam},game:{...s.game}};rectEdited=true;if($('cam-auto'))$('cam-auto').checked=false;layoutClicked=true;
 $('aspect').value=s.aspect||'vertical';$('resolution').value=s.resolution||1080;$('fps').value=s.fps||0;$('top').value=Math.round((s.top||.32)*100);$('edit-top').value=$('top').value;await loadNativeLayouts();setLayout(s.layout||'stack');
 style=s.caption_style||'karaoke';document.querySelectorAll('[data-style]').forEach(b=>b.classList.toggle('active',b.dataset.style===style));
 $('language').value=s.language||'';$('captions').checked=s.captions!==false;$('caption-y').value=s.caption_y||1450;
 $('hook').value=s.hook||'';$('clip-title').value=s.title||'';$('post-caption').value=s.post_caption||'';
 words=s.words||[];wordRange=signature();renderWords();editingClip=file;$('saved-edit').hidden=false;const n=Number(saved.video_clips)||1;$('apply-video').textContent=n>1?'Apply to all '+n+' clips of this video':'Apply to this clip';$('apply-one').hidden=n<=1;
 status(n>1?'Saved clip loaded. Your change will apply to all '+n+' clips of this video (each keeps its own words and title).':'Saved clip loaded. Change framing or captions; saved source and words are reused.');
}
function swapEditedCards(edited){
 for(const e of edited||[]){const olds=[e.previous,...(e.was||[])];const card=[...document.querySelectorAll('.mk')].find(x=>olds.includes(x.dataset.file));if(!card)continue;
  card.dataset.file=e.file;const v=card.querySelector('video');if(v){v.src='/media/'+e.file;v.load();}
  const dl=card.querySelector('a[download]');if(dl){dl.href='/media/'+e.file;dl.download=fileName(e.title,e.file,'mp4');}
  const t=card.querySelector('b');if(t&&e.title&&!t.parentElement.classList.contains('viral'))t.textContent=e.title;}
}
async function applySavedEdit(scope){
 if(!editingClip)throw Error('Open Edit clip from My clips first.');
 const settings=exportSettings(id,Number($('start').value),Number($('end').value));
 const changes={};for(const k of ['layout','aspect','resolution','fps','top','cam','game','caption_style','caption_y','captions','hook','title','post_caption'])changes[k]=settings[k];
 const body={file:editingClip,scope,changes};const edited=collectWords();if(edited!==null)body.words=edited;
 const tStart=Number($('start').value),tEnd=Number($('end').value);
 if(savedRange&&(Math.abs(tStart-savedRange.start)>.01||Math.abs(tEnd-savedRange.end)>.01)){
  if(scope!=='one')throw Error('Trimming works on one clip at a time. Press "Only this clip".');
  if(!(tEnd-tStart>=3))throw Error('A clip must be at least 3 seconds long.');
  body.trim={start:tStart,end:tEnd};}
 $('apply-one').disabled=true;$('apply-video').disabled=true;
 try{const {job,clips}=await request('/clips/reedit',body);status('Updating '+clips+' saved clip(s) — no download, AI picking or transcription.');
 for(;;){const result=await request('/status/'+job);status(result.stage||result.status);if(result.status==='error')throw jobError(result);if(result.status==='done'){swapEditedCards(result.clips);if(result.clips?.length){const changed=result.clips.find(c=>c.previous===editingClip)||result.clips[0];editingClip=changed.file;savedRange={start:Number($('start').value),end:Number($('end').value)};showDownload({file:changed.file,srt:changed.srt});}await refreshLibrary();status(clips+' clip(s) updated in '+result.elapsed_seconds+'s. Source, moments and subtitles reused.');break;}await sleep(500);}}
 finally{$('apply-one').disabled=false;$('apply-video').disabled=false;}
}
$('apply-one').onclick=()=>applySavedEdit('one').catch(fail);
$('apply-video').onclick=()=>applySavedEdit('video').catch(fail);

$('edit-top').addEventListener('input',()=>{$('top').value=$('edit-top').value;loadNativeLayouts().catch(fail);});

// ---- Live clipping (record + clips found while it runs + backdated clips)
let liveId=null,liveTimer=null,liveFails=0;
function liveStars(d,file){const stars=document.createElement('div');stars.className='stars';const fb=document.createElement('small');fb.className='fb';fb.textContent='Rate this clip ↑';
 for(let n=1;n<=5;n++){const sb=document.createElement('button');sb.textContent='★';sb.setAttribute('aria-label','Rate '+n+' star'+(n===1?'':'s'));sb.onclick=async()=>{try{const r=await request('/feedback',{file,rating:n});[...stars.children].forEach((x,i)=>x.classList.toggle('on',i<n));fb.textContent=ratingMessage(r);}catch(e){showError(fb,e);}};stars.append(sb);}
 d.append(stars,fb);}
// ---- Live state card: renderLive turns a server state into the card; livechart.js decides which phase it is
const PHASE_LABEL={starting:'Starting','chat-connecting':'Recording',warmup:'Recording',recording:'Recording',reconnecting:'Reconnecting',stopped:'Stopped',ended:'Ended',error:'Error'};
const LIVE_OVER=['stopped','ended','error'],LIVE_CUTTABLE=['chat-connecting','warmup','recording','reconnecting'];
let liveSamples=[],liveStartingSince=null,liveErrorKey='';const liveFailedSeen=new Set();
const liveClock=sec=>{const h=Math.floor(sec/3600),m=String(Math.floor(sec%3600/60)).padStart(2,'0'),s=String(sec%60).padStart(2,'0');return h?h+':'+m+':'+s:m+':'+s;};
// compares with the English the code wrote, not the Spanish on screen, so a poll does not rewrite (and re-announce) an unchanged line
const setText=(el,text)=>{if((window.I18n?I18n.original(el):el.textContent)!==text)el.textContent=text;};
// the window of a clip is [start, end] in session seconds; its mark goes in the middle, between the start and the end of the clip
const clipMoment=c=>c.start!=null&&c.end!=null?(c.start+c.end)/2:c.at!=null?c.at:c.start;
// a live button that disables itself while it has focus would drop a keyboard user at the top of the page: focus moves to the card, so the next Tab reaches the live buttons
const liveHeld=()=>{const a=document.activeElement;return !!(a&&a!==document.body&&a.closest&&a.closest('#live-panel'));};
const liveKeepFocus=held=>{const a=document.activeElement;if(held&&(a===document.body||a.disabled))$('live-card').focus({preventScroll:true});};
function renderLive(s){
 const held=liveHeld();
 liveStartingSince=s&&s.status==='starting'?liveStartingSince||Date.now():null;
 // one sample per completed server bucket; buckets the page missed while the tab slept stay gaps
 const last=liveSamples[liveSamples.length-1];
 if(s&&s.status==='recording'&&s.chat_bucket!=null&&(!last||s.chat_bucket>last.bucket))liveSamples.push({bucket:s.chat_bucket,count:s.chat_last});
 const view=liveView(s&&{...s,waited:liveStartingSince?(Date.now()-liveStartingSince)/1000:0});
 $('live-card').dataset.phase=view.phase;
 setText($('live-phase'),PHASE_LABEL[view.phase]||'');
 setText($('live-clock'),s&&s.elapsed&&view.phase!=='starting'?liveClock(s.elapsed):'');
 setText($('live-title'),s&&s.title?s.title.slice(0,80):'');
 setText($('live-stats'),view.phase==='error'?'':view.message);
 if(view.phase==='error')liveFail(Object.assign(Error(view.message),{detail:''}));
 const clips=s?s.clips:[],started=s&&s.started;
 drawBarcode($('live-barcode'),bucketize(liveSamples),started?cutBuckets(clips.filter(c=>!c.error).map(clipMoment).filter(t=>t!=null),started):[]);
 const h=s?s.hype||0:0;
 $('lv-hype-bar').style.width=h+'%';
 setText($('lv-hype-label'),s?h+'% · '+(s.hype_label||''):'waiting…');
 setText($('lv-hype-info'),s&&s.baseline!=null?(s.msgs30||0)+' comments in the last 30 s (usual '+s.baseline+' per 10 s)'+(s.chat&&s.chat!=='connected (read-only)'?' · chat: '+s.chat:''):'');
 setText($('lv-clips'),String(clips.filter(c=>!c.error).length));
 $('lv-cutting').hidden=!(s&&s.pending);
 setText($('lv-cutting'),s&&s.pending?'Cutting '+s.pending+'…':'');
 $('live-now').disabled=!LIVE_CUTTABLE.includes(view.phase);
 $('live-stop').disabled=view.phase==='idle'||LIVE_OVER.includes(view.phase);
 liveKeepFocus(held);
}
// an error shows once per distinct message until a new session starts, so a poll does not re-open a box the person closed
function liveFail(e){const key=String(e&&e.message||e);if(key===liveErrorKey)return;liveErrorKey=key;showError($('live-error'),e);}
function liveReset(){liveSamples=[];liveStartingSince=null;liveErrorKey='';liveFailedSeen.clear();$('live-grid').replaceChildren();$('live-error').replaceChildren();renderLive(null);}
// the sidebar Live item carries a dot while a session is running
function setLiveDot(on){const top=$('top-live');if(top)top.hidden=!on;const nav=$('side-live');if(!nav)return;let dot=nav.querySelector('.nav-live-dot');
 if(on&&!dot){dot=document.createElement('span');dot.className='nav-live-dot';dot.setAttribute('role','img');dot.setAttribute('aria-label','Live session in progress');nav.append(dot);}
 else if(!on&&dot)dot.remove();}
async function refreshLiveDot(){if(document.hidden)return;try{setLiveDot(!!(await request('/live-active')).live);}catch(e){/* the app is restarting: keep the dot as it was */}}
// Polling: every 2 s. A failed poll keeps the session and retries with a growing pause; only a 404 (the app forgot the session) or Stop ends it.
// A reply that comes back after the page moved to another session is dropped (it compares the id it asked for with the current one).
let liveRetry=null;
const LIVE_LOST='Lost contact with the app, retrying…';
function stopLivePolling(){clearInterval(liveTimer);liveTimer=null;clearTimeout(liveRetry);liveRetry=null;}
// After the session ends or the app forgets it, wait for the next one (the app restarted, or a creator went live) and attach to it.
function liveFollow(){stopLivePolling();liveTimer=setInterval(async()=>{try{const r=await request('/live-active');if(r.live&&r.live!==liveId)attachLive(r.live,false);}catch(e){}},10000);}
function startLivePolling(){stopLivePolling();liveFails=0;liveTimer=setInterval(livePoll,2000);livePoll();}
function attachLive(id,show){const held=liveHeld();if(show)setInputMode('live');if(liveId===id)return;liveId=id;liveReset();$('live-box').hidden=false;$('live-start').disabled=true;liveKeepFocus(held);setLiveDot(true);startLivePolling();}
async function livePoll(){const id=liveId;if(!id)return;
 try{const s=await request('/live/'+id);if(id!==liveId)return;
  if(liveFails){liveFails=0;if(!liveTimer)liveTimer=setInterval(livePoll,2000);}
  liveState=s.status;renderLive(s);
  if(window.LiveSettings)LiveSettings.recent(s.clips.filter(c=>!c.error));      // the list and the counter agree: a failed cut is not a clip
  s.clips.forEach((c,i)=>{if(!c.error||liveFailedSeen.has(i))return;liveFailedSeen.add(i);liveFail(Object.assign(Error(c.error),{detail:''}));liveErrorKey='';});      // each failed cut is explained once, in the error box
  if(LIVE_OVER.includes(s.status)){$('live-start').disabled=false;if(!s.pending)liveFollow();}
  updatePrimary();}
 catch(e){if(id!==liveId)return;
  if(e.status!==404){liveFails++;clearInterval(liveTimer);liveTimer=null;clearTimeout(liveRetry);liveRetry=setTimeout(livePoll,Math.min(15000,2000*2**(liveFails-1)));setText($('live-stats'),LIVE_LOST);return;}
  liveFail(e);liveFollow();liveId=null;$('live-start').disabled=false;liveState=null;renderLive(null);updatePrimary();}}
$('live-start').onclick=async()=>{const url=$('live-url').value.trim();
 if(!url){$('live-box').hidden=false;liveFail(Error('Paste a Twitch or YouTube Live link first.'));liveErrorKey='';return;}
 stopLivePolling();liveId=null;// the previous session (still cutting clips, maybe) is left behind: its late replies are ignored
 $('live-start').disabled=true;$('live-box').hidden=false;liveReset();liveState='starting';renderLive({status:'starting',clips:[]});updatePrimary();
 try{const r=await request('/live/start',{url,layout:makeLayout(),aspect:$('aspect').value,resolution:Number($('resolution').value),fps:Number($('fps').value),cam:rect.cam,game:rect.game,top:Number($('top').value)/100,caption_style:style});
  liveId=r.live;refreshLiveDot();startLivePolling();}
 catch(e){liveFail(e);$('live-start').disabled=false;liveState=null;renderLive(null);updatePrimary();
  if(/already running/.test(e.message)){try{const r=await request('/live-active');if(r.live&&!liveId)attachLive(r.live,false);}catch(_){}}
  if(!liveId)liveFollow();}};   // the start stopped the follow of a finished session; a failed start gives it back
$('live-now').onclick=async()=>{const id=liveId;if(!id)return;try{await request('/live/'+id+'/clip-now',{});}catch(e){if(id===liveId){liveFail(e);liveErrorKey='';}}};
$('live-stop').onclick=async()=>{const id=liveId;if(!id)return;try{await request('/live/'+id+'/stop',{});}catch(e){}if(id===liveId)await livePoll();refreshLiveDot();};

// Re-attach to a live session that is already running (after a page reload) so Stop always works, and light the sidebar dot.
// The creators poll (every 8 s) keeps the dot honest afterwards.
(async()=>{try{const r=await request('/live-active');setLiveDot(!!r.live);if(r.live)attachLive(r.live,true);}catch(e){}})();

// ---- Creators: a list of streamers that Pegao watches and clips automatically when they go live.
const creatorOpts=()=>({cam_auto:$('cam-auto')?.checked??!rectEdited,layout:makeLayout(),aspect:$('aspect').value,resolution:Number($('resolution').value),fps:Number($('fps').value),cam:rect.cam,game:rect.game,top:Number($('top').value)/100,caption_style:style,...(({before,after,captions,hook_mode,hook_text})=>({before,after,captions,hook_mode,hook_text}))(window.__liveOpts?.()||{})});
let creatorSig='',creatorLangSeq=0;const creatorFeedOpen=new Set();
// copy for the language select comes from the inbox string table; it loads after this file, so the first draw may come without it
const lvLang=()=>{try{return BandejaCore.currentLang(localStorage.getItem('pegao-lang'),document.documentElement.lang,false);}catch(e){return 'es';}};
const lvT=key=>window.BandejaCore?BandejaCore.t(key,lvLang()):'';
function creatorLanguageChoices(saved){const out=[['',lvT('creator.language_pc')],['auto',lvT('creator.language_auto')]];
 for(const o of $('language').options)if(o.value&&o.value!=='auto')out.push([o.value,o.textContent]);
 if(saved&&!out.some(([v])=>v===saved))out.push([saved,saved]);return out;}
function agoText(t){if(!t)return 'never';const m=Math.round((Date.now()/1000-t)/60);return m<1?'just now':m<60?m+' min ago':Math.round(m/60)+' h ago';}
function miniCard(clip){const d=document.createElement('div');d.className='mk';d.dataset.file=clip.id;
 const v=document.createElement('video');v.src='/media/'+clip.id;v.controls=true;lazyVideo(v);
 const t=document.createElement('b');t.textContent=clip.title;t.dataset.i18n='off';const m=document.createElement('small');m.textContent=(clip.meta.duration||0).toFixed(0)+' s · '+new Date(clip.created*1000).toLocaleString();
 const a=document.createElement('a');a.href='/media/'+clip.id;a.download=fileName(clip.title,clip.id,'mp4');a.textContent='Download MP4';
 const e=document.createElement('button');e.textContent='Edit clip';e.onclick=()=>openSavedClip(d.dataset.file).catch(failOpening('creator-note'));
 d.append(v,t,m,a,e);return d;}
async function fillCreatorFeed(id,grid){const lib=await request('/library');grid.replaceChildren();const mine=lib.filter(c=>(c.settings||{}).creator===id);
 if(!mine.length){const p=document.createElement('small');p.textContent='No clips yet. They appear here by themselves while this creator is live.';grid.append(p);return;}
 mine.forEach(c=>grid.append(miniCard(c)));}
function chipFor(c){const s=document.createElement('span');s.className='chip';
 if(c.status==='recording'){s.classList.add('recording');s.textContent='● Recording & clipping';}
 else if(c.status==='live'&&c.paused_until){s.classList.add('wait');s.textContent='LIVE · paused for '+Math.max(1,Math.round((c.paused_until-Date.now()/1000)/60))+' min (switch Auto off and on to resume now)';}
 else if(c.status==='live'&&c.waiting){s.classList.add('live');s.textContent='LIVE · waiting for the current stream to finish';}
 else if(c.status==='live'){s.classList.add('live');s.textContent=c.auto?'LIVE · starting…':'LIVE now (auto is off)';}
 else if(c.status==='unknown'){s.textContent='Checking…';}
 else{s.textContent='Offline · checked '+agoText(c.checked);}
 return s;}
async function loadCreators(force){
 const r=await request('/creators');
 const sig=JSON.stringify([lvT('creator.language'),r.creators.map(c=>[c.id,c.status,c.auto,c.clips,c.waiting,c.session,!!c.paused_until,Math.floor((c.checked||0)/30),c.opts?.live_language||''])]);
 const act=await request('/live-active').catch(()=>null);if(act){setLiveDot(!!act.live);if(act.live&&!liveId)attachLive(act.live);}
 if(!force&&sig===creatorSig)return;creatorSig=sig;
 const host=$('creator-list');host.replaceChildren();
 if(!r.creators.length){const p=document.createElement('p');p.className='empty-state';p.textContent='No creators yet. Add a streamer above and Pegao will clip them whenever they go live.';host.append(p);return;}
 for(const c of r.creators){
  const row=document.createElement('div');row.className='creator-row';
  const top=document.createElement('div');top.className='creator-top';
  const nm=document.createElement('b');nm.textContent=c.name;nm.dataset.i18n='off';const pl=document.createElement('span');pl.className='plat';pl.textContent=c.platform;pl.dataset.i18n='off';
  const lab=document.createElement('label');const cb=document.createElement('input');cb.type='checkbox';cb.checked=!!c.auto;
  cb.onchange=async()=>{try {await request('/creators/'+c.id+'/auto',{auto:cb.checked});await loadCreators(true);}
    catch(error){cb.checked=!!c.auto;showError($('creator-note'),error);}};
  lab.append(cb,document.createTextNode('Auto-clip when live'));top.append(nm,pl,chipFor(c),lab);
  const acts=document.createElement('div');acts.className='creator-actions';
  const mk=(txt,fn)=>{const b=document.createElement('button');b.className='secondary';b.textContent=txt;b.onclick=()=>fn(b).catch(e=>showError($('creator-note'),e));acts.append(b);return b;};
  mk('Check now',async b=>{b.disabled=true;$('creator-note').textContent='Checking '+c.name+'…';const x=await request('/creators/'+c.id+'/check',{});$('creator-note').textContent=c.name+(x.live?' is live right now.':' is not live right now.');await loadCreators(true);});
  mk('Use my current layout',async()=>{await request('/creators/'+c.id+'/layout',creatorOpts());$('creator-note').textContent='Saved your current layout, facecam boxes and caption style for '+c.name+'.';});
  const cadence=document.createElement('select');
  cadence.setAttribute('aria-label','Automatic clip interval for '+c.name);
  [[0,'Only detected moments'],[2,'Also every 2 min'],[5,'Also every 5 min'],[10,'Also every 10 min'],[15,'Also every 15 min']].forEach(([value,label])=>{
    const option=document.createElement('option');option.value=value;option.textContent=label;cadence.append(option);
  });
  const savedCadence=String(c.opts?.clip_every||0);
  cadence.value=savedCadence;
  cadence.onchange=async()=>{
    try {await request('/creators/'+c.id+'/layout',{clip_every:Number(cadence.value)});$('creator-note').textContent='Clip interval saved for the next live session.';await loadCreators(true);}
    catch(error){cadence.value=savedCadence;showError($('creator-note'),error);}
  };
  acts.append(cadence);
  if(window.BandejaCore){
    // only the inbox's own Spanish is kept out of the translator; the caption-language names are the page's English source and stay translated
    const speech=document.createElement('label');speech.className='creator-lang';const seq='cl-'+(creatorLangSeq++);
    const label=document.createElement('span'),who=document.createElement('span');label.id=seq+'-t';who.id=seq+'-n';who.hidden=true;label.dataset.i18n=who.dataset.i18n='off';
    label.textContent=lvT('creator.language')+' ';who.textContent=c.name;speech.append(label,who);
    const pick=document.createElement('select');pick.setAttribute('aria-labelledby',label.id+' '+who.id);
    const savedLang=c.opts?.live_language||'';
    creatorLanguageChoices(savedLang).forEach(([value,text])=>{const option=document.createElement('option');option.value=value;option.textContent=text;if(value===''||value==='auto')option.dataset.i18n='off';pick.append(option);});
    pick.value=savedLang;
    pick.onchange=async()=>{
      try {await request('/creators/'+c.id+'/language',{live_language:pick.value});$('creator-note').textContent=lvT('creator.language')+': '+pick.selectedOptions[0].textContent+' · '+c.name;await loadCreators(true);}
      catch(error){pick.value=savedLang;showError($('creator-note'),error);}
    };
    speech.append(pick);acts.append(speech);
  }
  if(c.session)mk('Open live view',async()=>{showLiveControls();attachLive(c.session);$('live-box').scrollIntoView({behavior:'smooth'});});
  mk('Remove',async()=>{if(!confirm('Remove '+c.name+' from your list? Their saved clips stay in My clips; unreviewed live clips stay in the Bandeja.'))return;await request('/creators/'+c.id+'/remove',{});document.dispatchEvent(new Event('creator-watchlist-change'));await loadCreators(true);});
  const det=document.createElement('details');det.className='creator-feed';const sm=document.createElement('summary');sm.textContent='Clips from '+c.name+' ('+c.clips+')';const grid=document.createElement('div');grid.className='make-grid';
  det.append(sm,grid);det.open=creatorFeedOpen.has(c.id);if(det.open)fillCreatorFeed(c.id,grid).catch(()=>{});
  det.ontoggle=()=>{if(det.open){creatorFeedOpen.add(c.id);fillCreatorFeed(c.id,grid).catch(()=>{});}else creatorFeedOpen.delete(c.id);};
  row.append(top,acts,det);host.append(row);}
}
function showLiveControls() {
  document.querySelector('[data-view=editor]').click();
  setInputMode('live');
}
// Create clips has two inputs: a live stream or a recorded video. Only one is on screen; the choice is remembered.
function setInputMode(next) {
  inputMode = next === 'video' ? 'video' : 'live';
  try { localStorage.setItem('pegao-input', inputMode); } catch (e) { /* private mode: not remembered */ }
  $('input-seg').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b.dataset.mode === inputMode));
  $('video-input').hidden = inputMode !== 'video';
  $('live-panel').hidden = inputMode !== 'live';
  lightLiveNav();
  updatePrimary();
  document.dispatchEvent(new Event('pegao-input')); // the summary line under the field follows the source, whichever control changed it
}
// While Create clips is on screen, the sidebar item of the source shown is the lit one: Live for the live source, Create clips for a video.
// Every way into a source goes through setInputMode or the view buttons, so this is the one place that decides.
function lightLiveNav() {
  const live = $('side-live'), editor = document.querySelector('[data-view=editor]');
  if (!live || !editor || $('editor-view').hidden) return;
  live.classList.toggle('active', inputMode === 'live');
  editor.classList.toggle('active', inputMode !== 'live');
}
// One filled primary per state: primaryFor says which of the four buttons, the others become secondary.
function updatePrimary() {
  const which = primaryFor({ mode: inputMode, hasUrl: looksLikeLink($('url').value) || !!id, running: $('make').disabled, interrupted: !$('resume-make').hidden, liveStatus: liveState });
  ['make', 'resume-make', 'live-start', 'live-now'].forEach(key => {
    $(key).classList.toggle('primary', key === which);
    $(key).classList.toggle('secondary', key !== which);
  });
}
$('input-seg').addEventListener('click', e => { const b = e.target.closest('button[data-mode]'); if (b) setInputMode(b.dataset.mode); });
$('url').addEventListener('input', () => { updatePrimary(); if (looksLikeLink($('url').value) || !$('url').value.trim()) urlClear(); });
$('url').addEventListener('change', () => { const v = $('url').value.trim(); if (v && !looksLikeLink(v)) urlProblem('Paste a full YouTube, Twitch or Kick video URL.'); });
try { setInputMode(localStorage.getItem('pegao-input')); } catch (e) { setInputMode('live'); }
async function saveTrackedCreator(url, auto) {
  await request('/creators', { url, ...creatorOpts(), auto });
  document.dispatchEvent(new Event('creator-watchlist-change'));
}
$('creators-browse').onclick = () => document.querySelector('[data-view=youtube]').click();
$('creator-add').onclick=async()=>{const url=$('creator-url').value.trim();if(!url){$('creator-note').textContent='Type a Twitch name or paste a channel link first.';return;}
 try{await saveTrackedCreator(url, true);$('creator-url').value='';$('creator-note').textContent='Added. Checking if they are live…';await loadCreators(true);}catch(e){showError($('creator-note'),e);}};
{const s=document.createElement('div');s.className='skeleton creator-skeleton';s.setAttribute('aria-hidden','true');$('creator-list').replaceChildren(s);}
loadCreators(true).catch(error=>{$('creator-list').replaceChildren();showError($('creator-note'),error);});setInterval(()=>{if(!document.hidden)loadCreators().catch(()=>{});},8000);

$('download-bundle').onclick=async()=>{try{if(!editingClip)throw Error('Open a saved clip first.');status('Preparing this video’s saved clips — no rendering.');const result=await request('/bundles',{file:editingClip,scope:'video'});const link=$('bundle-link');link.href=result.download;link.hidden=false;link.textContent='Download '+result.clips+' clips + subtitles ZIP';status('Bundle ready. Original MP4s, subtitles and post copy are included.');}catch(e){fail(e);}};

let queuePaused=false;
const queueRows=new Map();
async function refreshQueue(){const result=await request('/queue');queuePaused=result.paused;$('queue-pause').textContent=queuePaused?'Resume queue':'Pause queue';
 // a row keeps its node while its own data is the same (the server rewrites `updated` every poll of a running job), so an error box the person opened stays open
 mountRows($('queue-list'),queueRows,result.jobs.map(row=>({key:row.id,sig:JSON.stringify({...row,updated:0}),build:()=>{const card=document.createElement('div');card.className='queue-item';
  const title=document.createElement('b'),source=row.payload.url||row.payload.id;title.append(jobKind(row.kind),' · ');
  if(source){const link=document.createElement('span');link.dataset.i18n='off';link.textContent=source;title.append(link);}else title.append('Saved clip');
  const detail=document.createElement('small');detail.append(jobStatus(row.status));if(row.result.stage)detail.append(' · ',row.result.stage);card.append(title,detail);
  if(row.result.error){const problem=document.createElement('div');problem.setAttribute('aria-live','off');showError(problem,row.result.error);card.append(problem);} // a list that rebuilds is not an alert; detached, so it does not scroll the page
  if(['error','interrupted','canceled'].includes(row.status)){const button=document.createElement('button');button.textContent='Retry';button.onclick=async()=>{await request('/queue/'+row.id+'/retry',{});refreshQueue();};card.append(button);}
  if(row.status==='queued'){const button=document.createElement('button');button.textContent='Cancel waiting job';button.onclick=async()=>{await request('/queue/'+row.id+'/cancel',{});refreshQueue();};card.append(button);}
  return card;}})));}
$('queue-add').onclick=async()=>{try{const urls=$('queue-urls').value.split(/\n/).map(x=>x.trim()).filter(Boolean);if(!urls.length)throw Error('Paste at least one video link.');for(const url of urls){await request('/queue',{kind:'make',not_before:$('queue-time').value?new Date($('queue-time').value).getTime()/1000:0,payload:{url,count:Number($('count').value),mode:$('mode').value,source_height:Number(($('srcq')||{}).value)||1080,accurate:$('accurate').value,min_len:Number($('minlen').value),max_len:Number($('length').value),...creatorOpts()}});}status(urls.length+' video(s) saved to the local processing queue.');await refreshQueue();}catch(e){fail(e);}};
$('queue-pause').onclick=async()=>{try{await request('/queue/pause',{paused:!queuePaused});await refreshQueue();}catch(e){fail(e);}};
$('queue-refresh').onclick=()=>refreshQueue().catch(fail);
$('queue-panel').addEventListener('toggle',()=>{if($('queue-panel').open)refreshQueue().catch(fail);});
setInterval(()=>{if($('queue-panel').open)refreshQueue().catch(()=>{});},2000);

for(const key of ['aspect','resolution'])$(key).addEventListener('change',()=>loadNativeLayouts().catch(fail));

$('timing-editor').onchange=renderWords;
$('shift-captions').onclick=()=>{try{const current=collectWords();if(!current?.length)throw Error('Generate or import subtitles first.');const offset=Number($('caption-shift').value);if(!Number.isFinite(offset))throw Error('Choose a valid shift.');const shifted=current.map(w=>({...w,start:w.start+offset,end:w.end+offset}));const duration=Number($('end').value)-Number($('start').value);if(shifted.some(w=>w.start<0||w.end>duration+.1))throw Error('That shift places words outside the clip. Choose a smaller shift.');words=shifted;renderWords();status('Subtitle times shifted by '+offset+' seconds. Apply or export to update the video.');}catch(e){fail(e);}};

fetch('/healthz').then(r=>r.json()).then(h=>{if(h&&h.ffmpeg===false){const m='FFmpeg is not installed on this computer, so clips cannot be made. Re-run the setup script (it installs FFmpeg), or install it with: winget install Gyan.FFmpeg';fail(m);}}).catch(()=>{});

document.getElementById('report-side')?.addEventListener('click',()=>window.openReport?window.openReport():status('Report tool is still loading, try again in a moment.'));


// In-app update: checks GitHub once, offers one click, and can update by itself when nothing is running.
(async()=>{
 const bar=$('update-bar');if(!bar)return;
 let timer=null;
 const waitBack=async()=>{for(let i=0;i<120;i++){await new Promise(r=>setTimeout(r,2500));try{const h=await fetch('/healthz');if(h.ok){location.reload();return;}}catch(e){}}$('update-text').textContent='The app did not come back. Start Pegao again from the desktop shortcut.';};
 const run=async()=>{clearInterval(timer);$('update-now').disabled=true;$('update-cancel').hidden=true;$('update-text').textContent='Updating... keep this window open. The page reloads by itself.';
  try{await request('/update/apply',{});}catch(e){$('update-text').textContent=e.message;$('update-now').disabled=false;return;}
  for(let i=0;i<400;i++){await new Promise(r=>setTimeout(r,1500));try{const s=await (await fetch('/update/status')).json();if(s.error){$('update-text').textContent='Update failed: '+s.error;$('update-now').disabled=false;return;}if(s.stage)$('update-text').textContent=s.stage;}catch(e){break;}}
  waitBack();};
 try{
  const s=await request('/update/status');
  if(!s.available)return;
  bar.hidden=false;
  $('update-text').innerHTML='<b>A new version of Pegao is ready.</b> It has the latest fixes and features.';
  $('update-now').onclick=run;
  $('update-auto').checked=localStorage.getItem('nc_auto_update')!=='0';
  $('update-auto').onchange=()=>localStorage.setItem('nc_auto_update',$('update-auto').checked?'1':'0');
  if($('update-auto').checked&&!s.busy){let n=8;$('update-cancel').hidden=false;
   $('update-cancel').onclick=()=>{clearInterval(timer);$('update-cancel').hidden=true;$('update-auto').checked=false;localStorage.setItem('nc_auto_update','0');$('update-text').innerHTML='<b>A new version of Pegao is ready.</b> Press Update now when you are ready.';};
   timer=setInterval(()=>{n--;$('update-text').innerHTML='<b>Updating Pegao in '+n+' s</b> (new fixes and features).';if(n<=0)run();},1000);}
 }catch(e){}
})();

function camFilter(){const g=k=>Number(document.getElementById('cam-'+k)?.value);const c=g('contrast')||1,b=g('brightness')||0,s=isNaN(g('saturation'))?1:g('saturation'),k=g('clarity')||0;return `contrast(${c}) brightness(${1+b}) saturate(${s})`+(k>0.05?` contrast(${1+k*0.12})`:'');}
['contrast','brightness','saturation','clarity'].forEach(k=>{const el=document.getElementById('cam-'+k);if(!el)return;const out=document.getElementById('cam-'+k+'-o');const show=()=>{if(out)out.textContent=Number(el.value).toFixed(2);};el.addEventListener('input',()=>{show();if(typeof paint==='function')paint();});show();});
const camReset=document.getElementById('cam-reset');if(camReset)camReset.onclick=()=>{const d={contrast:1,brightness:0,saturation:1,clarity:0};for(const k in d){const el=document.getElementById('cam-'+k);if(el){el.value=d[k];el.dispatchEvent(new Event('input'));}}};

(async()=>{try{const s=await request('/ytdl/settings');if($('yt-browser'))$('yt-browser').value=s.cookies_browser||'';}catch(e){}
 if($('yt-save'))$('yt-save').onclick=async()=>{try{await request('/ytdl/settings',{cookies_browser:$('yt-browser').value});$('yt-note').textContent='Saved. Press Get preview again.';}catch(e){showError($('yt-note'),e);}};
 const watch=new MutationObserver(()=>{const shown=el=>(window.I18n?I18n.original(el):el.textContent)||'';const t=shown($('link-status'))+' '+($('status')?shown($('status')):'');if(/bot check|not a bot/i.test(t)&&$('yt-login'))$('yt-login').open=true;});
 if($('link-status'))watch.observe($('link-status'),{childList:true,characterData:true,subtree:true});
})();

// "Cover image" link next to every MP4 download link of the result cards and live clips (the library keeps its cover in the card menu).
(()=>{const add=a=>{try{const m=(a.getAttribute('href')||'').match(/^\/media\/([A-Za-z0-9]+)$/);if(!m||!a.hasAttribute('download')||a.dataset.cover)return;a.dataset.cover='1';const c=document.createElement('a');c.href='/cover/'+m[1];c.download=(a.download||'').replace(/\.mp4$/,'-portada.jpg')||fileName('',m[1],'jpg','portada');c.textContent='Cover image';c.className=a.className;c.style.marginLeft='10px';a.after(c);}catch(e){}};
 const scan=r=>{if(r.nodeType!==1)return;if(r.tagName==='A')add(r);r.querySelectorAll&&r.querySelectorAll('a[href^="/media/"]').forEach(add);};
 new MutationObserver(ms=>ms.forEach(m=>m.addedNodes.forEach(scan))).observe(document.body,{childList:true,subtree:true});scan(document.body);})();

// System check: one pill. A required check that fails (FFmpeg, encoder, disk) makes it red and names it; an optional one
// (YouTube runtime, AI model) is a note. The pill opens the list of checks, each failing one with its fix. If the check itself
// cannot be read (twice), the list says so and offers a retry.
(()=>{const pill=$('sys-pill'),box=$('readiness');if(!pill||!box)return;
 const tone=(t,...text)=>{pill.dataset.tone=t;pill.replaceChildren(...text);};
 pill.onclick=()=>{box.hidden=!box.hidden;pill.setAttribute('aria-expanded',String(!box.hidden));};
 const fix=async i=>{if(i.key==='ffmpeg'){status('Installing FFmpeg (one time, about a minute)...');try{const r=await request('/readiness/fix',{key:'ffmpeg'});status(r.detail+(r.ok?' Reload the page.':''));}catch(e){fail(Object.assign(Error(e.message),{detail:i.fix}));}return;}if(i.key==='disk'){const sc=document.getElementById('side-storage');if(sc)sc.click();status('Disk almost full: use the clean-up buttons in Storage.');return;}status(i.label+': '+i.fix);};
 const failed=e=>{console.error('System check failed',e);tone('muted','Could not check');box.replaceChildren();const row=document.createElement('div');row.className='rd bad';const t=document.createElement('span');t.textContent='Could not check the system.';const f=document.createElement('button');f.type='button';f.className='btn-text';f.textContent='Try again';f.onclick=load;row.append(t,f);box.append(row);};
 const read=async()=>{try{return await request('/readiness');}catch(e){await sleep(1200);return request('/readiness');}};
 async function load(){tone('muted','Checking…');
  let r;try{r=await read();}catch(e){failed(e);return;}
  box.replaceChildren();
  r.items.forEach(i=>{const row=document.createElement('div');row.className='rd '+(i.ok?'ok':'bad');const l=document.createElement('span');l.textContent=i.label;const b=document.createElement('b');b.textContent=(i.ok?'\u2713 ':'\u26A0 ')+i.detail;row.append(l,b);
   if(!i.ok){const f=document.createElement('button');f.type='button';f.className='btn-text';f.textContent=i.key==='ffmpeg'?'Install FFmpeg':i.key==='disk'?'Open Storage':'How to fix';f.onclick=()=>fix(i);row.append(f);}box.append(row);});
  const bad=r.items.filter(i=>!i.ok&&['ffmpeg','encoder','disk'].includes(i.key)),notes=r.items.filter(i=>!i.ok).length-bad.length;
  if(bad.length){tone('bad','Needs attention: ',...bad.flatMap((i,n)=>[n?', ':'',i.label]));box.hidden=false;pill.setAttribute('aria-expanded','true');}
  else if(notes)tone('info',notes===1?'All good \u00B7 1 note':'All good \u00B7 '+notes+' notes');
  else tone('ok','All good');}
 load();})();

// Cloud AI panel (optional OpenAI-compatible provider)
(async()=>{const q=id=>document.getElementById(id);if(!q('llm-panel'))return;let presets={};
 const note=t=>{q('llm-note').textContent=t;};
 const load=async()=>{try{const s=await request('/llm/settings');presets=s.presets||{};const sel=q('llm-preset');if(sel.options.length<=1)Object.entries(presets).forEach(([k,v])=>{const o=document.createElement('option');o.value=k;o.textContent=v.label;sel.append(o);});
  q('llm-url').value=s.base_url||'';q('llm-model').value=s.model||'';q('llm-on').checked=!!s.enabled;q('llm-key').placeholder=s.has_key?'key saved (leave empty to keep it)':'paste key (kept hidden)';
  if(s.enabled)q('llm-panel').open=true;note(s.ready?'Ready: '+s.model:(s.enabled?'Not complete: address, model and key are needed.':'Off'));}catch(e){}};
 q('llm-preset').onchange=()=>{const p=presets[q('llm-preset').value];if(p){q('llm-url').value=p.base_url;q('llm-model').value=p.model;}};
 q('llm-save').onclick=async()=>{try{await request('/llm/settings',{enabled:q('llm-on').checked,base_url:q('llm-url').value,model:q('llm-model').value,api_key:q('llm-key').value});q('llm-key').value='';await load();}catch(e){showError(q('llm-note'),e);}};
 q('llm-test').onclick=async()=>{note('Testing...');try{await request('/llm/settings',{enabled:q('llm-on').checked,base_url:q('llm-url').value,model:q('llm-model').value,api_key:q('llm-key').value});q('llm-key').value='';const r=await request('/llm/test',{});await load();if(r.ok)note('Works: '+r.model+' answered in '+r.ms+' ms');else showError(q('llm-note'),r.error);}catch(e){showError(q('llm-note'),e);}};
 q('llm-forget').onclick=async()=>{try{await request('/llm/forget-key',{});await load();note('Key removed from this computer.');}catch(e){showError(q('llm-note'),e);}};
 load();})();
