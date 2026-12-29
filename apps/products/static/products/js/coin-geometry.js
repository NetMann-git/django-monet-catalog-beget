// Geometry in original image pixels. No denomination, catalog or model inputs.
(() => {
  const rays=Array.from({length:144},(_,i)=>[Math.cos(i*Math.PI/72),Math.sin(i*Math.PI/72)]);
  function radius(e,u,v){
    const c=Math.cos(e.angle),s=Math.sin(e.angle);
    return 1/Math.hypot((u*c+v*s)/e.r,(v*c-u*s)/e.minor);
  }
  window.coinGeometry=(img,initial,fit,outline)=>{
    const canvas=document.createElement('canvas'),scale=480/Math.max(img.naturalWidth,img.naturalHeight);
    const w=canvas.width=Math.round(img.naturalWidth*scale),h=canvas.height=Math.round(img.naturalHeight*scale);
    const ctx=canvas.getContext('2d');
    ctx.drawImage(img,0,0,w,h);
    const pixels=ctx.getImageData(0,0,w,h).data;
    const pixel=(x,y)=>x<0||y<0||x>=w||y>=h?-1:4*(Math.floor(x)+w*Math.floor(y));
    function diff(a,b,color){
      if(a<0||b<0)return 0;
      const r=pixels[a]-pixels[b],g=pixels[a+1]-pixels[b+1],b1=pixels[a+2]-pixels[b+2];
      return color?Math.max(Math.abs(r),Math.abs(g),Math.abs(b1)):Math.abs(r+2*g+b1)/4;
    }
    const size=Math.min(w,h);
    const center={x:w/2,y:h/2,r:size*.36,minor:size*.36,angle:0};
    const resize=(e,k)=>({...e,x:e.x*k,y:e.y*k,r:e.r*k,minor:e.minor*k});
    const options=[];
    function add(name,e){
      if(!e||![e.x,e.y,e.r,e.minor,e.angle].every(Number.isFinite)||
          e.r<size*.10||e.r>size*.76||e.minor<.5*e.r)return;
      // Reward continuous contrast along the boundary, penalise textured exterior.
      const sectors=new Float32Array(12);
      rays.forEach(([u,v],i)=>{
        const r=radius(e,u,v),at=t=>pixel(e.x+(r+t)*u,e.y+(r+t)*v);
        let edge=0;
        for(let t=-2;t<=2;t++)edge=Math.max(edge,diff(at(t-1.5),at(t+1.5),true));
        const outside=diff(at(6),at(10),true);
        sectors[Math.floor(i/12)]+=Math.min(1,edge/35)/(1+outside/32)/12;
      });
      const mean=sectors.reduce((a,b)=>a+b,0)/12;
      const quality=Math.round(100*(.75*mean+.25*sectors.filter(x=>x>.42).length/12));
      options.push({name,quality,e:resize(e,1/scale)});
    }
    function trace(seed,color){
      // Start outside the silhouette, avoiding the strongest inner ring.
      const pts=[],k=100/seed.r;
      for(const [u,v] of rays){
        const r=radius(seed,u,v);
        const at=t=>pixel(seed.x+t*u,seed.y+t*v);
        for(let t=Math.min(size*.68,r*1.43);t>r*.57;t--){
          const edge=diff(at(t-1.5),at(t+1.5),color);
          if(edge>(color?14:23)&&diff(at(t+3),at(t+7),color)<edge*.55){
            pts.push([t*u*k,t*v*k]);break;
          }
        }
      }
      let keep=pts,e;
      for(const band of [.15,.075,.04,.022,.018]){
        if(keep.length<70)return null;
        e=fit(keep);
        if(!e)return null;
        keep=pts.filter(([x,y])=>{
          const dx=x-e.x,dy=y-e.y;
          return Math.abs(Math.hypot((dx*Math.cos(e.angle)+dy*Math.sin(e.angle))/e.r,
            (dy*Math.cos(e.angle)-dx*Math.sin(e.angle))/e.minor)-1)<band;
        });
      }
      return {...resize(e,1/k),x:seed.x+e.x/k,y:seed.y+e.y/k};
    }
    const original=initial&&resize(initial,scale);
    add('Исходный',original);
    add('Яркость',trace(center,false));
    add('Цвет',trace(center,true));
    if(original)add('Внешний край',trace(original,true));
    for(const light of [false,true]){
      const e=outline(img,light);
      if(e)add(light?'Коррекция света':'Силуэт',resize(e,scale));
    }
    add('Центральный круг',center);
    const same=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y)<a.r*.022 &&
      rays.filter((_,i)=>i%18===0).every(([u,v])=>Math.abs(radius(a,u,v)-radius(b,u,v))<a.r*.027);
    const choices=[];
    for(const o of options.slice().sort((a,b)=>b.quality-a.quality)){
      if(initial&&same(initial,o.e)||choices.some(t=>same(t.e,o.e)))continue;
      choices.push(o);
    }
    return {options,choices};
  };
})();
