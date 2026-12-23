(() => {
  let edge;
  let image, pose, revision=0, busy=false, sent=false;
  const panel=()=>document.querySelector('#ef-view .et-share');
  function state(el) {
    el.querySelector('button').disabled=busy || sent || !image ||
      !el.querySelector('select').value || !el.querySelector('[data-et-confirm]').checked ||
      !el.querySelector('[data-et-agree]').checked;
  }
  function draw(el) {
    const canvas=el.querySelector('canvas'), ctx=canvas.getContext('2d');
    ctx.fillStyle='white';ctx.fillRect(0,0,768,768);
    if(!image || !pose || !el.open) return;
    const hint=el.querySelector('[data-et-hint]');
    const auto=el.querySelector('[data-et-auto]').checked;
    if(auto && edge) {
      hint.textContent='Контур найден. Если обод обрезан, отключите автоматический поиск и настройте фото вручную.';
      ctx.fillStyle='rgb('+edge.bg.join(',')+')';ctx.fillRect(0,0,768,768);
      ctx.save();
      ctx.beginPath();ctx.arc(384,384,350,0,2*Math.PI);ctx.clip();
      const scale=332/edge.r;
      ctx.translate(384,384);
      ctx.rotate(pose.angle*Math.PI/180);
      ctx.scale(scale,scale);
      ctx.drawImage(image,-edge.x,-edge.y);
      ctx.restore();
      return;
    }
    hint.textContent=(auto?'Контур не найден. ':'')+'Подвиньте или увеличьте фото выше. Оставьте небольшой зазор вокруг монеты.';
    const {x,y,angle,zoom}=pose;
    const size=768*zoom/Math.max(image.naturalWidth,image.naturalHeight);
    const w=image.naturalWidth*size,h=image.naturalHeight*size;
    ctx.save();
    ctx.beginPath();ctx.arc(384,384,384,0,2*Math.PI);ctx.clip();
    ctx.translate(384+x*7.68,384+y*7.68);
    ctx.rotate(angle*Math.PI/180);
    ctx.drawImage(image,-w/2,-h/2,w,h);
    ctx.restore();
  }
  function reset(el) {
    revision++;
    el.querySelectorAll('[data-et-agree],[data-et-confirm]').forEach(cb=>cb.checked=false);
    el.querySelector('[role=status]').textContent=sent?'Этот снимок уже отправлен.':'';
    draw(el);state(el);
  }
  function setup() {
    const el=panel();
    if(!el) return;
    el.open=false;el.hidden=!image;
    const select=el.querySelector('select');
    const choices=document.querySelectorAll('#ef-view .ef-info [data-training-url]');
    select.replaceChildren();
    if(choices.length!==1) select.add(new Option('Уточните вариант',''));
    choices.forEach(node=>select.add(new Option(node.textContent,node.dataset.trainingUrl)));
    el.ontoggle=()=>reset(el);
    el.onchange=event=>(event.target===select || event.target.matches('[data-et-auto]'))?reset(el):state(el);
    el.closest('dialog').onclose=()=>{el.open=false;reset(el);};
    el.querySelector('button').onclick=()=>send(el);
    reset(el);
  }
  async function send(el) {
    state(el);
    if(el.querySelector('button').disabled || !el.open) return;
    const ticket=revision, original=image, url=el.querySelector('select').value;
    const status=el.querySelector('[role=status]');
    busy=true;state(el);
    status.textContent='Отправляем…';
    try {
      const file=await new Promise(resolve=>el.querySelector('canvas').toBlob(resolve,'image/jpeg',.91));
      if(ticket!==revision || !el.isConnected) return;
      if(!file) throw new Error();
      const response=await fetch(url,{
        method:'POST',mode:'same-origin',referrerPolicy:'origin',redirect:'error',
        headers:{'X-CSRFToken':el.querySelector('[name=csrfmiddlewaretoken]').value,
          'X-Euro-Consent':'mooneta-euro-362-v1','X-Coin-Confirmed':'yes'},
        body:file
      });
      const result=await response.json();
      if(original===image && (response.ok || response.status===409)) sent=true;
      if(ticket===revision) status.textContent=result.message;
    } catch {
      if(ticket===revision) status.textContent='Отправка не подтверждена. Проверьте соединение и повторите.';
    } finally {
      busy=false;
      if(panel()) state(panel());
    }
  }
  document.addEventListener('euro:photo',e=>{image=e.detail;edge=image && window.euroOutline?.(image);sent=false;setup();});
  document.addEventListener('euro:position',e=>{
    pose=e.detail;
    if(panel()?.open) reset(panel());
  });
  document.addEventListener('euro:reference',setup);
})();
