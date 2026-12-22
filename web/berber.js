const $=i=>document.getElementById(i),GUN=['Pazartesi','Salı','Çarşamba','Perşembe','Cuma','Cumartesi','Pazar'],KISA=['Pzt','Sal','Çar','Per','Cum','Cmt','Paz'];
const iki=n=>String(n).padStart(2,'0'),iso=t=>`${t.getFullYear()}-${iki(t.getMonth()+1)}-${iki(t.getDate())}`;
const gunden=s=>{const[y,a,g]=s.split('-').map(Number);return new Date(y,a-1,g)},ekleGun=(s,n)=>{const t=gunden(s);t.setDate(t.getDate()+n);return iso(t)},bugunIso=()=>iso(new Date());
const gunYaz=s=>gunden(s.slice(0,10)).toLocaleDateString('tr-TR',{day:'numeric',month:'long',weekday:'long'}),kisaGun=s=>gunden(s.slice(0,10)).toLocaleDateString('tr-TR',{day:'numeric',month:'short'});
const para=n=>n.toLocaleString('tr-TR'),dkya=s=>+s.slice(0,2)*60+ +s.slice(3,5),haftaGunu=s=>(gunden(s).getDay()+6)%7;
const simdi=()=>{const z=new Date();return iso(z)+'T'+z.toTimeString().slice(0,5)};
const yap=(tur,o={},...c)=>{const{aria,veri,...d}=o,e=Object.assign(document.createElement(tur),d);if(aria)e.setAttribute('aria-label',aria);Object.assign(e.dataset,veri||{});e.append(...c.flat().filter(x=>x!=null&&x!==''));return e};
const dugme=(yazi,is,sinif='')=>yap('button',{type:'button',className:sinif,onclick:is},yazi);
const telefon=t=>yap('a',{href:'tel:'+t.replace(/[^+\d]/g,'')},t);
let bolum='bugun',veri=null,izler={},mesajSayaci,ekleTur='kapi',kisiler=[],bilinen=null;

async function iste(ad,govde){
  const y=await fetch('/api/'+ad,govde&&{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(govde)});
  if(y.status===401){location.reload();throw new Error('Oturum kapandı.')}
  const v=await y.json();if(!y.ok)throw new Error(v.hata);return v}
const hataYazi=e=>e instanceof TypeError?'Bağlantı kurulamadı.':e.message;
function soyle(metin,hata){clearTimeout(mesajSayaci);const m=$('mesaj');m.textContent=metin;m.className=hata?'hata':'';m.hidden=!metin;mesajSayaci=setTimeout(()=>m.hidden=true,hata?8000:4500)}
$('mesaj').onclick=()=>$('mesaj').hidden=true;
async function dene(is,tamam){try{const s=await is();if(s&&s.tamam===false){soyle('Bu kayıt az önce değişmiş.',true);return false}if(tamam)soyle(tamam);return true}
  catch(e){soyle(hataYazi(e),true);return false}}
// Ekran yalnızca veri değişince yeniden çizilir; açık menü ve odak bozulmaz
const degisti=(ad,v)=>{const iz=JSON.stringify(v);if(izler[ad]===iz)return false;izler[ad]=iz;return true};
const tek=()=>veri&&veri.berberler.length<2;
function secenekler(s,l){const eski=s.value;s.replaceChildren(...l.map(u=>yap('option',{value:u.id},u.ad)));if(l.some(u=>String(u.id)===eski))s.value=eski}

function sor(metin,evet,{hayir='Vazgeç',tehlike=true}={}){const d=$('soru');$('soruMetin').textContent=metin;$('soruEvet').textContent=evet;$('soruEvet').className=tehlike?'tehlike':'ana';$('soruHayir').textContent=hayir;d.returnValue='';d.showModal();
  return new Promise(c=>{$('soruEvet').onclick=()=>d.close('evet');$('soruHayir').onclick=()=>d.close();d.onclose=()=>c(d.returnValue==='evet')})}
function pencere(baslik,...ic){$('pencereBaslik').textContent=baslik;$('pencereIc').replaceChildren(...ic.flat().filter(x=>x!=null));if(!$('pencere').open)$('pencere').showModal()}
const pencereKapat=()=>$('pencere').close();
for(const d of document.querySelectorAll('dialog'))d.addEventListener('click',e=>{if(e.target===d&&d.id!=='ekle'){const k=d.getBoundingClientRect();if(e.clientY<k.top||e.clientY>k.bottom||e.clientX<k.left||e.clientX>k.right)d.close()}});

// --- randevu kartı ---
function randevuKarti(r,bekler,sonra=()=>{}){
  const d=yap('div',{className:'sira'}),is=(ad,g,t)=>dene(async()=>{const s=await iste('panel/'+ad,g);sonra();await yenile();return s},t),bot=r.kaynak==='bot';
  if(bekler){d.append(dugme('Onayla',()=>is('karar',{id:r.id,onay:true},'Randevu onaylandı. Müşteriye sohbetten yazılacak.'),'ana'),
    dugme('Reddet',()=>is('karar',{id:r.id,onay:false},'İstek reddedildi. Müşteriye sohbetten yazılacak.')))}
  else{
    if(r.baslangic.slice(0,10)<=bugunIso()){
      if(r.durum==='aktif')d.append(dugme('Geldi',()=>is('durum',{id:r.id,durum:'tamam'})),dugme('Gelmedi',()=>is('durum',{id:r.id,durum:'gelmedi'})));
      else d.append(dugme('İşareti geri al',()=>is('durum',{id:r.id,durum:'aktif'})))}
    if(r.durum==='aktif'){
      if(r.bitis>simdi())d.append(dugme('Taşı',()=>tasi(r)));
      d.append(dugme('İptal et',async()=>await sor(`${r.ad}, ${gunYaz(r.baslangic)} ${r.baslangic.slice(11)} randevusu iptal edilsin mi?`,'İptal et')&&is('iptal',{id:r.id},bot?'İptal edildi. Müşteriye sohbetten yazılacak.':'İptal edildi. Bu müşteriye sizin haber vermeniz gerekiyor.'),'tehlike'))}}
  const et=(yazi,sinif='')=>yazi&&yap('span',{className:'etiket '+sinif},yazi);
  return yap('div',{className:'kart '+(bekler?'bekler':r.durum)},
    yap('div',{className:'ust'},yap('b',{className:'kim'},`${bekler?gunYaz(r.baslangic)+' ':''}${r.baslangic.slice(11)}-${r.bitis.slice(11)} ${r.ad}`),yap('span',{className:'tutar'},para(r.fiyat)+' TL')),
    yap('div',{className:'soluk'},[r.hizmetler,tek()?'':r.berber_adi].filter(Boolean).join(', '),r.telefon?[', ',telefon(r.telefon)]:''),
    et({tamam:'Geldi',gelmedi:'Gelmedi'}[r.durum],r.durum==='gelmedi'?'kotu':''),et(r.kaynak==='kapi'?'Kapıdan':''),et(r.gecikme?`Yaklaşık ${r.gecikme} dk gecikmeli`:'','dikkat'),
    et(r.gelmedi-(r.durum==='gelmedi')>0?`Daha önce ${r.gelmedi-(r.durum==='gelmedi')} kez gelmedi`:'','dikkat'),
    bekler&&r.eski?yap('div',{className:'not'},`Değişiklik isteği. Şu anki randevusu: ${gunYaz(r.eski_baslangic)} ${r.eski_baslangic.slice(11)}`):null,
    r.notu?yap('div',{className:'not'},r.notu):null,d.childNodes.length?d:null)}
