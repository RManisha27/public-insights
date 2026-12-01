
 































<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>PPIIA – Public Policy Insight & Impact Analyzer</title>
<style>
:root{--bg:#f6f7fb;--card:#fff;--tx:#1c2233;--mut:#667;--ac:#2f5fd0;--bd:#dde1ee;--g:#2e9e5b;--r:#d64545;--y:#e0a030;--n:#8a8f98;box-sizing:border-box;padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}
@media(prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#12151c;--card:#1b2030;--tx:#e8ebf5;--mut:#9aa3b8;--ac:#7ea2ff;--bd:#2c3347;color-scheme:dark}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:20px 16px 60px}
h1{font-size:1.6rem;margin:.2em 0}h2{font-size:1.15rem;margin:1.2em 0 .4em}.sub{color:var(--mut);margin:0 0 18px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:16px;margin:12px 0}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin:12px 0}
button,.tab{font:inherit;border:1px solid var(--bd);background:var(--card);color:var(--tx);border-radius:8px;padding:8px 14px;cursor:pointer}
button.pri,.tab.on{background:var(--ac);border-color:var(--ac);color:#fff}button:disabled{opacity:.5;cursor:wait}
textarea,input[type=text]{width:100%;font:inherit;background:var(--bg);color:var(--tx);border:1px solid var(--bd);border-radius:8px;padding:10px}
textarea{min-height:170px;resize:vertical}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}.grow{flex:1;min-width:180px}
.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px}
.meta div{background:var(--bg);border-radius:8px;padding:10px}.meta b{display:block;color:var(--mut);font-size:.75rem;text-transform:uppercase}
ul{margin:.3em 0;padding-left:1.2em}li{margin:.25em 0}.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px}
.bar{display:grid;grid-template-columns:140px 1fr;gap:10px;align-items:center;margin:8px 0;font-size:.9rem}
.trk{position:relative;height:18px;background:var(--bg);border-radius:9px}.trk:after{content:"";position:absolute;left:50%;top:0;bottom:0;width:1px;background:var(--mut)}
.fill{position:absolute;top:2px;bottom:2px;border-radius:7px}.why{grid-column:2;color:var(--mut);font-size:.82rem;margin-top:-4px}
.tl{border-left:3px solid var(--ac);padding-left:14px;margin-left:6px}.tl p{margin:0 0 12px}.tag{font-size:.72rem;background:var(--bg);border-radius:6px;padding:1px 6px;color:var(--mut)}
.note{color:var(--mut);font-size:.85rem}.err{color:var(--r)}.qa{border-top:1px solid var(--bd);padding-top:10px;margin-top:10px;white-space:pre-wrap}
</style></head><body><main>
<h1>🏛️ Public Policy Insight & Impact Analyzer</h1>
<p class="sub">Simplifying government bills for every citizen. Paste a bill or upload a PDF to get a plain-English analysis.</p>

<div class="card" id="input">
  <div class="tabs"><button class="tab on" data-m="paste">Paste text</button><button class="tab" data-m="pdf">Upload PDF / TXT</button><button id="demo">Try a short sample</button></div>
  <div id="m-paste"><textarea id="txt" placeholder="Paste the text of a bill here (Statement of Objects, clauses, etc.)…"></textarea></div>
  <div id="m-pdf" hidden><input type="file" id="file" accept=".pdf,.txt,application/pdf,text/plain"><p class="note" id="fnote">Text is extracted in your browser.</p></div>
  <div class="row" style="margin-top:10px"><button class="pri" id="go">🔍 Generate analysis</button><span class="note" id="stat"></span></div>
  <p class="note">Tip: sansad.in bill pages need JavaScript, so download the bill PDF and upload it here. Very long bills are cut to about 150,000 characters.</p>
