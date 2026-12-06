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
function edge(path,label='',x=0,y=0,dashed=false) {
  return `<g><path d="${path}" fill="none" stroke="#d5badf" stroke-width="2" ${dashed?'stroke-dasharray="6 6"':''} marker-end="url(#arrow)"/>${label?`<text x="${x}" y="${y}" fill="#cfb4d9" font-size="17">${escapeText(label)}</text>`:''}</g>`;
}
function svg(title,content) {
  return `<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="${escapeText(title)}" viewBox="0 0 1416 410"><title>${escapeText(title)}</title><defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#d5badf"/></marker></defs>${content}</svg>`;
}
const diagrams = {
  react: svg('Cykl ReAct: model wybiera narzędzie, kod wykonuje akcję, obserwacja wraca do modelu, a gotowa odpowiedź kończy pętlę',
    edge('M240 89 H320')+edge('M720 89 H1020','narzędzie',820,74)+
    edge('M1207 133 V255')+edge('M1020 299 H680 V133','kolejna decyzja',755,284)+
    edge('M400 133 V200 H220 V255','gotowa odpowiedź',225,188)+
    node(20,45,220,'Zadanie','użytkownik podaje cel','user')+
    node(320,45,400,'Reason','Model wybiera kolejny krok.','bielik')+
    node(1020,45,375,'Act','Kod wykonuje narzędzie.','tool')+
    node(1020,255,375,'Observe','Wynik trafia do historii.','python')+
    node(20,255,400,'Odpowiedź','Agent kończy zadanie.','user')),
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
    node(1020,255,365,'Opis Bielika','krótki tekst z podanych faktów','bielik')+
    node(660,255,280,'Gotowy szkic DOCX','szablon + dane + opis','tool')),
  jobs: svg('Oferty pracy: skan i deduplikacja, wymagania, dopasowanie i wymagania twarde, ranking, wybór dowodów i CV lub zakończenie bez CV',
    edge('M280 89 H355')+edge('M655 89 H730')+edge('M1070 89 H1140')+
    edge('M1267 133 V255','jest oferta ≥ 80%',1122,205)+edge('M1140 299 H1065')+edge('M730 299 H655')+
    edge('M1267 133 V165 H520 V255','brak oferty: koniec na rankingu',635,190,true)+
    node(20,45,260,'ScanOffers','źródło + nowe identyfikatory')+
    node(355,45,300,'Wymagania oferty','fixture lub ekstrakcja Bielika','bielik')+
    node(730,45,340,'Dopasowanie','Python + Basal dla trudnych par','basal')+
    node(1140,45,255,'Ranking','twarde warunki + próg')+
    node(1140,255,255,'Najlepsza oferta','wybór kwalifikującej się')+
    node(730,255,335,'Dobór dowodów','Bielik wybiera istniejące ID','bielik')+
    node(355,255,300,'Wynik','ranking + CV lub powody odmowy','tool')),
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
  if(typeof data.event==='string'&&data.event.trim())document.querySelector('.cover .eyebrow span').textContent=data.event;
}
// Inline config also works when opening index.html directly from the filesystem.
if(window.PRESENTER)applyPresenter(window.PRESENTER);
if(location.protocol!=='file:')fetch('presenter.json').then(response=>{if(!response.ok)throw Error('Missing config');return response.json();}).then(applyPresenter).catch(()=>{});
resize();show(Number(location.hash.slice(1)||1)-1,false);wake();