const listele=(kap,l,bos,bekler)=>kap.replaceChildren(...(l.length?l.map(r=>randevuKarti(r,bekler)):[yap('p',{className:'soluk'},bos)]));
function tasi(r){
  const g=yap('input',{type:'date',value:r.baslangic.slice(0,10),min:bugunIso(),required:true}),s=yap('input',{type:'time',value:r.baslangic.slice(11),step:300,required:true}),h=yap('div',{className:'hata'});h.setAttribute('role','alert');
  pencere(`${r.ad} randevusunu taşı`,yap('form',{onsubmit:async e=>{e.preventDefault();h.textContent='';
    try{const y=await iste('panel/tasi',{id:r.id,tarih:g.value,saat:s.value});if(!y.tamam)throw new Error('Bu randevu az önce değişmiş.');pencereKapat();soyle(r.kaynak==='bot'?'Taşındı. Müşteriye sohbetten yazılacak.':'Taşındı. Bu müşteriye sizin haber vermeniz gerekiyor.');await yenile()}catch(x){h.textContent=hataYazi(x)}}},
    yap('div',{className:'soluk'},`${r.hizmetler}, şu an ${gunYaz(r.baslangic)} ${r.baslangic.slice(11)}`),yap('div',{className:'ikili'},yap('label',{},'Gün',g),yap('label',{},'Saat',s)),h,
    yap('div',{className:'sira'},yap('button',{className:'ana'},'Taşı'),dugme('Vazgeç',pencereKapat))))}

// --- bugün ---
function istekSay(v){const n=v.bekleyen.length,idler=v.bekleyen.map(r=>r.id);$('rozet').hidden=!n;$('rozet').textContent=n;$('rozet').setAttribute('aria-label',n+' istek onay bekliyor');
  document.title=(n?`(${n}) `:'')+'Berber ekranı';
  if(bilinen){const yeni=v.bekleyen.filter(r=>!bilinen.has(r.id));if(yeni.length)soyle(yeni.length===1?`Yeni istek: ${yeni[0].ad}, ${gunYaz(yeni[0].baslangic)} ${yeni[0].baslangic.slice(11)}`:`${yeni.length} yeni istek var`)}
  bilinen=new Set(idler)}
async function ozetAl(){const t=bugunIso(),v=await iste('panel/ozet?tarih='+t);veri=v;istekSay(v);
  secenekler($('ekleBerber'),v.berberler);secenekler($('berber'),v.berberler);$('ekleBerberSatir').hidden=$('berber').hidden=tek();return[t,v]}
async function bugunYenile(){
  const[t,v]=await ozetAl();if(!degisti('bugun',[t,v,simdi()]))return;
  const an=simdi(),kalan=v.randevular.filter(r=>r.durum==='aktif'&&r.bitis>an),sonraki=kalan.find(r=>r.baslangic>an);
  $('bugunBaslik').textContent='Bugün, '+gunYaz(t);$('toplam').textContent=para(v.toplam);$('sayi').textContent=v.randevular.length;$('kalan').textContent=kalan.length;
  const dk=sonraki&&dkya(sonraki.baslangic.slice(11))-dkya(an.slice(11));
  $('siradaki').replaceChildren(...(sonraki?[yap('div',{className:'kart'},yap('div',{className:'soluk'},'Sıradaki müşteri, '+(dk<60?`${dk} dakika sonra`:`${Math.floor(dk/60)} saat${dk%60?` ${dk%60} dakika`:''} sonra`)),yap('div',{className:'buyuk'},`${sonraki.baslangic.slice(11)} ${sonraki.ad}`),yap('div',{},sonraki.hizmetler))]:[]));
  // Dakika değişince de çizilir; o sırada bir düğmede olan klavye odağı yerinde kalsın
  if(degisti('bugunListe',[t,v,kalan.length])){
    $('bekleyenAlan').hidden=!v.bekleyen.length;listele($('bekleyen'),v.bekleyen,'',true);listele($('liste'),v.randevular,'Bugün randevu yok.');
    $('beklemeAlan').hidden=!v.bekleme.length;
    $('bekleme').replaceChildren(...v.bekleme.map(w=>yap('div',{className:'kart'},yap('b',{},`${gunYaz(w.gun)} ${w.en_erken==='00:00'&&w.en_gec==='23:59'?'':w.en_erken+'-'+w.en_gec+' '}${w.ad}`),
      yap('div',{className:'soluk'},[w.hizmetler,w.berber_adi,w.telefon,w.durum==='teklif'?`${w.teklif_bas.slice(11)} teklif edildi, yanıt bekleniyor`:'sırada'].filter(Boolean).join(', ')))))}
  if(degisti('hizmetSec',v.hizmetler)){const secili=new Set([...$('ekleHizmet').querySelectorAll(':checked')].map(x=>x.value));
    $('ekleHizmet').replaceChildren(...v.hizmetler.map(h=>yap('label',{},yap('input',{type:'checkbox',value:h.id,checked:secili.has(String(h.id))}),`${h.ad} (${para(h.fiyat)} TL)`)))}}

function gecikme(){
  const u=yap('select',{},...veri.berberler.map(b=>yap('option',{value:b.id},b.ad))),plan=yap('div'),sec=yap('div',{className:'secim'});let sira=0;
  const goster=async(dk,b)=>{const ben=++sira;for(const x of sec.children)x.setAttribute('aria-pressed',x===b);
    try{const p=(await iste(`panel/gecikme_plani?berber=${u.value}&dk=${dk}`)).plan;if(ben!==sira)return;const n=p.filter(r=>r.haber).length;
      plan.replaceChildren(p.length?yap('div',{className:'liste'},...p.map(r=>yap('div',{},yap('span',{},`${r.saat} ${r.ad}`),yap('span',{className:'soluk'},(r.kayma?`yaklaşık ${r.yeni_saat}`:'saatinde')+(r.botsuz?', bota yazmamış':''))))):yap('p',{},dk?'Bu gecikme kalan randevuları etkilemiyor.':'Haber verilmiş bir gecikme yok.'),
        ...(p.length?[yap('div',{className:'sira'},dugme(n?`${n} müşteriye haber ver`:'Gecikmeyi kaydet',e=>uygula(dk,e.currentTarget),'ana'),dugme('Vazgeç',pencereKapat))]:[]))}
    catch(e){if(ben===sira)plan.replaceChildren(yap('p',{className:'hata'},hataYazi(e)))}};
  const uygula=async(dk,b)=>{b.disabled=true;try{const s=await iste('panel/gecikme',{berber:+u.value,dk});await yenile();
      if(!s.botsuz.length){pencereKapat();return soyle(s.haber?`${s.haber} müşteriye haber gidiyor.`:'Kaydedildi.')}
      pencere('Haber gidiyor',yap('p',{},`${s.haber} müşteriye sohbetten yazılıyor. Bunlar bota yazmamış, sizin aramanız gerekiyor:`),yap('div',{className:'liste'},...s.botsuz.map(r=>yap('div',{},yap('span',{},`${r.ad}, yaklaşık ${r.yeni_saat}`),r.telefon?telefon(r.telefon):yap('span',{className:'soluk'},'telefonu yok')))),yap('div',{className:'sira'},dugme('Tamam',pencereKapat,'ana')))}
    catch(e){b.disabled=false;soyle(hataYazi(e),true)}};
  for(const dk of[10,15,20,30,45,60])sec.append(dugme(dk+' dk',e=>goster(dk,e.currentTarget)));sec.append(dugme('Yetiştim',e=>goster(0,e.currentTarget)));
  u.onchange=()=>{const b=sec.querySelector('[aria-pressed=true]');if(b)b.click()};
  pencere('Ne kadar gecikiyorsunuz?',tek()?null:yap('div',{style:'margin-bottom:10px'},u),sec,plan)}
