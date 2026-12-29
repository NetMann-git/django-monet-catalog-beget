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
  // Fit a translated, rotated quadratic to outer colour transitions. Coordinates
  // are relative to the seed, which must be inside the candidate ellipse.
  function fit(points) {
    const m=Array.from({length:5},()=>new Float64Array(6));
    for(const [x,y] of points){
      const v=[x*x,2*x*y,y*y,x,y,1];
      for(let i=0;i<5;i++)for(let j=0;j<6;j++)m[i][j]+=v[i]*v[j];
    }
    for(let i=0;i<5;i++){
      for(let j=i+1;j<5;j++)if(Math.abs(m[j][i])>Math.abs(m[i][i]))[m[i],m[j]]=[m[j],m[i]];
      const p=m[i][i];
      if(Math.abs(p)<1e-7)return null;
      for(let k=i;k<6;k++)m[i][k]/=p;
      for(let j=0;j<5;j++)if(j!==i){
        const q=m[j][i];
        for(let k=i;k<6;k++)m[j][k]-=q*m[i][k];
      }
    }
    const [a,b,d,f,g]=m.map(row=>row[5]),det=a*d-b*b;
    if(det<=0 || a<=0)return null;
    const x=(b*g-d*f)/(2*det),y=(b*f-a*g)/(2*det);
    const delta=Math.hypot(a-d,2*b),k=2-f*x-g*y;
    const r=Math.sqrt(k/(a+d-delta)),minor=Math.sqrt(k/(a+d+delta));
    if(r>160 || r<34 || minor<r*.56)return null;
    return {x,y,r,minor,angle:.5*Math.atan2(-2*b,d-a)};
  }
  window.euroFitRim=fit;
  function detect(canvas) {
    const w=canvas.width,h=canvas.height;
    const px=canvas.getContext('2d').getImageData(0,0,w,h).data;
    const points=[];
    for(let i=0;i<180;i++){
      const t=i*Math.PI/90,c=Math.cos(t),s=Math.sin(t);
      const at=r=>4*(Math.floor(w/2+r*c)+w*Math.floor(h/2+r*s));
      let best=20,radius=0;
      const limit=Math.min(w/2/Math.abs(c),h/2/Math.abs(s))-4;
      for(let j=limit;j>=12;j--){
        const l=at(j-1.3),u=at(j+1.3),v=at(j+3.3);
        let edge=0,noise=0;
        for(let k=0;k<3;k++){
          edge=Math.max(edge,Math.abs(px[l+k]-px[u+k]));
          noise=Math.max(noise,Math.abs(px[v+k]-px[u+k]));
        }
        // Prefer the outer boundary against smooth background over relief.
        const score=Math.min(100,edge)-.75*noise+.38*j;
        if(edge>18 && score>best){best=score;radius=j;}
      }
      if(radius)points.push([radius*c,radius*s,i]);
    }
    if(points.length<84)return null;
    let seed=372,best=null,score=0;
    const n=points.length;
    for(let trial=0;trial<180;trial++){
      let e=fit(trial===0?points:Array.from({length:5},(_,i)=>{
        seed=(Math.imul(seed,1664525)+1013904223)>>>0;
        return points[Math.floor(n*(i+seed/4294967296)/5)];
      }));
      for(let step=0;e && step<4;step++){
        const {x,y,r,minor,angle}=e,c=Math.cos(angle),s=Math.sin(angle);
        const band=[.085,.055,.036,.032][step];
        const good=points.filter(([u,v])=>Math.abs(Math.hypot(((u-x)*c+(v-y)*s)/r,
          ((v-y)*c-(u-x)*s)/minor)-1)<band);
        if(good.length<64)break;
        if(step<3){e=fit(good);continue;}
        if(Math.abs(x)+Math.hypot(r*c,minor*s)>w/2+1 ||
           Math.abs(y)+Math.hypot(r*s,minor*c)>h/2+1)break;
        if(new Set(good.map(p=>Math.floor(p[2]/15))).size<10)break;
        if(good.length>score){score=good.length;best={...e,x:x+w/2,y:y+h/2};}
      }
    }
    return score>=80?best:null;
  }
  const outlines=new WeakMap();
  function refined(img){
    const key=img.currentSrc || img.src;
    if(outlines.get(img)?.key===key && outlines.has(img))return outlines.get(img).value;
    const work=document.createElement('canvas'),scale=300/Math.max(img.naturalWidth,img.naturalHeight);
    work.width=Math.max(1,Math.round(img.naturalWidth*scale));
    work.height=Math.max(1,Math.round(img.naturalHeight*scale));
    work.getContext('2d').drawImage(img,0,0,work.width,work.height);
    const e=detect(work);
    const value=e && {...e,x:e.x/scale,y:e.y/scale,r:e.r/scale,minor:e.minor/scale};
    outlines.set(img,{key,value});
    return value;
  }
  window.euroRefined=refined;
  window.euroPrepare=(img,out,legacy=false,override=null)=>{
    const work=document.createElement('canvas');
    const scale=300/Math.max(img.naturalWidth,img.naturalHeight);
    work.width=Math.round(img.naturalWidth*scale);
    work.height=Math.round(img.naturalHeight*scale);
    const ctx=work.getContext('2d');
    ctx.fillStyle='white';ctx.fillRect(0,0,work.width,work.height);
    ctx.drawImage(img,0,0,work.width,work.height);
    const e=override || !legacy && (refined(img) || window.euroOutline(img) || window.euroOutline(img,true));
    const info=e ? {found:true,ready:true,x:e.x*scale,y:e.y*scale,a:e.r*scale,b:e.minor*scale,angle:e.angle} : inspect(work);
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
