/* Local, dependency-free slide player. Works from file:// and a static server. */
const slides = [...document.querySelectorAll('.slide')];
const deck = document.querySelector('#deck');
const select = document.querySelector('#slide-select');
const speaker = document.querySelector('#speaker-panel');
const notesButton = document.querySelector('#notes-toggle');
let index = 0;
let idleTimer;

const escapeText = value => String(value).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const palette = {python:'#d4b8e3',basal:'#c4a4ff',bielik:'#ff98ce',tool:'#97e3da',user:'#fff0fa'};

function node(x,y,w,title,subtitle,kind='python') {
  const c = palette[kind];
  return `<g><rect x="${x}" y="${y}" width="${w}" height="88" rx="12" fill="#25132f" fill-opacity=".92" stroke="${c}" stroke-width="1.7"/><text x="${x+20}" y="${y+32}" fill="${c}" font-size="24" font-weight="700">${escapeText(title)}</text><text x="${x+20}" y="${y+62}" fill="#ddc9e6" font-size="18">${escapeText(subtitle)}</text></g>`;
}
function decision(x,y,firstLine,secondLine) {
  return `<g><polygon points="${x},${y-68} ${x+125},${y} ${x},${y+68} ${x-125},${y}" fill="#25132f" fill-opacity=".92" stroke="${palette.bielik}" stroke-width="2"/><text x="${x}" y="${y-7}" text-anchor="middle" fill="${palette.bielik}" font-size="24" font-weight="700">${escapeText(firstLine)}</text><text x="${x}" y="${y+22}" text-anchor="middle" fill="#ddc9e6" font-size="18">${escapeText(secondLine)}</text></g>`;
}
function edge(path,label='',x=0,y=0,dashed=false,labelSize=17) {
  return `<g><path d="${path}" fill="none" stroke="#d5badf" stroke-width="2" ${dashed?'stroke-dasharray="6 6"':''} marker-end="url(#arrow)"/>${label?`<text x="${x}" y="${y}" fill="#cfb4d9" font-size="${labelSize}">${escapeText(label)}</text>`:''}</g>`;
}
function svg(title,content) {
  return `<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="${escapeText(title)}" viewBox="0 0 1416 410"><title>${escapeText(title)}</title><defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#d5badf"/></marker></defs>${content}</svg>`;
}
const diagrams = {
  react: svg('Cykl ReAct na podstawie n8n: zapytanie trafia do modelu, który wybiera akcję lub odpowiedź; wynik narzędzia wraca jako obserwacja do kolejnej decyzji',
    edge('M708 93 V117')+
    edge('M583 185 H325 V300','',0,0,true)+
    edge('M833 185 H1150 V300','Zakończenie',945,170,true)+
    edge('M500 344 H708 V253','Observe',525,325,false,21)+
    node(578,5,260,'Zapytanie','Użytkownik podaje zadanie.','user')+
    decision(708,185,'Reason','Model wybiera krok.')+
    node(150,300,350,'Act','Kod wykonuje wybraną akcję.','tool')+
    node(1000,300,300,'Odpowiedź','Agent zwraca wynik.','user')),
  complaints: svg('Reklamacja: dane klienta i zamówienia, dwa sygnały Basala, polityka Python, odpowiedź Bielika i fikcyjne przekazanie narzędziem',
    edge('M240 89 H320')+edge('M570 89 H650')+edge('M930 89 H1020')+
    edge('M1200 133 V255')+edge('M1020 299 H930')+edge('M650 299 H570')+
    edge('M445 133 V193 H130 V255','brakuje danych',185,183,true)+edge('M20 299 H5 V89 H20','',0,0,true)+
    node(20,45,220,'Wiadomość','klient i reklamacja','user')+
    node(320,45,250,'Dane zamówienia','odczyt + wybór produktu')+
    node(650,45,280,'Basal: dwa score','irytacja oraz pilność','basal')+
    node(1020,45,375,'Polityka w Pythonie','cena, pewność, wybór flagi')+
    node(1020,255,375,'Odpowiedź Bielika','3 zdania + walidacja / szablon','bielik')+
    node(650,255,280,'forward_complaint','FunctionTool, zapis JSONL','tool')+
    node(320,255,250,'Potwierdzenie','fikcyjny numer DEMO','tool')+
    node(20,255,220,'Dopytanie','kolejna tura użytkownika','user')),
  office: svg('Sprawa urzędowa: routing Basala, doprecyzowanie przy niskiej pewności, zbieranie pól, redakcja Bielika i plik DOCX',
    edge('M240 89 H320')+edge('M580 89 H660')+edge('M940 89 H1020')+
    edge('M450 133 V255','niska pewność',470,201,true)+edge('M320 299 H280 V89 H320','doprecyzowanie',92,207,true)+
    edge('M1200 133 V255','komplet pól',1220,201)+edge('M1020 299 H940')+
    edge('M1385 89 H1405 V17 H1140 V45','brak pola: pytanie i kolejna tura',1070,8,true)+
    node(20,45,220,'Opis sprawy','wiadomość mieszkańca','user')+
    node(320,45,260,'Basal: choice','typ sprawy + inna','basal')+
    node(660,45,280,'Wybór formularza','udostępnienie wzoru DOCX')+
    node(1020,45,365,'Pola i walidacja','stan sesji, kolejne pytania')+
    node(320,255,260,'Doprecyzowanie','lub ręczny wybór sprawy','user')+
    node(1020,255,365,'Opis Bielika','sekcje i akapity z podanych faktów','bielik')+
    node(660,255,280,'Gotowy szkic DOCX','szablon + dane + opis','tool')),
  jobs: svg('Oferty pracy: skan, wymagania, dopasowanie i ranking, równoległy agent CV dla każdej zaakceptowanej oferty, a następnie podsumowanie całego przebiegu',
    edge('M265 89 H345')+edge('M630 89 H710')+edge('M1025 89 H1095')+
    edge('M1245 133 V175 H160 V225','dla każdej pasującej oferty',370,161)+
    edge('M525 175 V225')+edge('M890 175 V225')+
    edge('M160 313 V360 H1070 V269 H1115')+edge('M525 313 V360')+edge('M890 313 V360')+
    edge('M1395 89 H1405 V195 H1255 V225','brak ofert',1270,184,true)+
    node(20,45,245,'ScanOffers','7 ofert demonstracyjnych')+
    node(345,45,285,'Wymagania','ekstrakcja dla ofert live','bielik')+
    node(710,45,315,'Dopasowanie','Python + Basal','basal')+
    node(1095,45,300,'Ranking','100%, 82%, 80%: akceptacja')+
    node(20,225,280,'Agent CV 1','CV dla oferty .NET','bielik')+
    node(385,225,280,'Agent CV 2','CV dla oferty Java','bielik')+
    node(750,225,280,'Agent CV 3','CV dla oferty integracji','bielik')+
    node(1115,225,280,'Podsumowanie','Bielik opisuje cały przebieg','bielik')),
};
document.querySelectorAll('[data-diagram]').forEach(element => {
  const name = element.dataset.diagram;
  if (Object.hasOwn(diagrams, name)) {
    element.innerHTML = diagrams[name];
  } else {
    element.textContent = 'Nie udało się wczytać diagramu. Odśwież prezentację.';
    console.error(`Missing presentation diagram: ${name}`);
  }
});