$('gecikAc').onclick=()=>veri&&gecikme();

async function ekleAc(tur,{tarih=bugunIso(),saat='',berber}={}){
  ekleTur=tur;const kapi=tur==='kapi';$('ekleForm').reset();$('ekleHata').textContent='';$('ekleZaman').hidden=kapi;
  $('ekleBaslik').textContent=kapi?'Kapıdan gelen müşteri, şimdi':'Yeni randevu';$('ekleAdYazi').textContent=kapi?'Ad (isteğe bağlı)':'Ad';
  $('ekleAd').required=!kapi;$('ekleSaat').required=$('ekleTarih').required=!kapi;$('ekleTarih').value=tarih;$('ekleSaat').value=saat;if(berber)$('ekleBerber').value=berber;$('ekle').showModal();
  await dene(async()=>{kisiler=(await iste('panel/musteriler')).musteriler;$('adlar').replaceChildren(...kisiler.map(m=>yap('option',{value:m.telefon?`${m.ad} (${m.telefon})`:m.ad})))})}
$('kapiAc').onclick=()=>ekleAc('kapi');$('elleAc').onclick=()=>ekleAc('esnaf');$('ekleKapat').onclick=()=>$('ekle').close();
$('ekleForm').onsubmit=async e=>{e.preventDefault();$('ekleHata').textContent='';
  const hizmetler=[...$('ekleHizmet').querySelectorAll(':checked')].map(x=>+x.value);if(!hizmetler.length)return $('ekleHata').textContent='En az bir hizmet seçin.';
  // Yalnızca telefonuyla birlikte listeden seçilen kişi kayıtlı müşteriye bağlanır; aynı adlılar karışmaz
  const ad=$('ekleAd').value.trim(),kisi=kisiler.find(m=>m.telefon&&`${m.ad} (${m.telefon})`===ad),b=e.submitter;if(b)b.disabled=true;
  try{await iste('panel/randevu',{kaynak:ekleTur,berber:+$('ekleBerber').value,hizmetler,tarih:$('ekleTarih').value,saat:$('ekleSaat').value,ad:kisi?kisi.ad:ad,telefon:$('ekleTel').value,musteri:kisi?kisi.id:null});
    $('ekle').close();soyle('Randevu eklendi.');await yenile()}catch(x){$('ekle').open?$('ekleHata').textContent=hataYazi(x):soyle(hataYazi(x),true)}
  if(b)b.disabled=false};

// --- takvim ---
const OLCEK=1.6; // bir dakikanın yüksekliği (piksel): yarım saat parmakla rahat dokunulacak kadar
async function takvimYenile(){
  if(!veri||!$('ekleHizmet').children.length)await bugunYenile();
  const t=$('tarih').value,u=$('berber').value;if(!t||!u)return;const pzt=ekleGun(t,-haftaGunu(t));
  const[v,o,s]=await Promise.all([iste(`panel/gun?tarih=${t}&berber=${u}`),iste('panel/ozet?tarih='+t),iste(`panel/gunler?ilk=${pzt}&adet=7&berber=${u}`)]);
  if(t!==$('tarih').value||u!==$('berber').value)return;istekSay(o);if(!degisti('takvim',[t,u,v,o,s,simdi()]))return;
  $('serit').replaceChildren(...s.gunler.map((g,i)=>{const b=yap('button',{type:'button',className:(g.acik?'':'kapali')+(g.tarih===bugunIso()?' bugun':''),aria:`${gunYaz(g.tarih)}, ${g.acik?g.sayi+' randevu':'kapalı'}`,onclick:()=>gunSec(g.tarih)},yap('small',{},KISA[i]),yap('b',{},String(+g.tarih.slice(8))),yap('small',{},g.sayi?String(g.sayi):g.acik?'boş':'kapalı'));b.setAttribute('aria-pressed',g.tarih===t);return b}));
  const bu=r=>r.berber===+u,rand=[...o.randevular.filter(bu),...o.bekleyen.filter(r=>r.baslangic.startsWith(t)&&bu(r))],top=rand.filter(r=>r.durum==='aktif'||r.durum==='tamam').reduce((x,r)=>x+r.fiyat,0);
  $('gunBaslik').textContent=gunYaz(t)+(v.izin?`: ${v.izin}`:v.acik?'':': kapalı')+(rand.length?`, ${rand.length} randevu, ${para(top)} TL`:'');
  const bitDk=r=>r.bitis.slice(0,10)>t?1440:dkya(r.bitis.slice(11)),bas=Math.min(v.acik?dkya(v.acilis):1440,...rand.map(r=>Math.floor(dkya(r.baslangic.slice(11))/30)*30)),son=Math.max(v.acik?dkya(v.kapanis):0,...rand.map(bitDk));
  const c=$('cizelge');$('kapat').disabled=$('ac').disabled=!v.acik;
  if(bas>=son){c.style.height='';c.replaceChildren(yap('div',{className:'bosluk soluk'},'Bu gün kapalı.'))}
  else{c.style.height=(son-bas)*OLCEK+14+'px';const yer=dk=>(dk-bas)*OLCEK+7+'px',an=simdi();
    c.replaceChildren(...v.kutular.map(k=>{const gecti=t+'T'+k.saat<an,dk=dkya(k.saat),dolu=k.durum==='dolu',e=yap('div',{className:'satir'},yap('time',{},k.saat));e.style.top=yer(dk);e.style.height=Math.min(30,son-dk)*OLCEK+'px';
        if(!k.ad)e.append(yap('button',{type:'button',className:k.durum+(gecti?' gecti':''),disabled:gecti,veri:{saat:k.saat,durum:k.durum},aria:`${k.saat} ${dolu?'kapalı':k.durum==='mola'?'mola':'boş'}`,onclick:()=>saatSec(k.saat,k.durum)},dolu?'Kapattınız':k.durum==='mola'?'Mola':gecti?'':'Boş'));return e}),
      ...rand.map(r=>{const b1=dkya(r.baslangic.slice(11)),b=yap('button',{type:'button',className:'blok '+r.durum,onclick:()=>pencere('Randevu',randevuKarti(r,r.durum==='bekliyor',pencereKapat),yap('div',{className:'sira'},dugme('Kapat',pencereKapat)))},yap('b',{},`${r.baslangic.slice(11)} ${r.ad}`),`  ${r.hizmetler}${r.durum==='bekliyor'?', onay bekliyor':''}`);b.style.top=yer(b1);b.style.height=Math.max((bitDk(r)-b1)*OLCEK-2,22)+'px';return b}),
      ...(t===an.slice(0,10)&&dkya(an.slice(11))>=bas&&dkya(an.slice(11))<=son?[yap('div',{className:'an',style:'top:'+yer(dkya(an.slice(11)))})]:[]))}}
