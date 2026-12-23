(() => {
  const box = document.querySelector('#em');
  if (!box) return;
  const list = box.querySelector('.em-list'), status = box.querySelector('p');
  let current, version = 0, index;
  const N = 72, size = 240;
  const cos = [], sin = [];
  for (let j=0;j<N;j++) {
    cos.push(Math.cos(j*2*Math.PI/N));
    sin.push(Math.sin(j*2*Math.PI/N));
  }
  // Estimate the outline using the intensity change across the circumference.
  function scan(img) {
    const canvas = document.createElement('canvas');
    const iw=img.naturalWidth||img.width, ih=img.naturalHeight||img.height;
    const ratio = size / Math.max(iw,ih);
    const w = canvas.width = Math.round(iw*ratio);
    const h = canvas.height = Math.round(ih*ratio);
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0,0,w,h);
    ctx.drawImage(img,0,0,w,h);
    const rgba = ctx.getImageData(0,0,w,h).data;
    const gray = new Float32Array(w*h);
    for(let i=0;i<gray.length;i++) gray[i]=.299*rgba[i*4]+.587*rgba[i*4+1]+.114*rgba[i*4+2];
    const short = Math.min(w,h);
    if(short<70) throw Error('crop');
    const pixel = (x,y) => gray[Math.min(w-1,Math.max(0,Math.round(x)))+
      w*Math.min(h-1,Math.max(0,Math.round(y)))];
    let best = -1, circle;
    function score(x,y,r,step) {
      let sum = 0;
      for(let a=0;a<N;a+=step) {
        const u=x+r*cos[a], v=y+r*sin[a];
        sum+=Math.min(95,Math.abs(pixel(u-3*cos[a],v-3*sin[a])-pixel(u+2*cos[a],v+2*sin[a])));
      }
      const s=sum*step/N + r*.04;
      if(s>best) { best=s; circle=[x,y,r]; }
    }
    for(let r=short/2;r>short*.16;r-=3)
      for(let y=r-1;y<=h-r+1;y+=4)
        for(let x=r-1;x<=w-r+1;x+=4) score(x,y,r,3);
    const [cx,cy,cr]=circle;
    best=-1;
    for(let y=cy-4;y<=cy+4;y++)
      for(let x=cx-4;x<=cx+4;x++)
        for(let r=cr-4;r<=cr+4;r++) score(x,y,r,1);
    const [x,y,r]=circle;
    const result=[];
    for(const scale of [1,.97,1.03]) {
      const values=[];
      for(let i=0;i<20;i++) {
        const radius=r*scale*(.10+.042*i);
        for(let a=0;a<N;a++) {
          const u=x+radius*cos[a], v=y+radius*sin[a];
          let sum=0;
          for(let dx=-1;dx<=1;dx++) for(let dy=-1;dy<=1;dy++) sum+=pixel(u+dx,v+dy);
          values.push(sum/9);
        }
      }
      result.push(features(values));
    }
    return result;
  }
  // Local contrast suppresses lighting gradients. Compare all rotations at 5° intervals.
  function features(v) {
    const f=new Float32Array(v.length);
    let norm=0;
    for(let i=0;i<v.length;i++) {
      const j=i%N;
      const d=v[i]-(v[i-j+(j+2)%N]+v[i-j+(j+N-2)%N]+
        v[i<N?i:i-N]+v[i>=19*N?i:i+N])/4;
      f[i]=Math.max(-40,Math.min(40,d));
      norm+=f[i]*f[i];
    }
    if(norm<1000) throw Error('contrast');
    norm=Math.sqrt(norm);
    for(let i=0;i<f.length;i++) f[i]/=norm;
    return f;
  }
  function similarity(ref, queries) {
    let high=0;
    for(const q of queries) for(let shift=0;shift<N;shift++) {
      let sum=0;
      for(let start=0;start<ref.length;start+=N) {
        let k=start+shift;
        for(let j=start;j<start+N;j++) {
          sum+=ref[j]*q[k++];
          if(k===start+N) k=start;
        }
      }
      high=Math.max(high,sum);
    }
    return high;
  }
  function show(row) {
    const button=document.createElement('button');
    button.type='button';
    const img=new Image();
    img.src=row.url;
    img.alt=row.label;
    const title=document.createElement('b');
    title.textContent=row.name+' · '+row.label;
    button.append(img,title,document.createTextNode([row.title,row.years].filter(Boolean).join(' · ')));
    button.onclick=()=>document.dispatchEvent(new CustomEvent('euro:choose',{detail:row}));
    list.append(button);
  }
  async function search(img) {
    const ticket=++version;
    current=img;
    list.replaceChildren();
    box.hidden=!img;
    if(!img) {
      const canvas=document.querySelector('#ev-result canvas');
      canvas.getContext('2d').clearRect(0,0,canvas.width,canvas.height);
      return;
    }
    status.textContent='Ищем похожие рисунки…';
    try {
      const queries=[];
      const preview=document.querySelector('#ev-result');
      preview.hidden=true;
      try {
        const prepared=window.euroPrepare(img, preview.querySelector('canvas'));
        preview.querySelector('p').textContent=prepared.hint;
        preview.hidden=false;
        if(prepared.found) queries.push(...scan(prepared.image));
      } catch { /* The unmodified photo remains available. */ }
      try { queries.push(...scan(img)); }
      catch (error) { if(!queries.length) throw error; }
      await new Promise(resolve=>setTimeout(resolve,30));
      if(ticket!==version) return;
      if(!index) {
        const response=await fetch(box.dataset.index,{cache:'no-cache'});
        if(!response.ok) throw Error('index');
        const rows=await response.json();
        if(ticket!==version) return;
        index=[];
        for (const {signature,...row} of rows) {
          try {
            const bytes=Uint8Array.from(atob(signature),c=>c.charCodeAt(0));
            if (bytes.length===20*N) index.push({...row,vector:features(bytes)});
          } catch { /* Skip a damaged or low-contrast reference. */ }
        }
        if (!index.length) { index=null; throw Error('index'); }
      }
      const scores=[];
      for(let i=0;i<index.length;i++) {
        if(i%30===0) {
          await new Promise(resolve=>setTimeout(resolve,0));
          if(ticket!==version) return;
          status.textContent='Сравниваем с каталогом · '+i+' из '+index.length;
        }
        scores.push({row:index[i],score:similarity(index[i].vector,queries)});
      }
      scores.sort((a,b)=>b.score-a.score);
      if(!scores.length) throw Error('index');
      status.textContent=(scores[0].score<.22?'Сходство слабое. Попробуйте переснять монету. ':'')+
        'Проверено эталонов: '+scores.length+'. Нажмите на вариант для сравнения.';
      scores.slice(0,5).forEach(item=>show(item.row));
    } catch (err) {
      if(ticket!==version) return;
      status.textContent=['crop','contrast'].includes(err.message)
        ? 'Не хватает деталей. Снимите монету крупнее, без бликов.'
        : 'Индекс фотографий недоступен. Можно сравнить вручную.';
    }
  }
  document.addEventListener('euro:photo',e=>search(e.detail));
  document.querySelector('#em-retry').onclick=()=>{ index=null; search(current); };
  document.addEventListener('click', event => {
    if (!event.target.closest('[data-show-matches]')) return;
    document.querySelector('#ef-view')?.close();
    box.scrollIntoView({block:'center'});
  });
})();