</div>
<div id="out"></div>
</main>
<script src="https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js"></script>
<script>
const $=s=>document.querySelector(s);
const h=(t,p={},...k)=>{const e=document.createElement(t);for(const[a,v]of Object.entries(p)){if(a==='class')e.className=v;else e[a]=v}k.flat().forEach(c=>e.append(c instanceof Node?c:document.createTextNode(c??'')));return e};
let text='',data=null,sample=null,dl=null;
const MAX=150000;
const SAMPLE=`THE PUBLIC LIBRARIES (DIGITAL ACCESS) BILL, 2026\nA Bill to provide free digital access in public libraries.\nStatement of Objects and Reasons: Many citizens lack internet access. The Bill introduced by the Minister of Education in Lok Sabha requires every district library to provide free broadband and e-books.\n1. Short title. 2. Every district library shall offer free internet for at least four hours a day. 3. The Central Government shall fund 60 per cent of the cost and States 40 per cent. 4. Private publishers shall license e-books to libraries at regulated rates. 5. The Public Libraries Act, 1998 is amended to add digital services. 6. A penalty of up to Rs. 50,000 applies to non-compliance by a library authority.`;
document.querySelectorAll('.tab').forEach(b=>b.onclick=()=>{document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('on',x===b));$('#m-paste').hidden=b.dataset.m!=='paste';$('#m-pdf').hidden=b.dataset.m!=='pdf'});
$('#demo').onclick=()=>{$('#txt').value=SAMPLE;document.querySelector('[data-m=paste]').click()};
async function readPdf(f){
  if(!window.pdfjsLib)throw new Error('The PDF reader could not load. Paste the text instead.');
  pdfjsLib.GlobalWorkerOptions.workerSrc='https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js';
  const pdf=await pdfjsLib.getDocument({data:await f.arrayBuffer()}).promise;let o='';
  for(let i=1;i<=pdf.numPages;i++){const c=await(await pdf.getPage(i)).getTextContent();o+=c.items.map(x=>x.str).join(' ')+'\n';$('#fnote').textContent=`Reading page ${i}/${pdf.numPages}…`}
  return o}
$('#file').onchange=async e=>{const f=e.target.files[0];if(!f)return;try{text=f.name.toLowerCase().endsWith('.pdf')?await readPdf(f):await f.text();$('#fnote').textContent=`Loaded ${f.name}: ${text.length.toLocaleString()} characters.`;if(text.trim().length<200)$('#fnote').textContent+=' Very little text found; a scanned PDF needs OCR.'}catch(x){text='';$('#fnote').textContent='Could not read file: '+x.message}};
const KW=['bill','act','parliament','lok sabha','rajya sabha','statement of objects','introduced','minister','section','clause','amend'];
const valid=t=>t.length>300&&KW.filter(k=>t.toLowerCase().includes(k)).length>=3;
const PROMPT=`You are a neutral, non-partisan public policy analyst for Indian parliamentary bills. Explain in plain English at an 8th-grade level. Use ONLY the bill text; never invent clauses, numbers, dates or Acts. If something is not stated, use "Not stated in the bill" or an empty list. Forecasts are inferences: word them with "likely" or "may". Max 6 items per list except summary (10-20 bullets). Return ONLY one JSON object:
{"title":"","ministry":"","sector":"one main sector","secondary_sectors":[],"objective":"2-3 sentences","summary":[],"key_provisions":[],"stakeholders":[],
"impact":{"citizens":[],"businesses":[],"government":[],"industries_markets":[],"ngos":[]},
"industries":[{"name":"","effect":"Benefit|Restriction|Mixed|Neutral","score":-5 to 5,"reason":""}],"opportunities":[],
"forecast":{"short":["0-1 year"],"medium":["1-5 years"],"long":["over 5 years"]},
"chronology":[{"year":"","type":"Act|Amendment|Bill|Committee|Policy","event":""}],"related_acts":[{"name":"","relation":""}],
"risks":{"controversial":[],"backlash":[],"implementation":[],"cost_rights":[]},"positives":[],"negatives":[]}
Chronology and related_acts may only use items the bill mentions; include this bill as the last chronology event.`;
const arr=x=>Array.isArray(x)?x.map(i=>typeof i==='object'?Object.values(i).join(' — '):String(i)):[];
function parse(s){s=s.replace(/^```(?:json)?|```$/gim,'');return JSON.parse(s.slice(s.indexOf('{'),s.lastIndexOf('}')+1))}
async function ensure(){if(!sample)sample=await claude.use('sample');if(!dl)dl=await claude.use('downloads');return sample}
$('#go').onclick=async()=>{
  const pasted=$('#txt').value.trim();const t=(pasted||text).trim();const out=$('#out');out.replaceChildren();
  if(!valid(t)){out.append(h('p',{class:'err'},'This does not look like a government bill. Paste more of the bill text or upload its PDF.'));return}
  const s=await ensure();if(!s){out.append(h('p',{class:'err'},'Claude analysis is not available in this view. Open the page from claude.ai while signed in.'));return}
  $('#go').disabled=true;$('#stat').textContent='Analysing… this can take up to a minute.';
  try{const body=t.slice(0,MAX);text=t;const r=await s(PROMPT+'\n\nBILL TEXT:\n'+body,{modelTier:'default'});data=parse(r.text);render(t.length>MAX)}
  catch(e){out.append(h('p',{class:'err'},'Analysis failed: '+(e.message||e.code||'unknown error')+(e.code==='not_granted'?' (permission was declined)':'')))}
  $('#go').disabled=false;$('#stat').textContent=''};