const isaretle=(saatler,dolu)=>saatler.length?dene(async()=>{await iste('panel/saat',{tarih:$('tarih').value,berber:+$('berber').value,saatler,dolu});await yenile()},dolu?'Kapatıldı. Bot bu saati önermez.':'Açıldı.'):soyle(dolu?'Kapatılacak boş saat yok.':'Kapattığınız bir saat yok.');
function saatSec(saat,durum){const y={tarih:$('tarih').value,saat,berber:$('berber').value},is=(yazi,f,s)=>dugme(yazi,()=>{pencereKapat();f()},s);
  pencere(`${gunYaz(y.tarih)} ${saat}`,yap('div',{className:'sira'},is('Randevu ekle',()=>ekleAc('esnaf',y),durum==='dolu'?'':'ana'),durum==='dolu'?is('Bu saati aç',()=>isaretle([saat],false),'ana'):durum==='bos'?is('Bu saati kapat',()=>isaretle([saat],true)):null,dugme('Vazgeç',pencereKapat)))}
const kutular=d=>[...$('cizelge').querySelectorAll(`.satir button[data-durum=${d}]:not(:disabled)`)].map(b=>b.dataset.saat);
$('kapat').onclick=async()=>{const l=kutular('bos');if(!l.length||await sor(`${gunYaz($('tarih').value)} için boş olan ${l.length} yarım saat kapatılsın mı? Alınmış randevular durur.`,'Kapat',{tehlike:false}))isaretle(l,true)};$('ac').onclick=()=>isaretle(kutular('dolu'),false);
const gunSec=t=>{$('tarih').value=t;dene(yenile)};$('onceki').onclick=()=>gunSec(ekleGun($('tarih').value||bugunIso(),-7));$('sonraki').onclick=()=>gunSec(ekleGun($('tarih').value||bugunIso(),7));$('bugune').onclick=()=>gunSec(bugunIso());
$('tarih').onchange=$('berber').onchange=()=>dene(yenile);$('tarih').value=bugunIso();

// --- müşteriler ---
const engelle=async(oturum,ad)=>await sor(`${ad||'Bu kişi'} engellensin mi? Yazdığı mesajlar yanıtlanmaz ve bekleme listesinden çıkar. Varsa randevusu durur, onu ayrıca iptal edebilirsiniz.`,'Engelle')&&dene(async()=>{await iste('panel/engel',{oturum,ad,engel:true});await musteriYenile()},'Kişi engellendi.');
const engelKaldir=oturum=>dene(async()=>{await iste('panel/engel',{oturum,engel:false});await musteriYenile()},'Engel kaldırıldı.');
function engelCiz(v){
  const bol=(baslik,not,liste,sag)=>liste&&liste.length?[yap('h2',{},baslik),yap('p',{className:'soluk'},not),...liste.map(x=>yap('div',{className:'kart ust',style:'align-items:center'},yap('div',{},yap('b',{},x.ad||'Adı bilinmiyor'),yap('div',{className:'soluk'},x.sayi?`${x.sayi} mesajı yanıtsız kaldı`:`${gunYaz(x.zaman)} engellendi`)),sag(x)))]:[];
  $('engelBolum').replaceChildren(...bol('Mesaj sınırını aşanlar','Son bir günde çok fazla yazanlar. Sınır kendiliğinden kalkar; rahatsız edeni engelleyebilirsiniz.',v.asanlar,x=>dugme('Engelle',()=>engelle(x.oturum,x.ad))),
    ...bol('Engellenenler','Web sohbetinden yazan biri tarayıcı verisini silerse yeniden yazabilir.',v.engelliler,x=>dugme('Engeli kaldır',()=>engelKaldir(x.oturum))))}
async function musteriYenile(){
  const ara=$('ara').value,v=await iste('panel/musteriler?ara='+encodeURIComponent(ara));if(ara!==$('ara').value||!degisti('musteri',[ara,v]))return;engelCiz(v);
  $('musteriler').replaceChildren(...(v.musteriler.length?v.musteriler.map(m=>{const son=m.son&&(m.son>simdi()?'Sıradaki randevusu ':'Son randevusu ')+kisaGun(m.son);
    return yap('div',{className:'kart'},yap('div',{className:'ust'},yap('b',{},m.ad),yap('span',{className:'tutar'},para(m.harcama)+' TL')),
      yap('div',{className:'soluk'},[m.randevu+' randevu',son].filter(Boolean).join(', '),m.telefon?[', ',telefon(m.telefon)]:''),
      m.engelli?yap('span',{className:'etiket kotu'},'Engelli'):null,m.gelmedi?yap('span',{className:'etiket dikkat'},m.gelmedi+' kez gelmedi'):null,m.notu?yap('div',{className:'not'},m.notu):null,
      yap('div',{className:'sira'},dugme('Aç',()=>dene(()=>musteriAc(m)))))}):[yap('p',{className:'soluk'},ara?'Eşleşen müşteri yok.':'Henüz müşteri yok. Randevu alanlar buraya eklenir.')]))}
async function musteriAc(m){
  const g=(await iste('panel/gecmis?id='+m.id)).gecmis,a=yap('input',{value:m.ad,required:true,maxLength:40}),t=yap('input',{type:'tel',value:m.telefon||''}),n=yap('textarea',{value:m.notu||'',maxLength:500,rows:3}),h=yap('div',{className:'hata'});
  pencere(m.ad,yap('form',{onsubmit:async e=>{e.preventDefault();h.textContent='';try{if(a.value.trim()!==m.ad||t.value.trim()!==(m.telefon||'')){const s=await iste('panel/musteri_duzelt',{id:m.id,ad:a.value,telefon:t.value});if(!s.tamam)throw new Error('Müşteri bulunamadı.')}
      await iste('panel/musteri',{id:m.id,notu:n.value});pencereKapat();soyle('Kaydedildi.');await musteriYenile()}catch(x){h.textContent=hataYazi(x)}}},
      yap('div',{className:'ikili'},yap('label',{},'Ad',a),yap('label',{},'Telefon',t)),yap('label',{},'Not (yalnızca siz görürsünüz)',n),h,yap('div',{className:'sira'},yap('button',{className:'ana'},'Kaydet'),dugme('Kapat',pencereKapat))),
    yap('h2',{style:'margin-top:20px'},'Geçmiş'),yap('div',{className:'liste'},...(g.length?g.map(r=>yap('div',{},yap('span',{},`${gunden(r.baslangic.slice(0,10)).toLocaleDateString('tr-TR',{day:'numeric',month:'short',year:'numeric'})} ${r.baslangic.slice(11)}, ${r.hizmetler}`),yap('span',{className:'soluk'},({aktif:'onaylı',bekliyor:'onay bekliyor',tamam:'geldi',gelmedi:'gelmedi',iptal:'iptal',reddedildi:'reddedildi'})[r.durum]))):['Randevu yok.'])),
    yap('div',{className:'sira'},m.oturum?(m.engelli?dugme('Engeli kaldır',()=>{pencereKapat();engelKaldir(m.oturum)}):dugme('Engelle',()=>{pencereKapat();engelle(m.oturum,m.ad)})):null,
      dugme('Müşteriyi sil',async()=>{pencereKapat();if(await sor(`${m.ad} silinsin mi? Adı, telefonu, notu ve konuşması silinir, geri alınamaz. Geçmiş randevular adsız kalır.`,'Sil'))dene(async()=>{const s=await iste('panel/musteri_sil',{id:m.id});await musteriYenile();return s},'Müşterinin bilgileri silindi. Günlük yedeklerden en geç 14 gün içinde kalkar.')},'tehlike')))}
