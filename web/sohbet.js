const $=i=>document.getElementById(i),akis=$('akis'),g=$('g'),b=$('yolla'),mik=$('mik');
// Gizli pencerede veya depolama kapalıyken sohbet yine çalışır, yalnızca hatırlanmaz
const sakla={al(k){try{return localStorage.getItem(k)}catch{return null}},koy(k,v){try{localStorage.setItem(k,v)}catch{}},sil(k){try{localStorage.removeItem(k)}catch{}}};
const yeniOturum=()=>{const o=[...crypto.getRandomValues(new Uint8Array(16))].map(x=>x.toString(16).padStart(2,'0')).join('');sakla.koy('oturum',o);return o};
let oturum=sakla.al('oturum')||yeniOturum(),gecmis=[],mesgul=false;
try{const k=JSON.parse(sakla.al('gecmis'));if(Array.isArray(k))gecmis=k.filter(x=>typeof x.m==='string'&&['bot','ben'].includes(x.k))}catch{}
const SELAM='Merhaba, randevu asistanıyım. Hangi gün, ne yaptırmak istersiniz?\nÖrneğin: "yarın 3 gibi sakal"';

const dibe=()=>akis.scrollTop=akis.scrollHeight;
function balon(metin,kim){const e=document.createElement('div');e.className='m '+kim;e.textContent=metin;akis.append(e);dibe();return e}
function ekle(metin,kim,kaydet=true){if(kaydet){gecmis=[...gecmis,{m:metin,k:kim}].slice(-40);sakla.koy('gecmis',JSON.stringify(gecmis))}return balon(metin,kim)}
const iste=async(ad,ek={})=>{const y=await fetch('/api/'+ad,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({oturum,...ek})});return[y.ok,await y.json()]};
function kilitle(k){mesgul=k;b.disabled=k;for(const x of document.querySelectorAll('#kisayol button'))x.disabled=k}
// Yanıt gecikirse "yazıyor" noktaları çıkar; hızlı yanıtta görünüp kaybolmaz
async function bekle(is){kilitle(true);let n;const s=setTimeout(()=>{n=balon('','bot yaziyor');n.setAttribute('aria-label','Yanıt hazırlanıyor');n.append(...[1,2,3].map(()=>document.createElement('i')));dibe()},350);
  try{return await is()}finally{clearTimeout(s);if(n)n.remove();kilitle(false)}}

// Yanıt ve altındaki düğmeler. Yeni yanıt gelince önceki düğmeler kalkar
function yanit(v){document.querySelectorAll('.d').forEach(x=>x.remove());const metin=v.cevap||v.hata,e=ekle(metin,'bot');dugmeler(e,v.dugmeler);
  if(/^Randevunuz kaydedildi/.test(metin))takvimDugmesi(e)}
function dugmeler(e,satirlar){if(!satirlar||!satirlar.length)return;const k=document.createElement('div');k.className='d';k.setAttribute('role','group');k.setAttribute('aria-label','Seçenekler');
  for(const s of satirlar){const r=document.createElement('div');if(s[0].veri[0]==='s')r.className='saat';for(const x of s){const t=document.createElement('button');t.type='button';t.textContent=x.yazi;t.onclick=()=>dokun(x.veri,e,k);r.append(t)}k.append(r)}
  e.after(k);dibe()}
function takvimDugmesi(e){const k=document.createElement('div'),t=document.createElement('button');k.className='d';t.type='button';t.textContent='Takvimime ekle';t.onclick=takvimeEkle;k.append(t);e.after(k);dibe()}
async function dokun(veri,e,k){if(mesgul)return;const ac=()=>k.querySelectorAll('button').forEach(x=>x.disabled=false);k.querySelectorAll('button').forEach(x=>x.disabled=true);
  try{const[tamam,v]=await bekle(()=>iste('dokun',{veri}));
    if(!tamam){ekle(v.hata,'bot',false);ac()}
    else if(v.secim===null){k.remove();e.textContent=v.cevap;dugmeler(e,v.dugmeler);const t=e.nextElementSibling;if(t&&t.className==='d')t.querySelector('button').focus()}
    else{if(v.secim)ekle(v.secim,'ben');yanit(v)}}
  catch{ekle('Bağlantı kurulamadı. Yeniden deneyin.','bot',false);ac()}}

for(const x of document.querySelectorAll('#kisayol button'))x.onclick=async()=>{if(mesgul)return;ekle(x.textContent,'ben');
  try{const[tamam,v]=await bekle(()=>iste('komut',{ad:x.dataset.komut}));tamam?yanit(v):ekle(v.hata,'bot',false)}catch{ekle('Bağlantı kurulamadı. Yeniden deneyin.','bot',false)}};
$('f').onsubmit=async e=>{e.preventDefault();const mesaj=g.value.trim();if(!mesaj||mesgul)return;
  ekle(mesaj,'ben');g.value='';
  try{const[tamam,v]=await bekle(()=>iste('mesaj',{mesaj}));tamam?yanit(v):ekle(v.hata,'bot',false)}
  catch{ekle('Bağlantı kurulamadı. Mesajınızı yeniden gönderin.','bot',false);if(!g.value)g.value=mesaj}
  g.focus()};