const ul=a=>{a=arr(a);return a.length?h('ul',{},a.map(x=>h('li',{},x))):h('p',{class:'note'},'Not stated in the bill.')};
const COL={Benefit:'var(--g)',Restriction:'var(--r)',Mixed:'var(--y)',Neutral:'var(--n)'};
function sec(t,...k){return h('div',{},h('h2',{},t),...k)}
function render(cut){
  const d=data,out=$('#out'),im=d.impact||{},fc=d.forecast||{},rk=d.risks||{};out.replaceChildren();
  const head=h('div',{class:'card'},h('h2',{style:'margin-top:0'},d.title||'Bill analysis'),
    h('div',{class:'meta'},...[['Ministry',d.ministry],['Sector',d.sector],['Also touches',arr(d.secondary_sectors).join(', ')||'—']].map(([a,b])=>h('div',{},h('b',{},a),b||'Not stated'))),
    h('div',{class:'row',style:'margin-top:10px'},h('button',{onclick:()=>save('json')},'⬇️ JSON'),h('button',{onclick:()=>save('md')},'⬇️ Report (.md)')),
    cut?h('p',{class:'note'},'Note: only the first 150,000 characters were analysed.'):'');
  const inds=(d.industries||[]).map(i=>({...i,score:Math.max(-5,Math.min(5,parseInt(i.score)||0))}));
  const P={
    '📝 Summary':[sec('What does it mean for a normal person?',ul(d.summary)),sec('Why was it introduced?',h('p',{},d.objective||'Not stated')),sec('Key provisions',ul(d.key_provisions)),sec('Stakeholders',ul(d.stakeholders))],
    '📈 Impact':[...[['citizens','👥 Citizens'],['businesses','🏢 Businesses'],['government','🏛️ Government'],['industries_markets','📊 Industries / markets'],['ngos','🤝 NGOs']].map(([k,l])=>sec(l,ul(im[k]))),
      sec('Forecast (AI inference, not prediction)',h('div',{class:'cols'},h('div',{},h('b',{},'Short term (0–1 yr)'),ul(fc.short)),h('div',{},h('b',{},'Medium term (1–5 yrs)'),ul(fc.medium)),h('div',{},h('b',{},'Long term (>5 yrs)'),ul(fc.long))))],
    '🏭 Industries':[sec('Industry impact (−5 restricted … +5 benefit)',...(inds.length?inds.map(i=>h('div',{class:'bar'},h('span',{},i.name),h('div',{class:'trk'},h('div',{class:'fill',style:`background:${COL[i.effect]||'var(--n)'};width:${Math.abs(i.score)*10}%;${i.score<0?'right:50%':'left:50%'}`})),h('div',{class:'why'},`${i.effect} (${i.score>0?'+':''}${i.score}): ${i.reason||''}`))):[h('p',{class:'note'},'No industry impact identified.')]),sec('New opportunities',ul(d.opportunities))],
    '🕰️ Chronology':[sec('Policy timeline',h('div',{class:'tl'},...((d.chronology||[]).slice().sort((a,b)=>(parseInt(a.year)||9999)-(parseInt(b.year)||9999)).map(e=>h('p',{},h('b',{},e.year||'—'),' ',h('span',{class:'tag'},e.type||''),' '+(e.event||'')))))),sec('Related Acts',ul((d.related_acts||[]).map(a=>`${a.name} (${a.relation||'refers to'})`)))],
    '⚠️ Risks':[['controversial','🔥 Controversial areas'],['backlash','📢 Possible public backlash'],['implementation','🛠️ Implementation challenges'],['cost_rights','💰 Cost / rights concerns']].map(([k,l])=>sec(l,ul(rk[k]))),
    '⚖️ Pros & cons':[h('div',{class:'cols'},sec('👍 Positives',ul(d.positives)),sec('👎 Negatives',ul(d.negatives)))]};
  const tabs=h('div',{class:'tabs'}),body=h('div',{class:'card'});
  const show=n=>{[...tabs.children].forEach(b=>b.classList.toggle('on',b.textContent===n));body.replaceChildren(...P[n])};
  Object.keys(P).forEach(n=>tabs.append(h('button',{class:'tab',onclick:()=>show(n)},n)));
  const qin=h('input',{type:'text',placeholder:'Ask a question about this bill…'}),qout=h('div'),qb=h('button',{class:'pri'},'Ask');
  const ask=async()=>{const q=qin.value.trim();if(!q)return;qb.disabled=true;const a=h('div',{class:'qa'},'Q: '+q+'\nThinking…');qout.prepend(a);
    try{const r=await sample(`Answer using ONLY this bill text. Use simple English and cite clause numbers if visible. If the answer is not in it, say "The bill text does not say."\n\nBILL TEXT:\n${text.slice(0,MAX)}\n\nQUESTION: ${q}`,{cache:false,modelTier:'quick'});a.textContent='Q: '+q+'\nA: '+r.text}catch(e){a.textContent='Q: '+q+'\nCould not answer: '+(e.message||e.code)}qb.disabled=false;qin.value=''};
  qb.onclick=ask;qin.onkeydown=e=>{if(e.key==='Enter')ask()};
  out.append(head,tabs,body,h('div',{class:'card'},h('h2',{style:'margin-top:0'},'💬 Ask about this bill'),h('div',{class:'row'},h('div',{class:'grow'},qin),qb),qout),h('p',{class:'note'},'AI-generated analysis. Verify against the official bill text.'));
  show('📝 Summary')}
function md(){const d=data,L=(t,a)=>`\n## ${t}\n`+(arr(a).map(x=>'- '+x).join('\n')||'Not stated');return `# ${d.title}\nMinistry: ${d.ministry}\nSector: ${d.sector}\n\n## Objective\n${d.objective}`+L('Summary',d.summary)+L('Key provisions',d.key_provisions)+L('Stakeholders',d.stakeholders)+Object.entries(d.impact||{}).map(([k,v])=>L('Impact: '+k,v)).join('')+L('Forecast: short term',d.forecast?.short)+L('Forecast: medium term',d.forecast?.medium)+L('Forecast: long term',d.forecast?.long)+L('Positives',d.positives)+L('Negatives',d.negatives)}
async function save(kind){await ensure();if(!dl){alert('Downloads are not available in this view.');return}
  try{await dl.save(kind==='json'?{filename:'bill_analysis.json',data:JSON.stringify(data,null,2)}:{filename:'bill_analysis.md',data:md()})}catch(e){if(e.code!=='declined')alert('Could not save: '+(e.message||e.code))}}
</script></body></html>
