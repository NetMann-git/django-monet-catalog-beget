// Soft denomination evidence. Never remove a candidate based on colour alone.
(() => {
  const median = a => a.slice().sort((x,y)=>x-y)[a.length>>1];
  const empty = {text:'Металл и край не определены. Снимите монету целиком на ровном фоне.', bonus:()=>0};
  function result(text, units, weight) {
    return {text, bonus:unit=>units.includes(Number(unit)) ? weight : 0};
  }
  function scallops(edge, trace, modern, lip=false) {
    if(trace) trace.samples=edge.filter(Boolean).length;
    // Seven equally spaced dips in the ellipse-normalized outline, any phase.
    if(edge.filter(Boolean).length<(lip ? 90 : modern?150:185)) return false;
    const profile=edge.map((r,i)=>{
      const local=[];
      for(let j=-10;j<=10;j++) if(edge[(i+j+210)%210]) local.push(edge[(i+j+210)%210]);
      return r ? Math.min(.09,Math.max(0,median(local)-r)) : 0;
    });
    let best=0, peaks=[];
    for(let phase=0;phase<30;phase++){
      const hits=[];
      for(let j=0;j<7;j++){
        const i=phase+30*j;
        const peak=Math.max(...[-2,-1,0,1,2].map(d=>profile[(i+d+210)%210]));
        const side=(profile[(i+9)%210]+profile[(i+201)%210])/2;
        if(peak-side>(modern ? .015 : .021)) hits.push([-2,-1,0,1,2].map(d=>(i+d+210)%210).find(k=>profile[k]===peak));
      }
      if(hits.length>best){best=hits.length;peaks=hits;}
    }
    const total=profile.reduce((a,b)=>a+b,0);
    let x=0,y=0;
    profile.forEach((v,i)=>{x+=v*Math.cos(i*Math.PI/15);y+=v*Math.sin(i*Math.PI/15);});
    if(trace) Object.assign(trace,{peaks,edge,periodicity:total ? Math.hypot(x,y)/total : 0});
    if(modern)return best>=5 && total>.18 && Math.hypot(x,y)>.46*total;
    return best>=6 && total>.38 && Math.hypot(x,y)>.43*total;
  }

  window.euroMetal=(img,trace,legacy=false)=>{
    try {
      const improved=!legacy && window.euroRefined(img);
      const initial=improved || window.euroOutline(img);
      const o=initial || window.euroOutline(img,true);
      if(trace) Object.assign(trace,{o,improved:!!improved,corrected:!initial && !!o});
      if(!o || !o.minor || o.minor/o.r<(improved ? .56 : .66)) return empty;
      const canvas=document.createElement('canvas');
      const scale=480/Math.max(img.naturalWidth,img.naturalHeight);
      const w=canvas.width=Math.round(img.naturalWidth*scale), h=canvas.height=Math.round(img.naturalHeight*scale);
      const ctx=canvas.getContext('2d');
      ctx.drawImage(img,0,0,w,h);
      const px=ctx.getImageData(0,0,w,h).data;
      const c=Math.cos(o.angle), s=Math.sin(o.angle), edge=[], lips=[], center=[], ring=[], difference=[];
      const coreRGB=[], rimRGB=[];
      for(let i=0;i<210;i++){
        const a=i*Math.PI/105, u=o.r*Math.cos(a), v=o.minor*Math.sin(a);
        const point=t=>{
          const x=Math.round((o.x+t*(u*c-v*s))*scale), y=Math.round((o.y+t*(u*s+v*c))*scale);
          return x>=0 && y>=0 && x<w && y<h ? 4*(x+y*w) : -1;
        };
        let radius=0;
        const outside=point(1.09);
        if(outside>=0){
          for(let k=107;k>=88;k--){
            const j=point(k/100);
            if(Math.max(...[0,1,2].map(n=>Math.abs(px[j+n]-px[outside+n])))>36){
              radius=k/100;break;
            }
          }
        }
        if(improved){
          // Local gradient near the fitted rim avoids counting a soft shadow.
          let best=0;
          radius=0;
          for(let k=207;k>=181;k--){
            const j=point((k-2)/200),l=point((k+2)/200);
            if(j<0 || l<0)continue;
            const contrast=Math.max(...[0,1,2].map(n=>Math.abs(px[j+n]-px[l+n])));
            const score=Math.min(95,contrast)-1.4*Math.abs(k-200)+.65*(k-200);
            if(contrast>=16 && score>best){radius=k/200;best=score;}
          }
        }
        if(improved){
          // A circular catalogue cutout can hide the silhouette. Track the
          // dark inner lip independently, with both neighbours in the frame.
          let lip=0,strength=10;
          const light=k=>{
            const j=point(k/200);
            return j<0?NaN:(px[j]+2*px[j+1]+px[j+2])/4;
          };
          for(let k=199;k>=179;k--){
            const l=light(k),contrast=Math.min(light(k-4)-l,light(k+4)-l);
            if(contrast>strength){strength=contrast;lip=k/200;}
          }
          lips.push(lip);
        }
        edge.push(radius);
        const color=(radii,zone)=>{
          const yellow=[],red=[];
          for(const t of radii){
            const j=point(t);
            if(j<0)continue;
            const r=px[j],g=px[j+1],b=px[j+2], light=(r+g+b)/3;
            if(light<45 || light>235 || Math.max(r,g,b)>250)continue;
            if(trace) zone.push([r,g,b]);
            yellow.push(((r+g)/2-b)/light);
            red.push((r-g)/light);
          }
          return yellow.length>=3 ? [median(yellow),median(red)] : null;
        };
        const core=color([.22,.31,.4,.49,.56,.61],coreRGB), rim=color([.785,.807,.83,.85,.87,.89],rimRGB);
        if(core && rim){
          center.push(core); ring.push(rim); difference.push(core[0]-rim[0]);
        }
      }
      let cuts=scallops(edge,trace,!!improved);
      if(improved && !cuts){
        const lip={};
        const ok=scallops(lips,lip,true,true);
        if(ok){
          cuts=true;
          if(trace)Object.assign(trace,lip,{samples:trace.samples,innerLip:true});
        }
      }
      if(trace){
        const rgb=values=>values.length ? [0,1,2].map(k=>median(values.map(v=>v[k]))) : null;
        Object.assign(trace,{cuts,valid:center.length,core:rgb(coreRGB),rim:rgb(rimRGB)});
      }
      if(center.length<95) return cuts ? result('Семь выемок по краю · вероятно, 20 центов',[20],.105) : empty;
      const inner=median(center.map(x=>x[0])), outer=median(ring.map(x=>x[0]));
      const gap=median(difference);
      const agreement=difference.filter(d=>Math.sign(gap)*d>.042).length/center.length;
      if(trace)Object.assign(trace,{gap,agreement,inner,outer,bimetal:Math.abs(gap)>.068 && agreement>.68 && Math.max(inner,outer)>.075});
      if(Math.abs(gap)>.068 && agreement>.68 && Math.max(inner,outer)>.075){
        if(cuts) return empty;
        return gap>0 ? result('Биметалл · золотистый центр и светлое кольцо · вероятно, 2 евро',[200],.105)
                     : result('Биметалл · светлый центр и золотистое кольцо · вероятно, 1 евро',[100],.105);
      }
      if(cuts) return result('Семь выемок по краю · вероятно, 20 центов',[20],.11);
      const red=median(center.concat(ring).map(x=>x[1]));
      if(Math.abs(gap)<.065 && Math.min(inner,outer)>.09){
        if(red>.145 && red>.54*inner) return result('Медный оттенок · возможны 1, 2 или 5 центов',[1,2,5],.034);
        if(red<.14 && red<.55*inner) return result('Золотистый оттенок · возможны 10, 20 или 50 центов',[10,20,50],.042);
      }
      return empty;
    } catch {if(trace)trace.failed=true;return empty;}
  };
})();
