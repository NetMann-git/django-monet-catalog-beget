// Reference-space registration. No expected ID, denomination or country is used.
(() => {
  const N=320,H=N/2, R=148, rad=Math.PI/180;
  // Search outside the initial fit as well. A bright rim against a pale
  // background can cause the first ellipse to follow the inner ring.
  function recenter(img,e){
    if(!window.euroFitRim)return e;
    const c=document.createElement('canvas'),s=640/Math.max(img.naturalWidth,img.naturalHeight);
    const w=c.width=Math.round(img.naturalWidth*s),h=c.height=Math.round(img.naturalHeight*s);
    const ctx=c.getContext('2d');ctx.drawImage(img,0,0,w,h);
    const data=ctx.getImageData(0,0,w,h).data;
    const pts=[],factor=100/e.r;
    for(let i=0;i<240;i++){
      const a=i*Math.PI/120,u=Math.cos(a),v=Math.sin(a);
      const radius=1/Math.hypot(Math.cos(a-e.angle)/e.r,Math.sin(a-e.angle)/e.minor);
      const sample=r=>{
        const x=Math.floor(e.x*s+r*u),y=Math.floor(e.y*s+r*v);
        if(x<0||y<0||x>=w||y>=h)return NaN;
        const j=(y*w+x)*4;
        return (data[j]+2*data[j+1]+data[j+2])/4;
      };
      for(let r=radius*s*1.29;r>=radius*s*.83;r--){
        const edge=Math.abs(sample(r-1)-sample(r+1));
        if(edge>24 && Math.abs(sample(r+1)-sample(r+4))<22){
          pts.push([r*u*factor/s,r*v*factor/s]);break;
        }
      }
    }
    let keep=pts,fit;
    for(const band of [.07,.04,.021,.015]){
      if(keep.length<155)return e;
      fit=window.euroFitRim(keep);
      if(!fit)return e;
      const a=Math.cos(fit.angle),b=Math.sin(fit.angle);
      keep=pts.filter(([x,y])=>Math.abs(1-Math.hypot(((x-fit.x)*a+(y-fit.y)*b)/fit.r,
        ((y-fit.y)*a-(x-fit.x)*b)/fit.minor))<band);
    }
    if(keep.length<155 || fit.r<93 || fit.r>123 || Math.hypot(fit.x,fit.y)>18)return e;
    return {x:e.x+fit.x/factor,y:e.y+fit.y/factor,angle:fit.angle,r:fit.r/factor,minor:fit.minor/factor};
  }
  function surface(){
    const a=document.createElement('canvas');
    a.width=a.height=N;
    return a;
  }
  function frame(img,e,query=false){
    const c=surface(),ctx=c.getContext('2d');
    ctx.fillStyle='#eee';ctx.fillRect(0,0,N,N);
    ctx.translate(H,H);
    ctx.beginPath();ctx.arc(0,0,query?H:R,0,Math.PI*2);ctx.clip();
    ctx.rotate(e.angle);ctx.scale(R/e.r,R/e.minor);ctx.rotate(-e.angle);
    ctx.drawImage(img,-e.x,-e.y);
    const pixels=ctx.getImageData(0,0,N,N).data;
    const gray=new Float32Array(N*N),sum=new Float64Array((N+1)**2);
    const detail=new Float32Array(N*N),smooth=new Float32Array(N*N);
    for(let i=0;i<gray.length;i++){
      const k=i+1+N+1+Math.floor(i/N);
      gray[i]=(pixels[4*i]+2*pixels[4*i+1]+pixels[4*i+2])/4;
      sum[k]=gray[i]+sum[k-1]+sum[k-N-1]-sum[k-N-2];
    }
    function mean(k,r){
      const a=k-r*(N+2),b=k+(r+1)*(N+2),w=2*r+1;
      return (sum[a]+sum[b]-sum[a+w]-sum[b-w])/(w*w);
    }
    for(let y=12;y<N-12;y++)for(let x=12;x<N-12;x++){
      const i=x+y*N,k=i+y,local=mean(k,12);
      smooth[i]=Math.tanh((mean(k,3)-local)/17);
      detail[i]=Math.tanh((mean(k,1)-mean(k,7))/15);
    }
    return {c,detail,smooth,gray};
  }
  // Map a reference pixel back onto the normalised query. Symmetric
  // stretch and shear account for residual foreshortening.
  function matrix([angle,scale,dx,dy,tilt,shear]){
    const c=Math.cos(angle*rad),s=Math.sin(angle*rad);
    return [c*(scale+tilt)-s*shear,s*(scale+tilt)+c*shear,
      c*shear-s*(scale-tilt),s*shear+c*(scale-tilt),dx,dy];
  }
  function interpolate(buf,x,y){
    if(x<0||y<0||x>=N-1||y>=N-1)return 0;
    const u=x|0,v=y|0,k=u+N*v;
    x-=u;y-=v;
    return (buf[k]*(1-x)+buf[k+1]*x)*(1-y)+(buf[k+N]*(1-x)+buf[k+N+1]*x)*y;
  }
  function optimise(query,ref){
    // Identical sampling mask for every candidate. Exclude the shared rim.
    function score(p,stride,fine){
      const [a,b,c,d,tx,ty]=matrix(p);
      const q=fine?query.detail:query.smooth,r=fine?ref.detail:ref.smooth;
      let cross=0,xx=0,yy=0;
      for(let y=-130;y<=130;y+=stride)for(let x=-130;x<=130;x+=stride){
        if(x*x+y*y>16900)continue;
        const u=interpolate(q,H+tx+a*x+c*y,H+ty+b*x+d*y);
        const v=r[(y+H)*N+x+H];
        cross+=u*v;xx+=u*u;yy+=v*v;
      }
      return cross/Math.sqrt(xx*yy+1e-8);
    }
    const seeds=[];
    for(let angle=0;angle<360;angle+=3){
      const p=[angle,1,0,0,0,0];
      seeds.push({p,v:score(p,7,false)});
    }
    seeds.sort((a,b)=>b.v-a.v);
    const starts=[];
    for(const {p} of seeds){
      if(starts.every(q=>Math.abs(p[0]-q[0])>9 && Math.abs(p[0]-q[0])<351))starts.push(p);
      if(starts.length===3)break;
    }
    let best=-Infinity,pose;
    const bounds=[Infinity,.125,20,20,.075,.075];
    for(let p of starts){
      for(const [step,stride,fine] of [[2,6,false],[1,5,false],[.5,4,true],[.25,3,true]]){
        let v=score(p,stride,fine);
        for(let repeat=0;repeat<4;repeat++){
          const old=v;
          for(let k=0;k<6;k++){
            const jump=step*[1,.016,1.4,1.4,.013,.013][k],base=p[k];
            for(const sign of [-1,1]){
              const q=p.slice();q[k]=base+sign*jump;
              if(Math.abs(q[k]-(k===1?1:0))>bounds[k])continue;
              const next=score(q,stride,fine);
              if(next>v){p=q;v=next;}
            }
          }
          if(old===v)break;
        }
      }
      const v=.65*score(p,1,true)+.35*score(p,1,false);
      if(v>best){best=v;pose=p;}
    }
    return {pose,similarity:best};
  }
  // Compare fixed annuli after alignment. Trim local extremes from glare and shadows.
  function zones380(query,ref,pose){
    const [a,b,c,d,tx,ty]=matrix(pose);
    const blocks=Array.from({length:36},()=>[0,0,0,0]);
    for(let y=-146;y<=146;y++)for(let x=-146;x<=146;x++){
      const r=x*x+y*y;
      if(r>146*146)continue;
      const X=H+tx+a*x+c*y,Y=H+ty+b*x+d*y;
      if(X<12||Y<12||X>=N-13||Y>=N-13)continue;
      const zone=r<98*98?0:r<134*134?1:2;
      const section=Math.floor((Math.atan2(y,x)+Math.PI)*6/Math.PI)%12;
      const bucket=blocks[12*zone+section];
      const u=interpolate(query.detail,X,Y),v=ref.detail[(y+H)*N+x+H];
      bucket[0]+=u*v;bucket[1]+=u*u;bucket[2]+=v*v;bucket[3]++;
    }
    function band(start){
      const samples=blocks.slice(start,start+12).filter(p=>p[3]>160 && p[1]*p[2]>.01)
        .map(p=>p[0]/Math.sqrt(p[1]*p[2])).sort((x,y)=>x-y);
      if(samples.length<7)return null;
      const mid=samples.slice(1,-1);
      return mid.reduce((x,y)=>x+y,0)/mid.length;
    }
    return {center:band(0),outer:band(12),rim:band(24)};
  }
  function render(query,reference,pose){
    const aligned=surface(),map=surface(),ctx=aligned.getContext('2d'),heat=map.getContext('2d');
    const [a,b,c,d,x,y]=matrix(pose),det=a*d-b*c;
    ctx.fillStyle='#eee';ctx.fillRect(0,0,N,N);
    ctx.translate(H,H);ctx.beginPath();ctx.arc(0,0,R,0,2*Math.PI);ctx.clip();
    ctx.transform(d/det,-b/det,-c/det,a/det,0,0);
    ctx.drawImage(query.c,-H-x,-H-y);
    const data=heat.createImageData(N,N);
    for(let j=0;j<N*N;j++){
      const u=j%N-H,v=Math.floor(j/N)-H;
      const diff=Math.min(1,Math.abs(reference.detail[j]-
        interpolate(query.detail,H+x+a*u+c*v,H+y+b*u+d*v))*.9);
      data.data.set(u*u+v*v<=16900?[24+230*diff,48+90*diff,83-54*diff,255]:[235,238,240,255],4*j);
    }
    heat.putImageData(data,0,0);
    const jpg=c=>c.toDataURL('image/jpeg',.92).split(',')[1];
    return {aligned:jpg(aligned),reference:jpg(reference.c),map:jpg(map)};
  }
  async function load(row){
    const url=new URL(row.url,location.href);
    if(url.origin!==location.origin)throw Error('origin');
    return url.href;
  }
  window.euroFrame378=(img,e)=>frame(img,recenter(img,e),true);
  window.euroRegister=async(img,ellipse,scores,fetchRef=load,archive=false,active=()=>true,defer=false,zones=false)=>{
    if(!ellipse)return [];
    const refined=recenter(img,ellipse);
    const query=frame(img,refined,true),items=scores.slice(0,8),results=[];
    const photos=items.map(async item=>{
      let timeout;
      try{
        const ref=new Image();
        ref.src=await fetchRef(item.row);
        await Promise.race([ref.decode(),new Promise((_,reject)=>{
          timeout=setTimeout(()=>reject(Error('timeout')),6000);
        })]);
        return ref;
      }catch{return null;}
      finally{clearTimeout(timeout);}
    });
    for(const [idx,item] of items.entries()){
      if(!active())return [];
      const rec={id:item.row.id,place:idx+1,base:item.rank,bonus:0};
      results.push(rec);
      try{
        const ref=await photos[idx];
        if(!active())return [];
        if(!ref)throw Error('missing');
        const r=Math.min(ref.naturalWidth,ref.naturalHeight)/2;
        if(r<55)throw Error('small');
        const target=frame(ref,{x:ref.naturalWidth/2,y:ref.naturalHeight/2,r,minor:r,angle:0});
        const fit=optimise(query,target);
        const [angle,scale,x,y,tilt,shear]=fit.pose;
        Object.assign(rec,{angle:(360-angle%360)%360,scale:1/scale,x,y,tilt,shear,similarity:fit.similarity});
        if(zones)rec.zones380=()=>zones380(query,target,fit.pose);
        if(defer)rec.preview=()=>render(query,target,fit.pose);
        else if(archive)Object.assign(rec,render(query,target,fit.pose));
      }catch{rec.unavailable=true;}
      await new Promise(resolve=>setTimeout(resolve,0));
    }
    // Preserve 374 when the group is incomplete or there is no convincing match.
    if(results.length>=2 && results.every(r=>!r.unavailable)){
      for(const [i,r] of results.entries()){
        r.bonus=Math.min(.48,Math.max(0,r.similarity-.26)*.88);
        items[i].rank+=r.bonus;
      }
      scores.sort((a,b)=>b.rank-a.rank);
    }
    for(const r of results)r.final=scores.findIndex(p=>p.row.id===r.id)+1;
    return results.sort((a,b)=>a.final-b.final);
  };
})();