let araSayac;$('ara').oninput=()=>{clearTimeout(araSayac);araSayac=setTimeout(()=>dene(musteriYenile),250)};

// --- rapor ---
const ayBasi=(s,n=0)=>{const t=gunden(s);return iso(new Date(t.getFullYear(),t.getMonth()+n,1))},gunFark=(a,b)=>Math.round((gunden(b)-gunden(a))/864e5);
// [ad, ilk gün, son gün, karşılaştırılan ilk gün, son gün, karşılaştırma adı]
const DONEM={hafta:b=>{const p=ekleGun(b,-haftaGunu(b));return['Bu hafta',p,b,ekleGun(p,-7),ekleGun(b,-7),'geçen haftanın aynı günlerine göre']},
  ay:b=>{const p=ayBasi(b),o=ayBasi(b,-1),s=ekleGun(o,gunFark(p,b));return['Bu ay',p,b,o,s<p?s:ekleGun(p,-1),'geçen ayın aynı günlerine göre']},
  gecen:b=>{const p=ayBasi(b,-1);return['Geçen ay',p,ekleGun(ayBasi(b),-1),ayBasi(b,-2),ekleGun(p,-1),'önceki aya göre']},
  uc:b=>['Son 90 gün',ekleGun(b,-89),b,ekleGun(b,-179),ekleGun(b,-90),'önceki 90 güne göre']};
let donem='ay';
for(const[k,f]of Object.entries(DONEM))$('donemler').append(dugme(f(bugunIso())[0],()=>{donem=k;dene(raporYenile)}));
function ipucu(e,deger,ad){const i=$('ipucu'),goster=()=>{i.replaceChildren(yap('b',{},deger),ad);i.hidden=false;const k=e.getBoundingClientRect(),g=i.getBoundingClientRect();i.style.left=Math.max(6,Math.min(innerWidth-g.width-6,k.left+k.width/2-g.width/2))+'px';i.style.top=Math.max(6,k.bottom-(e.dataset.boy?+e.dataset.boy:k.height)-g.height-8)+'px'},sakla=()=>i.hidden=true;
  e.addEventListener('pointerenter',goster);e.addEventListener('pointerleave',sakla);e.addEventListener('focus',goster);e.addEventListener('blur',sakla)}
function cubukGrafik(l){ // l: [{ad, kisa, ciro, sayi}]
  const enb=Math.max(...l.map(x=>x.ciro),1),kaba=10**Math.floor(Math.log10(enb/3)),adim=[1,2,2.5,5,10].map(x=>x*kaba).find(x=>x*4>=enb)||10*kaba,ust=Math.ceil(enb/adim)*adim,seyrek=Math.ceil(l.length/8);
  const c=yap('div',{className:'cubuklar'}),s=yap('div',{className:'sutunlar'});
  for(let y=0;y<=ust+1e-6;y+=adim){const z=yap('div',{className:'cizgi'},yap('span',{},ust>=10000?para(y/1000)+(y?' B':''):para(y)));z.style.bottom=100*y/ust+'%';c.append(z)}
  for(const x of l){const i=yap('i'),e=yap('div',{className:'sutun',tabIndex:0,aria:`${x.ad}: ${para(x.ciro)} TL, ${x.sayi} randevu`},i);e.setAttribute('role','img');i.style.height=100*x.ciro/ust+'%';e.dataset.boy=180*x.ciro/ust;ipucu(e,para(x.ciro)+' TL',`${x.ad}, ${x.sayi} randevu`);s.append(e)}
  c.append(s);return[c,yap('div',{className:'eksen'},...l.map((x,i)=>yap('span',{},i%seyrek===0?x.kisa:'')))]}
