(() => {
  const box=document.querySelector('#eo');
  if(!box) return;
  const canvas=box.querySelector('canvas'), ctx=canvas.getContext('2d');
  const angle=box.querySelector('[type=range]'), note=box.querySelector('[role=status]');
  const fields=Object.fromEntries([...box.querySelectorAll('[data-field]')].map(e=>[e.dataset.field,e]));
  const base=new URL('.',new URL(box.dataset.base,location.href)).href;
  const instructions=note.textContent;
  let image, area, start, worker, generation=0, busy=false;
  const clean=s=>s.toUpperCase().normalize('NFD').replace(/[^A-Z0-9]/g,'');
  const marks=['ANDORRA','HRVATSKA','KIBRIS','EESTI','RF','EIRE','RI','LATVIJA','LIETUVA','LETZEBUERG',
    'MALTA','MONACO','NEDERLANDEN','PORTUGAL','PORTVGAL','SAN MARINO','SLOVENSKO','SLOVENIJA','ESPANA',
    'VATICANO','BE','FI','DEUTSCHLAND','D'];
  function draw(target) {
    const c=target.getContext('2d'), n=target.width;
    c.fillStyle='#eee'; c.fillRect(0,0,n,n);
    if(!image) return;
    c.save(); c.translate(n/2,n/2); c.rotate(+angle.value*Math.PI/180);
    const scale=n/Math.max(image.naturalWidth,image.naturalHeight);
    const w=scale*image.naturalWidth,h=scale*image.naturalHeight;
    c.drawImage(image,-w/2,-h/2,w,h); c.restore();
  }
  function preview(){
    draw(canvas);
    if(area) {
      ctx.strokeStyle='#00f5d0'; ctx.lineWidth=4;
      ctx.strokeRect(...area);
    }
  }
  angle.oninput=()=>{area=null;preview();};
  function point(e) {
    const r=canvas.getBoundingClientRect();
    return [e.clientX-r.left,e.clientY-r.top].map(v=>Math.max(0,Math.min(600,v*600/r.width)));
  }
  canvas.onpointerdown=e=>{
    canvas.setPointerCapture(e.pointerId);
    start=point(e);area=null;preview();
  };
  canvas.onpointermove=e=>{
    if(!start) return;
    const [x,y]=point(e);
    area=[Math.min(x,start[0]),Math.min(y,start[1]),Math.abs(x-start[0]),Math.abs(y-start[1])];
    preview();
  };
  canvas.onlostpointercapture=()=>{start=null;};
  function input(part) {
    const src=document.createElement('canvas');
    src.width=src.height=Math.min(2400,Math.max(image.naturalWidth,image.naturalHeight));
    draw(src);
    const [x,y,w,h]=(part?area:[0,0,600,600]).map(v=>v*src.width/600);
    const out=document.createElement('canvas'), c=out.getContext('2d',{willReadFrequently:true});
    const scale=part?Math.min(160/h,1100/w):Math.min(1,1300/w);
    out.width=Math.round(w*scale)+40;out.height=Math.round(h*scale)+40;
    c.fillStyle='#fff';c.fillRect(0,0,out.width,out.height);
    c.drawImage(src,x,y,w,h,20,20,out.width-40,out.height-40);
    const data=c.getImageData(20,20,out.width-40,out.height-40),p=data.data;
    let sum=0;
    for(let i=0;i<p.length;i+=4) {p[i]=.299*p[i]+.587*p[i+1]+.114*p[i+2];sum+=p[i];}
    const mean=sum*4/p.length;
    for(let i=0;i<p.length;i+=4) p[i]=p[i+1]=p[i+2]=148+(p[i]-mean)*1.8;
    c.putImageData(data,20,20);
    return out;
  }
  function parse(text,part) {
    const raw=text.toUpperCase().trim();
    const words=raw.split(/[^A-Z0-9]+/).filter(Boolean);
    const years=[...new Set((raw.match(/[0-9]+/g)||[]).filter(y=>/^(1999|20[0-9]{2})$/.test(y)))];
    const countries=marks.filter(m=>m!=='D' && (m.length>2?clean(raw).includes(clean(m)):words.includes(m)));
    if(!countries.length && words.includes('D') && words.some(w=>['A','F','G','J'].includes(w))) countries.push('D');
    const codes=words.filter(w=>/^[ADFGJ]$/.test(w));
    const mint=codes.filter(w=>w!=='D'||codes.length===1);
    const result={year:years.length===1?years[0]:'',
      country:countries.length===1?countries[0]:'',
      mint:mint.length===1 && (mint[0]!=='D'||countries[0]==='D')?mint[0]:''};
    if(part==='mint') result.mint=clean(raw).match(/^[A-Z]{1,3}$/)?.[0]||'';
    if(part==='country' && !result.country) result.country=clean(raw).match(/^[A-Z]{1,24}$/)?.[0]||'';
    for(const key of Object.keys(fields)) if(!part||key===part) fields[key].value=result[key];
    return part?result[part]:Object.values(result).some(Boolean);
  }
  function apply() {
    generation++;
    const values=Object.fromEntries(Object.entries(fields).map(([k,e])=>[k,clean(e.value)]));
    if(['country','mint'].some(k=>fields[k].value && !/^[A-Z]+$/.test(values[k]))) {
      note.textContent='Используйте латинские буквы для страны и знака двора.';return;
    }
    if(fields.year.value && !/^(1999|20\d\d)$/.test(values.year)) {
      note.textContent='Проверьте год выпуска.';return;
    }
    document.dispatchEvent(new CustomEvent('euro:marks',{detail:values}));
  }
  function clear(){
    for(const e of Object.values(fields)) e.value='';
    note.textContent=instructions;
  }
  async function read(part) {
    if(!image||busy) return;
    if(part && (!area||area[2]<6||area[3]<6)) {
      note.textContent='Выделите прямоугольником одну надпись.';return;
    }
    busy=true;
    const ticket=++generation;
    note.textContent='Читаем надписи…';
    try {
      const sample=input(part);
      if(!worker) worker=await Tesseract.createWorker('eng',1,{
        workerPath:box.dataset.base,corePath:base+'tesseract-core-lstm.wasm.js',
        langPath:base,workerBlobURL:false,cacheMethod:'none',errorHandler:()=>{}
      });
      if(ticket!==generation) return;
      await worker.setParameters({tessedit_pageseg_mode:part==='mint'?'10':part?'7':'11',
        tessedit_char_whitelist:part==='year'?'0123456789':part?'ABCDEFGHIJKLMNOPQRSTUVWXYZ ':'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 '});
      const {data}=await worker.recognize(sample);
      if(ticket!==generation) return;
      const ok=parse(data.text,part);
      note.textContent=ok?'Проверьте прочитанные значения. Они учтены в подборе.':
        'Не удалось однозначно прочитать. Выделите надпись крупнее или исправьте поля вручную.';
      apply();
    } catch {
      if(ticket===generation) note.textContent='Модуль чтения недоступен. Введите надписи вручную.';
      worker?.terminate();worker=null;
    } finally {busy=false;}
  }
  box.addEventListener('click',e=>{
    if(e.target.matches('[data-read]')) read();
    if(e.target.matches('[data-part]')) read(e.target.dataset.part);
    if(e.target.matches('[data-apply]')) {note.textContent='Значения учтены в подборе.';apply();}
    if(e.target.matches('[data-clear]')) {clear();apply();}
  });
  box.addEventListener('input',e=>{if(e.target.matches('[data-field]')){generation++;note.textContent='Нажмите «Учесть при поиске».';}});
  document.addEventListener('euro:photo',e=>{
    generation++;image=e.detail;area=start=null;angle.value=0;
    box.querySelector('details').open=false;
    clear();preview();
  });
  window.addEventListener('pagehide',()=>{worker?.terminate();worker=null;});
})();