// Re-rank only the registered shortlist. Labels and the answer key are never inputs.
window.euroRank376 = matches => {
  const valid=matches.length>=2 && matches.every(m=>!m.unavailable &&
    Number.isFinite(m.similarity) && Number.isFinite(m.base));
  const ordered=valid?matches.map(m=>m.similarity).sort((a,b)=>b-a):[];
  const best=ordered[0]??0, gap=valid?best-ordered[1]:0;
  const weight=!valid?0:best<.4 ? .10 : best<.6 ? .30 : best<.75 ? .50 : best<=.9 ? .70 : .85;
  // Close correlations are weaker evidence, even if both are high.
  const effective=weight*Math.min(1,Math.max(0,gap/.15));
  const rows=matches.map(m=>{
    const sim=valid?m.similarity:0;
    const bonus=valid ? .88*Math.max(0,sim-.26):0;
    const mix=w=>(1-w)*m.base+w*sim;
    return {id:m.id,place:m.place,points:{original:m.base+Math.min(.48,bonus),
      uncapped:m.base+bonus,adaptive:mix(weight),margin:mix(effective)},ranks:{}};
  });
  const orders={};
  for(const key of ['original','uncapped','adaptive','margin']){
    const sorted=rows.slice().sort((a,b)=>b.points[key]-a.points[key]||a.place-b.place);
    orders[key]=sorted.map((r,i)=>{r.ranks[key]=i+1;return r.id;});
  }
  return {rows,orders,best,gap,weight,effective,valid};
};
