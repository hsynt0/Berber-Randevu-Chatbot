const $=i=>document.getElementById(i),kurulu=document.body.dataset.kurulu==='true',b=document.querySelector('button');
$('s').autocomplete=kurulu?'current-password':'new-password';$('s2').required=!kurulu;
$('f').onsubmit=async e=>{e.preventDefault();
  if(!kurulu&&$('s').value!==$('s2').value){$('mesaj').textContent='İki şifre aynı değil.';return}
  b.disabled=true;$('mesaj').textContent='';
  try{const y=await fetch(kurulu?'/api/giris':'/api/sifre',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sifre:$('s').value})});
    if(y.ok){location.reload();return}
    $('mesaj').textContent=(await y.json()).hata}
  catch{$('mesaj').textContent='Bağlantı kurulamadı.'}
  b.disabled=false};