const tablo=(basliklar,satirlar)=>yap('details',{},yap('summary',{},'Tablo olarak göster'),yap('table',{className:'tablo'},yap('thead',{},yap('tr',{},...basliklar.map(b=>yap('th',{scope:'col'},b)))),yap('tbody',{},...satirlar.map(s=>yap('tr',{},...s.map(h=>yap('td',{},String(h))))))));
const yatay=(l,yazi)=>{const enb=Math.max(...l.map(x=>x.deger),1);return yap('div',{className:'yatay'},...l.flatMap(x=>{const i=yap('i');i.style.width=`calc((100% - 78px) * ${x.deger/enb})`;return[yap('span',{},x.ad),yap('div',{},i,yazi(x))]}))};
async function raporYenile(){
  const[ad,ilk,son,oi,os,kiyas]=DONEM[donem](bugunIso()),bu=donem;[...$('donemler').children].forEach((b,i)=>b.setAttribute('aria-pressed',Object.keys(DONEM)[i]===donem));
  $('raporIc').className='bekler';let v,o;try{[v,o]=await Promise.all([iste(`panel/rapor?ilk=${ilk}&son=${son}`),iste(`panel/rapor?ilk=${oi}&son=${os}`)])}finally{if(bu===donem)$('raporIc').className=''}
  if(bu!==donem)return;$('donemYazi').textContent=`${gunYaz(ilk)} - ${gunYaz(son)}`;if(!degisti('rapor',[ilk,son,v,o]))return;
  const fark=(y,e)=>e?`${y>=e?'+':'−'}%${Math.abs(Math.round(100*(y-e)/e))} ${kiyas}`:'',kutucuk=(b,d,a)=>yap('div',{className:'kutucuk'},yap('span',{},b),yap('b',{},d),a?yap('small',{},a):null);
  const kutu=yap('div',{className:'kutucuklar',style:'grid-template-columns:repeat(auto-fit,minmax(max(150px,30%),1fr))'},kutucuk('Kazanç',para(v.ciro)+' TL',fark(v.ciro,o.ciro)),kutucuk('Randevu',para(v.sayi),fark(v.sayi,o.sayi)),kutucuk('Doluluk',v.doluluk==null?'-':'%'+v.doluluk,'çalışma saatlerinin dolu kısmı'),
    kutucuk('Gelmeyen',para(v.gelmeyen),v.gelmeyen?`${para(v.gelmeyen_tutar)} TL kayıp`:''),kutucuk('İptal',para(v.iptal_musteri+v.iptal_esnaf),v.iptal_musteri+v.iptal_esnaf?`${v.iptal_musteri} müşteri, ${v.iptal_esnaf} dükkân`:''),kutucuk('Yeni müşteri',para(v.yeni_musteri),`${para(v.eski_musteri)} kişi yeniden geldi`));
  if(!v.sayi&&!v.gelmeyen){$('raporIc').replaceChildren(kutu,yap('p',{className:'soluk'},'Bu dönemde randevu yok. Randevular geldikçe grafikler burada görünür.'));return}
  const haftalik=v.gunluk.length>45,seri=[];
  for(const g of v.gunluk){const p=haftalik?ekleGun(g.tarih,-haftaGunu(g.tarih)):g.tarih;let s=seri.at(-1);if(!s||s.p!==p)seri.push(s={p,ad:haftalik?kisaGun(p)+' haftası':gunYaz(p),kisa:kisaGun(p),ciro:0,sayi:0});s.ciro+=g.ciro;s.sayi+=g.sayi}
  const kazanc=yap('div',{className:'kart grafik'},yap('h3',{},(haftalik?'Haftalık':'Günlük')+' kazanç'),yap('div',{className:'soluk'},seri.some(x=>x.ciro>=7500)?'TL (B: bin)':'TL'),...cubukGrafik(seri),tablo([haftalik?'Hafta':'Gün','Randevu','Kazanç (TL)'],seri.map(x=>[x.ad,x.sayi,para(x.ciro)])));
  const sa=v.saatler,s1=Math.min(...sa.map(x=>x.saat)),s2=Math.max(...sa.map(x=>x.saat)),enb=Math.max(...sa.map(x=>x.sayi),1),saatler=sa.length?Array.from({length:s2-s1+1},(_,i)=>s1+i):[],gunler=[...new Set([...[0,1,2,3,4,5],...sa.map(x=>x.gun)])].sort();
  const isi=yap('div',{className:'kart grafik'},yap('h3',{},'Yoğun saatler'),yap('div',{className:'soluk'},'Gün ve saate göre randevu sayısı. Koyu olan daha yoğun.'),yap('div',{className:'kaydir'},yap('table',{className:'isi'},yap('thead',{},yap('tr',{},yap('th',{}),...saatler.map(s=>yap('th',{scope:'col'},iki(s))))),
    yap('tbody',{},...gunler.map(g=>yap('tr',{},yap('th',{scope:'row'},KISA[g]),...saatler.map(s=>{const n=(sa.find(x=>x.gun===g&&x.saat===s)||{sayi:0}).sayi,h=yap('td',{},n?String(n):'');if(n){const oran=n/enb;h.style.background=`color-mix(in srgb, var(--grafik) ${Math.round(18+82*oran)}%, var(--yuzey2))`;if(oran>.8)h.className='koyu'}ipucu(h,n+' randevu',`${GUN[g]} ${iki(s)}:00`);return h})))))));
  const yan=yap('div',{className:'yan'},yap('div',{className:'kart'},yap('h3',{},'Hizmetler'),yatay(v.hizmetler.map(h=>({ad:h.ad,deger:h.sayi})),x=>String(x.deger))));
  if(v.berberler.length>1)yan.append(yap('div',{className:'kart'},yap('h3',{},'Berberlere göre kazanç'),yatay(v.berberler.map(b=>({ad:b.ad,deger:b.ciro})),x=>para(x.deger)+' TL')));
  $('raporIc').replaceChildren(kutu,kazanc,sa.length?isi:'',yan,yap('div',{className:'sira'},yap('a',{className:'dugme',href:`/api/panel/disa_aktar?ilk=${ilk}&son=${son}`,download:''},'Excel için indir')),yap('p',{className:'soluk'},'Kazanç, onaylı ve gelmiş randevuların fiyat toplamıdır. İndirilen tabloda müşteri adları ve telefonları da bulunur.'))}

// --- ayarlar ---
const kutu=(ad,acik)=>{const i=yap('input',{type:'checkbox',checked:!!acik});return[i,yap('label',{className:'onay'},i,ad)]};
const alan=(ad,o)=>{const i=yap('input',o);return[i,yap('label',{},yap('span',{},ad),i)]};
const dkSoz=n=>n?n%60?n+' dakika kalana kadar':n/60+' saat kalana kadar':'Randevu saatine kadar';
function secimDoldur(s,degerler,deger,yazi){s.replaceChildren(...[...new Set([...degerler,deger])].sort((a,b)=>a-b).map(n=>yap('option',{value:n},yazi(n))));s.value=deger}
let ayarVeri;
// Önce gelecek randevu sayısı sorulur; berber bu sayıyı görüp onaylamadan silinmez
async function berberSil(u){await dene(async()=>{
  let s=await iste('panel/berber_sil',{id:u.id});
  while(!s.silindi){const n=s.gelecek;
    if(!await sor(n?`${u.ad} silinsin mi? Gelecek ${n} randevusu iptal edilecek. Sohbetten yazan müşterilere haber gidecek, diğerlerine sizin haber vermeniz gerekiyor.`:`${u.ad} silinsin mi?`,n?'Sil ve iptal et':'Sil'))return;
    s=await iste('panel/berber_sil',{id:u.id,gelecek:n})}
  izler={};await ayarYenile();await ozetAl();soyle(u.ad+' silindi.')})}
async function ayarYenile(){
  const v=ayarVeri=await iste('panel/ayarlar'),k=v.kurallar,acik=v.berberler.filter(u=>u.aktif);$('onceSor').checked=v.once_sor;$('dAd').value=v.isletme;$('dIletisim').value=v.iletisim;bilgiCiz(v.bilgiler);$('ekBilgi').value=v.ek_bilgi;
  secimDoldur($('kIptal'),[0,30,60,120,180,360,720,1440],k.iptal_siniri,dkSoz);secimDoldur($('kGelmeyen'),[0,1,2,3,5],k.gelmeyen_siniri,n=>n?`${n} kez gelmeyenin randevusu önce bana sorulsun`:'Ayrı bir kural uygulanmasın');
  $('kUfuk').value=k.ufuk;$('k24').checked=!!k.hatirlat_24;$('k1').checked=!!k.hatirlat_1;$('kSabah').checked=!!k.sabah_ozeti;
  $('berberler').replaceChildren(...[...v.berberler,{ad:'',aktif:1}].map(u=>{const sil=u.id&&v.berberler.length>1?dugme('Sil',()=>berberSil(u),'tehlike'):null;
    const[a,aL]=alan(u.id?'Ad':'Yeni berber',{value:u.ad,maxLength:40}),[c,cL]=kutu('Çalışıyor',u.aktif);
    return yap('div',{className:'ayar'},yap('div',{className:'tam'},aL),u.id?cL:yap('span'),yap('div',{className:'sira'},dugme(u.id?'Kaydet':'Ekle',()=>dene(async()=>{await iste('panel/berber',{id:u.id,ad:a.value,aktif:c.checked});await ayarYenile();await ozetAl();izler={}},'Berber kaydedildi.')),sil))}));
  $('hizmetler').replaceChildren(...[...v.hizmetler,{ad:'',sure:30,fiyat:0,aktif:1}].map(h=>{
    const[a,aL]=alan(h.id?'Ad':'Yeni hizmet',{value:h.ad,maxLength:40}),[s,sL]=alan('Süre (dk)',{type:'number',value:h.sure,min:5,max:480}),[f,fL]=alan('Fiyat (TL)',{type:'number',value:h.fiyat,min:0}),[c,cL]=kutu('Açık',h.aktif);
    return yap('div',{className:'ayar hizmet'},yap('div',{className:'tam'},aL),sL,fL,cL,dugme(h.id?'Kaydet':'Ekle',()=>dene(async()=>{await iste('panel/hizmet',{id:h.id??null,ad:a.value,sure:+s.value,fiyat:+f.value,aktif:c.checked});await ayarYenile();await ozetAl();izler={}},'Hizmet kaydedildi.')))}));
  secenekler($('calismaBerber'),acik);$('calismaBerber').hidden=acik.length<2;calismaCiz();
  secenekler($('izinBerber'),[{id:'',ad:'Bütün dükkân'},...acik]);$('izinBerberSatir').hidden=acik.length<2;$('izinIlk').min=$('izinSon').min=bugunIso();izinCiz(v,acik.length);
  await Promise.all([telegramCiz(),$('sistemAlan').open?sistemCiz():null])}