slides.forEach((slide,i)=>{
  const option=document.createElement('option');
  option.value=i;
  option.textContent=`${String(i+1).padStart(2,'0')} · ${slide.dataset.title}`;
  select.append(option);
});
function resize(){
  const scale=Math.min(innerWidth/1600,innerHeight/900);
  deck.style.transform=`scale(${scale})`;
  deck.style.left=`${(innerWidth-1600*scale)/2}px`;
  deck.style.top=`${(innerHeight-900*scale)/2}px`;
}
function show(next,updateHash=true){
  index=Math.max(0,Math.min(slides.length-1,Number.isFinite(next)?Math.trunc(next):0));
  slides.forEach((slide,i)=>{slide.hidden=i!==index;slide.classList.toggle('active',i===index);slide.setAttribute('aria-hidden',String(i!==index));});
  select.value=String(index);
  document.querySelector('#previous').disabled=index===0;
  document.querySelector('#next').disabled=index===slides.length-1;
  document.querySelector('#slide-number').textContent=`${String(index+1).padStart(2,'0')} / ${slides.length}`;
  document.querySelector('#speaker-content').innerHTML=slides[index].querySelector('.notes')?.innerHTML||'';
  document.querySelector('#live-status').textContent=`Slajd ${index+1} z ${slides.length}: ${slides[index].dataset.title}`;
  if(updateHash) history.replaceState(null,'',`#${index+1}`);
}
function toggleNotes(force){const open=force??speaker.hidden;speaker.hidden=!open;notesButton.setAttribute('aria-pressed',String(open));wake();}
async function fullscreen(){
  try {if(document.fullscreenElement) await document.exitFullscreen();else await document.documentElement.requestFullscreen();}
  catch {document.querySelector('#live-status').textContent='Pełny ekran niedostępny w tej przeglądarce.';}
}
function wake(){document.body.classList.remove('idle');clearTimeout(idleTimer);idleTimer=setTimeout(()=>{if(speaker.hidden&&!document.querySelector('#controls').contains(document.activeElement))document.body.classList.add('idle');},4000);}
document.querySelector('#previous').addEventListener('click',()=>show(index-1));
document.querySelector('#next').addEventListener('click',()=>show(index+1));
select.addEventListener('change',()=>show(Number(select.value)));
notesButton.addEventListener('click',()=>toggleNotes());
document.querySelector('#close-notes').addEventListener('click',()=>toggleNotes(false));
document.querySelector('#fullscreen').addEventListener('click',fullscreen);
document.querySelector('#framework-toggle').addEventListener('click',event=>{
  const cloud=document.querySelector('#framework-cloud');cloud.hidden=!cloud.hidden;
  event.currentTarget.setAttribute('aria-expanded',String(!cloud.hidden));
  event.currentTarget.textContent=cloud.hidden?'+ Pokaż pozostałe frameworki':'− Ukryj pozostałe frameworki';
});
window.addEventListener('keydown',event=>{
  if(event.ctrlKey||event.metaKey||event.altKey||['INPUT','TEXTAREA','SELECT'].includes(event.target.tagName)||event.target.isContentEditable)return;
  if(event.key===' '&&['BUTTON','A'].includes(event.target.tagName))return;
  if(['ArrowRight','ArrowDown','PageDown',' '].includes(event.key)){event.preventDefault();show(index+1);}
  if(['ArrowLeft','ArrowUp','PageUp'].includes(event.key)){event.preventDefault();show(index-1);}
  if(event.key==='Home'){event.preventDefault();show(0);}
  if(event.key==='End'){event.preventDefault();show(slides.length-1);}
  if(event.key.toLowerCase()==='n')toggleNotes();
  if(event.key.toLowerCase()==='f')fullscreen();
  if(event.key==='Escape')toggleNotes(false);
  wake();
});
let touchX=null;
deck.addEventListener('touchstart',event=>{touchX=event.changedTouches[0].clientX;},{passive:true});
deck.addEventListener('touchend',event=>{if(touchX!==null){const dx=event.changedTouches[0].clientX-touchX;if(Math.abs(dx)>65)show(index+(dx<0?1:-1));touchX=null;}},{passive:true});
window.addEventListener('resize',resize);
window.addEventListener('hashchange',()=>show(Number(location.hash.slice(1))-1,false));
document.addEventListener('pointermove',wake);
document.addEventListener('focusin',wake);

function applyPresenter(data){
  for(const key of ['name','role'])if(typeof data[key]==='string'&&data[key].trim())document.querySelector(`[data-presenter="${key}"]`).textContent=data[key];
  if(Array.isArray(data.links)&&data.links.length){
    const container=document.querySelector('[data-presenter="links"]');
    const links=data.links.filter(link=>link&&typeof link.label==='string'&&typeof link.url==='string'&&/^(https?:\/\/|mailto:)/i.test(link.url));
    if(links.length){container.replaceChildren(...links.map(link=>{const a=document.createElement('a');a.textContent=link.label;a.href=link.url;a.target='_blank';a.rel='noopener';return a;}));}
  }
  if(typeof data.event==='string'&&data.event.trim())document.querySelector('.cover .eyebrow').textContent=data.event;
}
// Inline config also works when opening index.html directly from the filesystem.
if(window.PRESENTER)applyPresenter(window.PRESENTER);
if(location.protocol!=='file:')fetch('presenter.json').then(response=>{if(!response.ok)throw Error('Missing config');return response.json();}).then(applyPresenter).catch(()=>{});
resize();show(Number(location.hash.slice(1)||1)-1,false);wake();
