// Read-only replay. Neither search scores nor the current catalog are inputs.
(() => {
  const panel=document.querySelector('#forced391');
  if(!panel)return;
  const cards=[...document.querySelectorAll('details.forced391')];
  const progress=panel.querySelector('[data-progress391]');
  const start=panel.querySelector('[data-start391]');
  start.disabled=!cards.length;
  const states=new WeakMap();
  function node(tag,text,cls){
    const el=document.createElement(tag);
    if(text)el.textContent=text;
    if(cls)el.className=cls;
    return el;
  }
  function summary(card,source,right,wrong){
    const table=panel.querySelector('[data-table391]');
    table.hidden=false;
    const id='score-'+card.dataset.number;
    let row=document.getElementById(id);
    if(!row){
      row=node('tr');row.id=id;
      table.querySelector('tbody').append(row);
    }
    const link=node('a','№'+card.dataset.number);
    link.href='#'+card.id;
    link.onclick=()=>{card.open=true;};
    const cell=node('td');cell.append(link);
    const fmt=n=>Number.isFinite(n)?n.toFixed(4):'—';
    row.replaceChildren(cell,node('td',card.dataset.pre),node('td',source),
      node('td',fmt(right)),node('td',fmt(wrong)),node('td',fmt(right-wrong)));
  }
  function picture(jpeg,alt){
    const img=new Image();
    img.src='data:image/jpeg;base64,'+jpeg;
    img.alt=alt;
    return img;
  }
  function show(out,fit,title){
    out.append(node('h4',title));
    if(!fit || fit.unavailable || !Number.isFinite(fit.similarity)){
      out.append(node('p','Эталон недоступен или слишком мал для совмещения.'));
      return;
    }
    out.append(node('p','Сходство '+fit.similarity.toFixed(4)+' · поворот '+fit.angle.toFixed(1)+'° · масштаб ×'+fit.scale.toFixed(3)));
    const grid=node('div','','force-grid');
    const overlay=picture(fit.aligned,'Снимок поверх эталона');
    overlay.style.opacity='.5';
    for(const [name,key] of [['Совмещено','aligned'],['Эталон','reference'],['Наложение',''],['Различия','map']]){
      const fig=node('figure');
      if(key)fig.append(picture(fit[key],name));
      else{
        const stack=node('div','','force-stack');
        stack.append(picture(fit.reference,'Эталон под снимком'),overlay);
        fig.append(stack);
      }
      fig.append(node('figcaption',name));
      grid.append(fig);
    }
    const label=node('label','Наложение · от эталона к снимку');
    const range=node('input');
    range.type='range';range.value=50;
    range.oninput=()=>overlay.style.opacity=String(range.valueAsNumber/100);
    label.append(range);
    out.append(grid,label);
  }
  function controls(card,img){
    const canvas=card.querySelector('canvas'),ctx=canvas.getContext('2d');
    const w=img.naturalWidth,h=img.naturalHeight,d=Math.min(w,h);
    const scratch=document.createElement('canvas');
    scratch.width=scratch.height=240;
    const auto=window.euroPrepare(img,scratch).ellipse;
    const seed=auto||{x:w/2,y:h/2,r:d*.36,minor:d*.36,angle:0};
    const e={...seed};
    const [radius,ratio,angle]=card.querySelectorAll('.force-controls input');
    const status=card.querySelector('[data-seed]');
    const redraw=()=>{
      ctx.drawImage(img,0,0,320,320);
      ctx.beginPath();ctx.ellipse(e.x*320/w,e.y*320/h,e.r*320/w,e.minor*320/h,e.angle,0,2*Math.PI);
      ctx.strokeStyle='#151c30';ctx.lineWidth=4;ctx.stroke();
      ctx.strokeStyle='#60ffe0';ctx.lineWidth=2;ctx.stroke();
    };
    function reset(){
      Object.assign(e,seed);
      radius.value=e.r*200/d;ratio.value=100*e.minor/e.r;angle.value=e.angle*180/Math.PI;
      status.dataset.source=auto?'Авто':'Пробный круг';
      status.textContent=auto?'Автоматический контур':'Эллипс не найден. Пробная окружность по центру. Проверьте вручную.';
      redraw();
    }
    function changed(){
      status.dataset.source='Вручную';
      summary(card,'Ожидает пересчёта');
      status.textContent='Ручной контур · повторите совмещение';
      card.querySelector('[data-output]').replaceChildren();
      card.querySelector('[data-status]').textContent='';
      redraw();
    }
    for(const slider of [radius,ratio,angle])slider.oninput=()=>{
      e.r=d*radius.valueAsNumber/200;e.minor=e.r*ratio.valueAsNumber/100;
      e.angle=angle.valueAsNumber*Math.PI/180;changed();
    };
    canvas.onclick=ev=>{
      const rect=canvas.getBoundingClientRect();
      e.x=w*(ev.clientX-rect.left)/rect.width;e.y=h*(ev.clientY-rect.top)/rect.height;
      changed();
    };
    card.querySelector('[data-repeat]').onclick=()=>run(card,true);
    card.querySelector('[data-reset]').onclick=()=>{reset();run(card,true);};
    card.querySelector('.force-controls').hidden=false;
    reset();
    return {img,e};
  }
  async function calculate(card,state){
    const status=card.querySelector('[data-status]'),out=card.querySelector('[data-output]');
    const lock=busy=>{
      card.querySelectorAll('.force-controls input,.force-controls button').forEach(el=>el.disabled=busy);
      card.querySelector('canvas').style.pointerEvents=busy?'none':'';
    };
    status.textContent='Совмещаем оба эталона…';
    out.replaceChildren();
    lock(true);
    try{
      if(!state.img){
        const img=new Image();img.src=card.dataset.photo;
        await img.decode();
        Object.assign(state,controls(card,img));
      }
      const items=['right','wrong'].map(id=>({row:{id},rank:0}));
      const fits=await window.euroRegister(state.img,{...state.e},items,row=>card.dataset[row.id],true);
      const right=fits.find(x=>x.id==='right'),wrong=fits.find(x=>x.id==='wrong');
      summary(card,card.querySelector('[data-seed]').dataset.source,right?.similarity,wrong?.similarity);
      show(out,right,'Правильный эталон');
      show(out,wrong,'Первый ответ архива 381');
      out.append(node('p','Тёмно-синий — близкий рельеф, оранжевый — сильные различия. Серое поле исключено. Сходство не является вероятностью.'));
      state.complete=[right,wrong].every(f=>Number.isFinite(f?.similarity));
      status.textContent=state.complete?'Разница сходства (правильный минус ответ 381) '+(right.similarity-wrong.similarity).toFixed(4):'Сравнение неполное. Проверьте доступность изображений.';
    }catch{
      summary(card,'Ошибка');
      state.complete=false;
      status.textContent='Не удалось выполнить совмещение. Проверьте доступ к снимку и обновите страницу.';
    }finally{lock(false);}
    return state.complete;
  }
  function run(card,repeat=false){
    if(!states.has(card))states.set(card,{});
    const state=states.get(card);
    if(state.pending)return state.pending;
    if(state.complete && !repeat && card.querySelector('[data-output]').childElementCount)return Promise.resolve(true);
    state.pending=calculate(card,state).finally(()=>state.pending=null);
    return state.pending;
  }
  for(const card of cards)card.ontoggle=()=>{
    if(card.open && !states.has(card))run(card);
  };
  async function all(){
    if(start.disabled)return;
    start.disabled=true;
    let done=0,ok=0;
    for(const card of cards){
      progress.textContent='Обработано '+done+' из '+cards.length;
      card.open=true;
      if(await run(card))ok++;
      done++;
    }
    progress.textContent='Обработано '+done+' из '+cards.length+' · обе пары совмещены '+ok+' · неполных '+(done-ok);
    start.disabled=false;
  }
  start.onclick=all;
  if(new URLSearchParams(location.search).get('force')==='1')all();
})();