function izinCiz(v,kac){
  // Bütün dükkânın izni her berbere ayrı yazılır; ekranda tek satır görünür
  const g=new Map;for(const i of v.izinler){const a=[i.ilk,i.son,i.aciklama].join('|');if(!g.has(a))g.set(a,[]);g.get(a).push(i)}
  $('izinOzet').textContent=g.size?String(g.size):'';
  $('izinler').className='liste';$('izinler').replaceChildren(...[...g.values()].map(l=>{const i=l[0];return yap('div',{},yap('span',{},yap('b',{},i.ilk===i.son?gunYaz(i.ilk):`${gunYaz(i.ilk)} - ${gunYaz(i.son)}`),yap('div',{className:'soluk'},[i.aciklama,kac<2?'':l.length>=kac?'Bütün dükkân':l.map(x=>x.berber_adi).join(', ')].filter(Boolean).join(', '))),
    dugme('Kaldır',()=>dene(async()=>{for(const x of l)await iste('panel/izin_sil',{id:x.id});await izinYenile()},'İzin kaldırıldı.')))}))}
// Yalnızca bu bölüm yenilenir; öbür formlara yazılıp kaydedilmemiş şeyler silinmesin
const izinYenile=async()=>{const v=await iste('panel/ayarlar');izinCiz(v,v.berberler.filter(u=>u.aktif).length)};
$('izinIlk').onchange=()=>{$('izinSon').min=$('izinIlk').value;if(!$('izinSon').value||$('izinSon').value<$('izinIlk').value)$('izinSon').value=$('izinIlk').value};
$('izin').onsubmit=e=>{e.preventDefault();dene(async()=>{
  const e=(await iste('panel/izin',{berber:$('izinBerber').value?+$('izinBerber').value:null,ilk:$('izinIlk').value,son:$('izinSon').value,aciklama:$('izinAciklama').value})).etkilenen;$('izin').reset();await izinYenile();
  if(!e.length)return soyle('İzin eklendi.');
  pencere('Bu günlerde randevunuz var',yap('p',{},'İzin eklendi ama alınmış randevular duruyor:'),yap('div',{className:'liste'},...e.map(r=>yap('div',{},yap('span',{},`${gunYaz(r.baslangic)} ${r.baslangic.slice(11)} ${r.ad}`),r.telefon?telefon(r.telefon):null))),
    yap('div',{className:'sira'},dugme(e.length>1?`${e.length} randevuyu iptal et`:'Randevuyu iptal et',()=>dene(async()=>{const s=await iste('panel/toplu_iptal',{idler:e.map(r=>r.id)});const elle=e.filter(r=>r.kaynak&&r.kaynak!=='bot');pencereKapat();
      soyle(`${s.sayi} randevu iptal edildi. Bottan alanlara haber gidiyor.${elle.length?' Sizin aramanız gerekenler: '+elle.map(r=>r.ad).join(', '):''}`)}),'tehlike'),dugme('Randevular kalsın',pencereKapat)))})};
$('kurallar').onsubmit=e=>{e.preventDefault();dene(()=>iste('panel/kurallar',{iptal_siniri:+$('kIptal').value,ufuk:+$('kUfuk').value,gelmeyen_siniri:+$('kGelmeyen').value,hatirlat_24:+$('k24').checked,hatirlat_1:+$('k1').checked,sabah_ozeti:+$('kSabah').checked}),'Kurallar kaydedildi.')};
// Sık sorulan konular hazır gelir; cevabı boş kalan satır kaydedilmez
const KONULAR=[['Ödeme (kart, nakit)','Örnek: Nakit ve kartla ödeyebilirsiniz.'],['Adres ve yol tarifi','Örnek: Çarşı Caddesi 5, eczanenin yanı.'],['Otopark','Örnek: Dükkânın arkasında ücretsiz otopark var.'],['Randevusuz gelme','Örnek: Boş saat varsa gelebilirsiniz. Dilerseniz önümüzdeki boş bir zamana randevunuzu oluşturalım mı?'],['Çocuk tıraşı','Örnek: 3 yaşından büyük çocukları tıraş ediyoruz.'],['Kadın müşteri','Örnek: Yalnızca erkek müşterilere hizmet veriyoruz.'],['Geç kalma','Örnek: 10 dakikadan fazla gecikirseniz lütfen haber verin.']];
function bilgiSatiri(konu,cevap,ornek='Müşteriye verilecek cevap'){
  const hazir=KONULAR.some(k=>k[0]===konu),c=yap('textarea',{value:cevap,rows:2,maxLength:300,placeholder:ornek,className:'cevap',aria:konu?konu+' cevabı':'Cevap'});
  const k=hazir?yap('b',{},konu):yap('input',{value:konu,maxLength:60,placeholder:'Konu, örneğin: Wi-Fi',aria:'Konu'});
  k.classList.add('konu');return yap('div',{},k,c)}
function bilgiCiz(liste){const bul=k=>(liste.find(b=>b.konu===k)||{cevap:''}).cevap;
  $('bilgiListe').replaceChildren(...KONULAR.map(([k,o])=>bilgiSatiri(k,bul(k),o)),...liste.filter(b=>!KONULAR.some(k=>k[0]===b.konu)).map(b=>bilgiSatiri(b.konu,b.cevap)))}