// Sesli mesaj: kayıt yalnızca dükkânın bilgisayarına gider
if(document.body.dataset.ses==='true'&&navigator.mediaDevices&&window.MediaRecorder){mik.hidden=false;let k=null,sayac;
  const bitir=()=>{if(k&&k.state==='recording')k.stop()};
  mik.onclick=async()=>{if(k)return bitir();if(mesgul)return;
    let akim;try{akim=await navigator.mediaDevices.getUserMedia({audio:true})}catch{return ekle('Mikrofona izin verilmedi. Yazarak devam edebilirsiniz.','bot',false)}
    const p=[];k=new MediaRecorder(akim);k.ondataavailable=e=>p.push(e.data);
    k.onstop=async()=>{clearTimeout(sayac);akim.getTracks().forEach(t=>t.stop());const tur=k.mimeType.split(';')[0]||'audio/webm';k=null;
      mik.className='';mik.textContent='Dinliyorum...';mik.disabled=true;
      try{const y=await bekle(()=>fetch('/api/ses',{method:'POST',headers:{'Content-Type':tur,'X-Oturum':oturum},body:new Blob(p,{type:tur})})),v=await y.json();
        if(v.metin)ekle(v.metin,'ben');y.ok?yanit(v):ekle(v.hata,'bot',false)}catch{ekle('Ses gönderilemedi. Yeniden deneyin.','bot',false)}
      mik.textContent='Konuş';mik.disabled=false};
    k.start();mik.className='acik';mik.textContent='Bitir';sayac=setTimeout(bitir,60000)}}

// Takvim dosyası bu cihazda oluşturulur, başka bir yere gönderilmez
const kacir=s=>s.replace(/[\\;,]/g,'\\$&').replace(/\n/g,'\\n'),damgala=t=>t.toISOString().replace(/[-:]|\.\d+/g,''),zaman=s=>damgala(new Date(s+':00+03:00')); // Türkiye saati yıl boyu +3
async function takvimeEkle(){
  let v;try{const[tamam,y]=await iste('randevularim');if(!tamam)return ekle(y.hata,'bot',false);v=y}catch{return ekle('Bağlantı kurulamadı. Yeniden deneyin.','bot',false)}
  const l=v.randevular.filter(r=>r.durum==='aktif');if(!l.length)return ekle('Takvime eklenecek onaylı bir randevunuz yok.','bot',false);
  const damga=damgala(new Date());
  const satir=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Berber randevu//TR',...l.flatMap(r=>['BEGIN:VEVENT',`UID:randevu-${r.id}-${r.baslangic.replace(/\D/g,'')}@berber`,'DTSTAMP:'+damga,'DTSTART:'+zaman(r.baslangic),'DTEND:'+zaman(r.bitis),
    'SUMMARY:'+kacir(`${v.isletme}: ${r.hizmetler}`),'BEGIN:VALARM','ACTION:DISPLAY','DESCRIPTION:Randevu','TRIGGER:-PT1H','END:VALARM','END:VEVENT']),'END:VCALENDAR',''].join('\r\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([satir],{type:'text/calendar'}));a.download='randevu.ics';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000)}

function sor(metin,evet){$('soruMetin').textContent=metin;$('soruEvet').textContent=evet;const d=$('soru');d.returnValue='';d.showModal();
  return new Promise(c=>{$('soruEvet').onclick=()=>d.close('evet');$('soruHayir').onclick=()=>d.close();d.onclose=()=>c(d.returnValue==='evet')})}
const sohbetiTemizle=()=>{gecmis=[];sakla.sil('gecmis');akis.replaceChildren()};
$('menuAc').onclick=()=>$('menu').showModal();$('menuKapat').onclick=()=>$('menu').close();
$('takvimEkle').onclick=()=>{$('menu').close();takvimeEkle()};
$('temizle').onclick=async()=>{$('menu').close();if(await sor('Yazışmalar bu cihazdan silinsin mi? Randevunuz durur.','Temizle')){sohbetiTemizle();balon(SELAM,'bot')}};
$('veriSil').onclick=async()=>{$('menu').close();
  if(!await sor('Adınız, telefonunuz ve konuşmanız dükkânın kayıtlarından silinsin mi? Bu işlem geri alınamaz.','Bilgilerimi sil'))return;
  try{const[tamam,v]=await iste('veri_sil');if(tamam&&v.silindi){sohbetiTemizle();oturum=yeniOturum()}ekle(v.cevap||v.hata,'bot',false)}catch{ekle('Bağlantı kurulamadı. Yeniden deneyin.','bot',false)}};

async function dukkan(){try{const v=await(await fetch('/api/dukkan')).json();$('durum').textContent=v.metin;$('durum').className=v.acik?'acik':''}catch{$('durum').textContent=''}}
if(gecmis.length){for(const x of gecmis)balon(x.m,x.k);const a=balon('Önceki yazışmanız','bot');a.className='ayrac'}else balon(SELAM,'bot');
dukkan();setInterval(()=>document.hidden||dukkan(),60000);if(matchMedia('(pointer:fine)').matches)g.focus();
// Onay, red ve iptal haberleri
setInterval(async()=>{if(document.hidden)return;try{const[tamam,v]=await iste('bildirimler');if(tamam)for(const m of v.mesajlar)ekle(m,'bot')}catch{}},4000);
