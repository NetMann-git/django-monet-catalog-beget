// Re-run the same image analysis on demand, without changing historical predictions.
(() => {
  function overlay(img, ellipse, trace) {
    const canvas=document.createElement('canvas');
    canvas.width=img.naturalWidth;canvas.height=img.naturalHeight;
    const c=canvas.getContext('2d');
    c.drawImage(img,0,0);
    if(!ellipse)return canvas;
    const {x,y,r,minor,angle}=ellipse;
    c.translate(x,y);c.rotate(angle);
    const circle=(u,v,size,color)=>{
      c.fillStyle=color;c.beginPath();c.arc(u,v,size,0,Math.PI*2);c.fill();
    };
    c.lineWidth=7;c.strokeStyle='#12344b';
    c.beginPath();c.ellipse(0,0,r,minor,0,0,Math.PI*2);c.stroke();
    c.strokeStyle='#44ffdb';c.lineWidth=3;c.stroke();
    if(trace?.edge){
      trace.edge.forEach((v,i)=>{
        if(!v)return;
        const t=i*2*Math.PI/trace.edge.length, u=r*v*Math.cos(t), w=minor*v*Math.sin(t);
        if(trace.peaks.includes(i)){
          circle(u,w,13,'#451529');circle(u,w,9,'#ffb039');
        } else circle(u,w,3,'#0834c7');
      });
    }else{
      c.strokeStyle='#14223e';c.lineWidth=6;
      c.beginPath();c.moveTo(-r,0);c.lineTo(r,0);c.moveTo(0,-minor);c.lineTo(0,minor);c.stroke();
      c.strokeStyle='#fff';c.lineWidth=2;c.stroke();
      circle(0,0,11,'#08132f');circle(0,0,7,'#ffb039');
    }
    return canvas;
  }

  async function diagnose(box){
    const img=new Image();
    img.src=box.dataset.source;
    await img.decode();
    const legacy=box.dataset.legacy==='371';
    const record=box.closest('details').querySelector('script[type="application/json"]');
    const saved=record && JSON.parse(record.textContent);
    const trace=saved ? (box.dataset.current==='372'?saved.coarse:saved.fine) : {};
    const metal=saved ? null : window.euroMetal(img,trace,legacy,box.dataset.current==="373");
    const fixed=document.createElement('canvas');
    fixed.width=fixed.height=240;
    const prepared=saved || window.euroPrepare(img,fixed,legacy);
    if(saved){
      const adjusted=new Image();
      adjusted.src=saved.fixed;
      await adjusted.decode();
      fixed.getContext('2d').drawImage(adjusted,0,0);
    }
    const {o,samples,valid,peaks,cuts}=trace;
    const e=prepared.ellipse;
    const figures=box.querySelectorAll('figure');
    function preview(index,canvas,caption){
      const f=figures[index],url=canvas.toDataURL('image/png');
      f.querySelector('img').src=url;
      f.querySelector('a').href=url;
      f.querySelector('figcaption').textContent=caption;
    }
    const coords=a=>'Центр ('+Math.round(a.x)+', '+Math.round(a.y)+') · '+Math.round(2*a.r)+' × '+Math.round(2*a.minor)+' пикс.';
    preview(0,overlay(img,e),e ? coords(e) : 'Для выравнивания эллипс не найден.');
    preview(1,fixed,e ? 'Малая ось увеличена в '+(e.r/e.minor).toFixed(2)+' раза. Усилен рельеф.' : 'Без выравнивания. Использован исходный ракурс.');
    preview(2,overlay(img,o,trace),o ? 'Бирюзовый контур для анализа металла. Синие точки — край, оранжевые — возможные выемки.' : 'Контур для анализа металла не найден.');
    box.querySelector('.eg-grid').hidden=false;
    const dl=box.querySelector('dl');
    function field(key,value,rgb){
      const dt=document.createElement('dt'), dd=document.createElement('dd');
      dt.textContent=key;
      if(rgb){
        const swatch=document.createElement('i');
        swatch.style.backgroundColor='rgb('+rgb.join(',')+')';
        dd.append(swatch);
      }
      dd.append(value);dl.append(dt,dd);
    }
    field('Наклон',e ? 'Оценка по эллипсу ≈ '+Math.round(Math.acos(Math.min(1,e.minor/e.r))*180/Math.PI)+'°. Сравниваются оба ракурса.' : prepared.hint);
    field('Контур металла',o ? coords(o)+(trace.corrected?' · после поправки на освещение':'') : 'Не обнаружен');
    if(samples!=null){
      if(trace.innerLip)field('Источник выемок','Внутренний ободок. Число направлений ниже относится к внешнему краю.');
      field('Край',samples+' из 210 направлений измерено');
      field('Выемки',peaks ? peaks.length+' из 7 позиций совпали. '+(cuts?'Признак 20 центов подтверждён.':'Регулярный рисунок не подтверждён.') : 'Недостаточно точек края. Нужно не менее '+(trace.improved?150:185)+'.');
      field('Цвет',valid+' из 210 направлений пригодны для сравнения центра и кольца');
      for(const [key,rgb] of [['Центр',trace.core],['Кольцо',trace.rim]]){
        field(key,rgb?'RGB '+rgb.join(' · '):'Нет данных',rgb);
      }
      field('Биметалл',trace.bimetal==null ? 'Недостаточно цветовых измерений' :
        (trace.bimetal?'Есть признаки':'Не подтверждён')+' · разница желтизны '+trace.gap.toFixed(3)+' · согласие '+Math.round(100*trace.agreement)+'%');
    }
    if(trace.dense){
      const d=trace.dense;
      if(trace.conflict)field('Противоречие','Приоритет отдан биметаллу. Бонус за выемки отключён.');
      field('Профиль',d.count+' из 1440 направлений · '+(d.inside?'внутренний ободок':'внешняя граница'));
      field('Периодичность','Семь повторов '+d.power.toFixed(3)+' · сильнейшая другая частота '+d.rival.toFixed(3));
      const plot=document.createElement('canvas');
      plot.width=960;plot.height=160;
      plot.style.cssText='width:100%;display:block;background:#edf5fa;border-radius:8px';
      plot.setAttribute('role','img');
      plot.setAttribute('aria-label','Профиль углублений по окружности. Совпадений '+d.peaks.length+' из семи');
      const ctx=plot.getContext('2d');
      ctx.strokeStyle='#aac1d2';
      for(let x=0;x<=960;x+=120)ctx.strokeRect(x,0,1,160);
      ctx.beginPath();
      d.profile.forEach((v,i)=>ctx.lineTo(i/1.5,150-v*2450));
      ctx.lineWidth=2;ctx.strokeStyle='#006886';ctx.stroke();
      for(const i of d.peaks){
        ctx.beginPath();ctx.fillStyle='#bd4c00';ctx.arc(i/1.5,150-d.profile[i]*2450,6,0,2*Math.PI);ctx.fill();
      }
      const caption=document.createElement('p');
      caption.textContent='Глубина выемок от 0° до 360° · деление 45°. Оранжевые точки — совпадения с шагом 360° / 7.';
      dl.after(plot,caption);
    }
    if(saved){
      box.querySelector('[role=status]').textContent='Измерения из истории проверки';
      return;
    }
    const units=[1,2,5,10,20,50,100,200].filter(n=>metal.bonus(n)>0);
    const guess=units.length ? metal.text : 'Номинал не определён';
    box.querySelector('[role=status]').textContent=guess;
    if(!units.length){
      const reason=trace.failed?'Ошибка анализа':!o?'Не найден надёжный контур':o.minor/o.r<(trace.improved ? .56 : .66)?'Слишком сильный наклон':
        valid<95?'Для оценки металла нужно не менее 95 пар цветовых измерений':
        cuts && trace.bimetal?'Признаки биметалла и семи выемок противоречат друг другу':'Оттенки и форма края не позволяют выбрать номинал';
      field('Причина',reason);
    }
    const bonus=metal.bonus(box.dataset.unit);
    field('Бонус эталона','+'+bonus.toFixed(3)+' балла при поиске среди всех номиналов');
  }

  document.querySelectorAll('.eg-diag').forEach(box=>{
    box.addEventListener('toggle',async()=>{
      if(!box.open || box.dataset.started)return;
      box.dataset.started='1';
      for(const section of box.querySelectorAll('[data-legacy],[data-current]')){
        await show(section);
      }
    });
    async function show(box){
      const status=box.querySelector('[role=status]');
      status.textContent='Загружаем диагностику…';
      box.querySelector('dl').replaceChildren();
      try{await diagnose(box);}
      catch{
        delete box.closest('details').dataset.started;
        box.querySelector('dl').replaceChildren();
        status.textContent='Не удалось разобрать фото. Проверьте доступ к архиву и обновите страницу.';
      }
    }
  });
})();