$('bilgiEkle').onclick=()=>{const s=bilgiSatiri('','');$('bilgiListe').append(s);s.querySelector('input').focus()};
$('bilgiler').onsubmit=e=>{e.preventDefault();dene(()=>iste('panel/bilgiler',{liste:[...$('bilgiListe').children].map(s=>{const k=s.querySelector('.konu');return{konu:k.value??k.textContent,cevap:s.querySelector('.cevap').value}}),ek:$('ekBilgi').value}),'Cevaplar kaydedildi. Bot hemen kullanmaya başlar.')};
function calismaCiz(){const u=$('calismaBerber').value,satirlar=(ayarVeri.calisma[u]||[]).map(c=>{
    const g=GUN[c.gun],[k,kL]=kutu('Açık',c.acik),sa=(ad,deger)=>alan(ad,{type:'time',value:deger||'',aria:`${g} ${ad.toLocaleLowerCase('tr')}`}),[a,aL]=sa('Açılış',c.acilis),[z,zL]=sa('Kapanış',c.kapanis),[mb,mbL]=sa('Mola başı',c.mola_bas),[ms,msL]=sa('Mola sonu',c.mola_bit);
    return{c,g,k,saatler:[a,z,mb,ms],oku:()=>({acik:k.checked,acilis:a.value,kapanis:z.value,mola_bas:mb.value,mola_bit:ms.value}),satir:yap('div',{className:'ayar saat'},yap('b',{},g),kL,aL,zL,mbL,msL)}});
  const kaydet=()=>dene(async()=>{let n=0;for(const s of satirlar){const y=s.oku(),e=s.c;if(y.acik===!!e.acik&&['acilis','kapanis','mola_bas','mola_bit'].every(x=>y[x]===(e[x]||'')))continue;
      try{await iste('panel/calisma',{berber:+u,gun:e.gun,...y})}catch(h){throw new Error(`${s.g}: ${hataYazi(h)}`)}Object.assign(e,y);n++}
    soyle(n?'Çalışma saatleri kaydedildi.':'Değişen bir şey yok.')});
  const kopyala=()=>{const ilk=satirlar.find(s=>s.k.checked);if(!ilk)return;for(const s of satirlar)if(s!==ilk&&s.k.checked)s.saatler.forEach((x,i)=>x.value=ilk.saatler[i].value);soyle(`${ilk.g} saatleri diğer açık günlere yazıldı. Kaydetmeyi unutmayın.`)};
  $('calisma').replaceChildren(...satirlar.map(s=>s.satir),yap('div',{className:'sira'},dugme('Çalışma saatlerini kaydet',kaydet,'ana'),dugme('İlk günün saatlerini hepsine yaz',kopyala)))}
// Karekod sunucuda üretilir; resim olarak konur, içindeki hiçbir şey çalışmaz
const karekod=(svg,ad)=>svg?yap('img',{className:'karekod',src:'data:image/svg+xml;utf8,'+encodeURIComponent(svg.replace('<svg ','<svg xmlns="http://www.w3.org/2000/svg" ')),alt:ad,width:180,height:180}):null;
async function telegramCiz(){
  const v=await iste('panel/telegram'),k=$('telegram');
  if(!v.bot)return k.replaceChildren('Telegram henüz bağlı değil. Kurulum adımları README dosyasında.');
  const yer=yap('div');
  k.replaceChildren(yap('b',{},'@'+v.bot),yap('div',{className:'soluk'},'Müşteriler bu karekodu okutup yazabilir. Yazdırıp dükkâna asabilirsiniz.'),karekod(v.qr,'Müşteri karekodu')??'',
    ...v.hesaplar.map(h=>yap('div',{className:'sira'},`Bağlı esnaf: ${h.ad}`,dugme('Kaldır',async()=>await sor(`${h.ad} artık esnaf komutu veremesin mi?`,'Kaldır')&&dene(async()=>{await iste('panel/telegram_sil',{telegram:h.telegram});await telegramCiz()},'Hesap kaldırıldı.')))),
    yap('div',{className:'sira'},dugme('Kendi Telegram hesabımı bağla',()=>dene(async()=>{const e=await iste('panel/telegram_esle',{});
      yer.replaceChildren('Bu bağlantıyı kendi telefonunuzda açın. 10 dakika geçerli, yalnızca bir kez kullanılır, kimseyle paylaşmayın.',yap('div',{},yap('a',{href:e.adres,target:'_blank',rel:'noreferrer'},'Telegram\'da aç')),karekod(e.qr,'Esnaf bağlantısı karekodu')??'')}))),yer)}
async function sistemCiz(){
  const v=await iste('panel/saglik'),s=(ad,durum,yazi)=>yap('div',{},yap('span',{},yap('i',{className:'nokta '+durum}),ad),yap('span',{className:'soluk'},yazi)),parca=(p,hazir,kapali,yok)=>!p.acik?['',kapali]:p.hazir?['iyi',hazir]:['kotu',yok];
  $('sistem').className='liste';$('sistem').replaceChildren(
    s('Yapay zekâ',...parca(v.model,v.model.sure?`çalışıyor, son yanıt ${para(v.model.sure)} saniye`:'çalışıyor','kapalı, kurallarla yanıtlanıyor','bağlanamadı, kurallarla yanıtlanıyor')),
    s('Sesli mesaj',...parca(v.ses,'çalışıyor','kapalı','henüz hazır değil')),
    s('Telegram',...parca({acik:v.telegram.kurulu,hazir:v.telegram.hazir},'bağlı','kurulmamış','bağlı değil')),
    s('Son yedek',v.yedek?'iyi':'',v.yedek?`${gunYaz(v.yedek)}, ${v.yedek_sayisi} yedek duruyor`:'henüz yok'),
    s('Kayıtların boyutu','iyi',para(Math.max(1,Math.round(v.boyut/1024)))+' KB'),yap('div',{},dugme('Yenile',()=>dene(sistemCiz))))}
$('sistemAlan').ontoggle=()=>$('sistemAlan').open&&dene(sistemCiz);
$('dukkan').onsubmit=e=>{e.preventDefault();dene(()=>iste('panel/isletme',{ad:$('dAd').value,iletisim:$('dIletisim').value}),'Dükkân bilgileri kaydedildi.')};
$('calismaBerber').onchange=()=>calismaCiz();
$('onceSor').onchange=async e=>{const a=e.target.checked;if(!await dene(()=>iste('panel/once_sor',{acik:a}),a?'Artık her randevu önce size sorulacak.':'Randevular artık kendiliğinden kesinleşecek.'))e.target.checked=!a};
$('sifre').onsubmit=async e=>{e.preventDefault();if(await dene(()=>iste('sifre',{eski:$('sEski').value,sifre:$('sYeni').value}),'Şifre değişti.'))$('sifre').reset()};
$('cikis').onclick=()=>dene(async()=>{await iste('cikis',{});location.reload()});

const yenileyen={bugun:bugunYenile,takvim:takvimYenile,musteri:musteriYenile,rapor:raporYenile,ayar:ayarYenile},yenile=()=>yenileyen[bolum]();
function goster(ad){bolum=ad;$('ipucu').hidden=true;for(const b of document.querySelectorAll('nav button')){const s=b.dataset.bolum===ad;s?b.setAttribute('aria-current','page'):b.removeAttribute('aria-current');$(b.dataset.bolum).hidden=!s}scrollTo(0,0);if(location.hash.slice(1)!==ad)history.replaceState(null,'','#'+ad);dene(yenile)}
for(const b of document.querySelectorAll('nav button'))b.onclick=()=>goster(b.dataset.bolum);
goster(location.hash.slice(1)in yenileyen?location.hash.slice(1):'bugun');
// Açık ekran 4 saniyede bir yenilenir. Başka sekmedeyken ve form doldurulurken yalnızca yeni istek var mı diye bakılır
let tur=0;setInterval(()=>{tur++;if(!document.hidden&&(bolum==='bugun'||bolum==='takvim'))yenile().catch(()=>{});else if(tur%5===0)ozetAl().catch(()=>{})},4000);
