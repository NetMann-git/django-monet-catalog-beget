(() => {
  // Estimate the ellipse from the second moments of the foreground silhouette.
  function inspect(canvas) {
    const w=canvas.width,h=canvas.height;
    const pixels=canvas.getContext('2d',{willReadFrequently:true}).getImageData(0,0,w,h).data;
    const border=[];
    for(let i=0;i<w;i+=3) border.push(i,(h-1)*w+i);
    for(let i=0;i<h;i+=3) border.push(i*w,i*w+w-1);
    const median=a=>a.sort((x,y)=>x-y)[a.length>>1];
    const bg=[0,1,2].map(c=>median(border.map(i=>pixels[4*i+c])));
    const distance=i=>Math.max(...bg.map((v,c)=>Math.abs(pixels[4*i+c]-v)));
    const noise=median(border.map(distance));
    const threshold=Math.max(19,noise*3);
    let n=0,sx=0,sy=0,xx=0,xy=0,yy=0;
    const gray=new Float32Array(w*h);
    for(let i=0;i<w*h;i++) {
      const x=i%w,y=Math.floor(i/w);
      gray[i]=.299*pixels[4*i]+.587*pixels[4*i+1]+.114*pixels[4*i+2];
      if(distance(i)<threshold) continue;
      n++;sx+=x;sy+=y;xx+=x*x;xy+=x*y;yy+=y*y;
    }
    const x=sx/n,y=sy/n;
    xx=xx/n-x*x;yy=yy/n-y*y;xy=xy/n-x*y;
    const delta=Math.hypot(xx-yy,2*xy);
    const a=Math.sqrt(2*(xx+yy+delta)),b=Math.sqrt(2*(xx+yy-delta));
    const angle=Math.atan2(2*xy,xx-yy)/2;
    const c=Math.cos(angle),s=Math.sin(angle);
    const rx=Math.hypot(a*c,b*s),ry=Math.hypot(b*c,a*s);
    const found=n>100 && n/(Math.PI*a*b)>.65 && b/a>.55 &&
      x-rx>=-2 && x+rx<=w+2 && y-ry>=-2 && y+ry<=h+2;
    let hint='Положите одну монету целиком на однотонный контрастный фон.';
    let ready=false;
    if(found) {
      let glare=0,count=0,sharp=0;
      for(let j=1;j<h-1;j++) for(let i=1;i<w-1;i++) {
        const u=(i-x)*c+(j-y)*s,v=(j-y)*c-(i-x)*s;
        if((u/a)**2+(v/b)**2>.72) continue;
        const k=j*w+i;
        count++;
        if(gray[k]>248) glare++;
        sharp+=Math.abs(gray[k]*4-gray[k-1]-gray[k+1]-gray[k-w]-gray[k+w]);
      }
      if(glare/count>.045) hint='Сильный блик. Измените освещение.';
      else if(b/a<.89) hint='Держите телефон ровнее, прямо над монетой.';
      else if(a<Math.min(w,h)*.26) hint='Приблизьте монету.';
      else if(sharp/count<8) hint='Мало резких деталей. Наведите фокус.';
      else {hint='Можно фотографировать';ready=true;}
    }
    return {bg,x:x+.5,y:y+.5,a,b,angle,found,hint,ready};
  }
  // Measure on the original frame, before any circular privacy mask.
  window.euroOutline=(img,correctLight=false)=>{
    const canvas=document.createElement('canvas');
    const scale=300/Math.max(img.naturalWidth,img.naturalHeight);
    canvas.width=Math.max(1,Math.round(img.naturalWidth*scale));
    canvas.height=Math.max(1,Math.round(img.naturalHeight*scale));
    canvas.getContext('2d').drawImage(img,0,0,canvas.width,canvas.height);
    if(correctLight){
      // Remove a smooth illumination gradient for silhouette detection only.
      const ctx=canvas.getContext('2d'), w=canvas.width, h=canvas.height;
      const frame=ctx.getImageData(0,0,w,h), d=frame.data;
      if(w<32 || h<32)return null;
      const corner=(x,y,k)=>{
        const values=[];
        for(let j=0;j<10;j++)for(let i=0;i<10;i++) values.push(d[4*((y+j)*w+x+i)+k]);
        return values.sort((a,b)=>a-b)[50];
      };
      for(let k=0;k<3;k++){
        const a=corner(0,0,k),b=corner(w-10,0,k),c=corner(0,h-10,k),e=corner(w-10,h-10,k);
        for(let y=0;y<h;y++){
          const v=y/h,left=a*(1-v)+c*v,right=b*(1-v)+e*v;
          for(let x=0;x<w;x++){
            const offset=4*(y*w+x)+k;
            d[offset]=128+d[offset]-left-(right-left)*x/w;
          }
        }
      }
      ctx.putImageData(frame,0,0);
    }
    const edge=inspect(canvas);
    if(!edge.found || edge.a<35 ||
       Math.min(edge.x,edge.y,canvas.width-edge.x,canvas.height-edge.y)<edge.a*.98) return null;
    return {bg:edge.bg,x:edge.x/scale,y:edge.y/scale,r:edge.a/scale,minor:edge.b/scale,angle:edge.angle};
  };
  window.euroPrepare=(img,out)=>{
    const work=document.createElement('canvas');
    const scale=300/Math.max(img.naturalWidth,img.naturalHeight);
    work.width=Math.round(img.naturalWidth*scale);
    work.height=Math.round(img.naturalHeight*scale);
    const ctx=work.getContext('2d');
    ctx.fillStyle='white';ctx.fillRect(0,0,work.width,work.height);
    ctx.drawImage(img,0,0,work.width,work.height);
    const info=inspect(work);
    const target=out.getContext('2d',{willReadFrequently:true});
    target.fillStyle='#eee';target.fillRect(0,0,240,240);
    if(!info.found) {
      const f=240/Math.max(work.width,work.height);
      target.drawImage(work,(240-work.width*f)/2,(240-work.height*f)/2,work.width*f,work.height*f);
      return info;
    }
    target.save();
    target.translate(120,120);
    target.beginPath();target.arc(0,0,116,0,Math.PI*2);target.clip();
    target.rotate(info.angle);
    target.scale(116/info.a,116/info.b);
    target.rotate(-info.angle);
    target.translate(-info.x,-info.y);
    target.drawImage(img,0,0,work.width,work.height);
    target.restore();
    // Subtract a local mean and compress bright highlights.
    const data=target.getImageData(0,0,240,240), p=data.data;
    const sum=new Float64Array(241*241);
    for(let y=0;y<240;y++) for(let x=0;x<240;x++){
      const i=4*(y*240+x), k=(y+1)*241+x+1;
      const l=.299*p[i]+.587*p[i+1]+.114*p[i+2];
      p[i]=l>218?218+(l-218)*.35:l;
      sum[k]=p[i]+sum[k-1]+sum[k-241]-sum[k-242];
    }
    for(let y=0;y<240;y++) for(let x=0;x<240;x++){
      const i=4*(y*240+x);
      if(Math.hypot(x-119.5,y-119.5)>116) continue;
      const l=Math.max(0,x-14),r=Math.min(240,x+15),t=Math.max(0,y-14),b=Math.min(240,y+15);
      const mean=(sum[b*241+r]-sum[b*241+l]-sum[t*241+r]+sum[t*241+l])/((r-l)*(b-t));
      p[i]=p[i+1]=p[i+2]=135+1.35*(p[i]-mean)+.25*(mean-135);
    }
    target.putImageData(data,0,0);
    return {image:out,found:true,ellipse:{x:info.x/scale,y:info.y/scale,r:info.a/scale,minor:info.b/scale,angle:info.angle},hint:info.ready?'Контур найден. Проверьте варианты ниже.':info.hint};
  };

  const modal=document.querySelector('#ev-camera');
  if(!modal?.showModal || !navigator.mediaDevices?.getUserMedia) return;
  const video=modal.querySelector('video'),shot=modal.querySelector('[data-shot]');
  const frame=document.createElement('canvas'),message=modal.querySelector('p');
  let session=0, timer, input;
  function stop(){
    session++;
    clearInterval(timer);
    video.srcObject?.getTracks().forEach(track=>track.stop());
    video.srcObject=null;
    shot.disabled=true;
    video.parentElement.classList.remove('good');
  }
  function draw(side) {
    const d=Math.min(video.videoWidth,video.videoHeight);
    frame.width=frame.height=side;
    frame.getContext('2d',{willReadFrequently:true}).drawImage(video,(video.videoWidth-d)/2,
      (video.videoHeight-d)/2,d,d,0,0,side,side);
  }
  window.euroCamera=async fallback=>{
    input=fallback;
    const ticket=++session;
    message.textContent='Разрешите доступ к камере';
    modal.showModal();
    try {
      const stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:1920}},audio:false});
      if(ticket!==session || !modal.open) return stream.getTracks().forEach(t=>t.stop());
      video.srcObject=stream;
      await video.play();
      if(ticket!==session) return;
      shot.disabled=false;
      timer=setInterval(()=>{
        if(video.readyState<2) return;
        draw(160);
        const info=inspect(frame);
        if(info.found && Math.hypot(info.x-80,info.y-80)>20) {
          info.ready=false;info.hint='Переместите монету в центр круга.';
        }
        video.parentElement.classList.toggle('good',info.ready);
        message.textContent=info.hint;
      },400);
    } catch {
      if(ticket!==session) return;
      stop();
      message.textContent='Камера недоступна. Выберите обычную камеру или готовое фото.';
    }
  };
  shot.onclick=()=>{
    if(!video.videoWidth || video.readyState<2) return;
    draw(Math.min(video.videoWidth,video.videoHeight,1600));
    shot.disabled=true;
    const ticket=session;
    frame.toBlob(blob=>{
      if(!modal.open || session!==ticket) return;
      if(!blob){shot.disabled=false;message.textContent='Повторите снимок';return;}
      modal.close();
      document.dispatchEvent(new CustomEvent('euro:snapshot',{detail:blob}));
    },'image/jpeg',.95);
  };
  modal.querySelector('[data-exit]').onclick=()=>modal.close();
  modal.querySelector('[data-native]').onclick=()=>{modal.close();input.click();};
  modal.onclose=stop;
  function leave(){if(modal.open) modal.close();stop();}
  window.addEventListener('pagehide',leave);
  document.addEventListener('visibilitychange',()=>{if(document.hidden) leave();});
})();
