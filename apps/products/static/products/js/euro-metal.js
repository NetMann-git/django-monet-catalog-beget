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

  // Resample the two rims in ellipse coordinates, retaining subpixel positions.
  function rimProfile(img,o){
    const n=1440,tau=2*Math.PI;
    const canvas=document.createElement('canvas'),s=Math.min(1,1024/Math.max(img.naturalWidth,img.naturalHeight));
    const w=canvas.width=Math.round(img.naturalWidth*s),h=canvas.height=Math.round(img.naturalHeight*s);
    if(o.minor*s<70)return null;
    const ctx=canvas.getContext('2d');
    ctx.drawImage(img,0,0,w,h);
    const px=ctx.getImageData(0,0,w,h).data;
    const light=i=>(px[i]+2*px[i+1]+px[i+2])/4;
    function sample(x,y){
      if(x<0||y<0||x>=w-1||y>=h-1)return NaN;
      const i=4*(Math.floor(x)+w*Math.floor(y)),j=i+4*w;
      x%=1;y%=1;
      return (1-y)*((1-x)*light(i)+x*light(i+4))+y*((1-x)*light(j)+x*light(j+4));
    }
    const a=Math.cos(o.angle),b=Math.sin(o.angle),outer=[],inner=[];
    const row=new Float32Array(81);
    for(let i=0;i<n;i++){
      const u=o.r*Math.cos(tau*i/n),v=o.minor*Math.sin(tau*i/n);
      const dx=u*a-v*b,dy=u*b+v*a;
      for(let j=0;j<=80;j++){
        const r=.87+j/400;
        row[j]=sample((o.x+r*dx)*s-.5,(o.y+r*dy)*s-.5);
      }
      let g=12,l=9,p=0,q=0;
      for(let j=8;j<=71;j++){
        const edge=Math.min(100,Math.abs(row[j-4]-row[j+4]))-.85*Math.abs(j-52)+.25*(j-52);
        if(edge>g){g=edge;p=.87+j/400;}
        const lip=Math.min(row[j-8],row[j+8])-row[j]-.3*Math.abs(j-37);
        if(j<=52 && lip>l){l=lip;q=.87+j/400;}
      }
      outer.push(p);inner.push(q);
    }
    function evaluate(edge,inside){
      const at=i=>edge[(i+n)%n];
      const profile=edge.map((_,i)=>{
        let mid=0,left=0,right=0,m=0,k=0,j=0;
        for(let d=-5;d<=5;d++)if(at(i+d)){mid+=at(i+d);m++;}
        for(let d=45;d<=79;d+=2){
          if(at(i-d)){left+=at(i-d);k++;}
          if(at(i+d)){right+=at(i+d);j++;}
        }
        return m>=6 && k>=7 && j>=7 ? Math.max(0,Math.min(.055,(left/k+right/j)/2-mid/m-.002)) : 0;
      });
      const total=profile.reduce((a,b)=>a+b,0);
      function harmonic(f){
        let x=0,y=0;
        for(let i=0;i<n;i++){x+=profile[i]*Math.cos(tau*f*i/n);y+=profile[i]*Math.sin(tau*f*i/n);}
        return Math.hypot(x,y)/(total||1);
      }
      const power=harmonic(7),rival=Math.max(...[4,5,6,8,9,10,12].map(harmonic));
      let peaks=[],quality=0;
      for(let phase=0;phase<n/7;phase+=2){
        const hits=[];
        let sum=0;
        for(let j=0;j<7;j++){
          const i=Math.round(phase+j*n/7);
          let best=0,pos=0;
          for(let d=-13;d<=13;d++){
            const t=(i+d+n)%n;
            const score=(profile[(t+n-6)%n]+2*profile[t]+profile[(t+6)%n])/4;
            if(score>best){best=score;pos=t;}
          }
          if(best>.011){hits.push(pos);sum+=Math.min(.028,best);}
        }
        if(sum>quality){quality=sum;peaks=hits;}
      }
      const count=edge.filter(Boolean).length;
      const confirmed=count>n*.60 && (peaks.length>=6 || (peaks.length===5 && power>.54)) && power>.32 && power>rival*1.17 && quality>.077;
      return {edge,inside,profile,peaks,power,rival,count,confirmed,
        score:Number(confirmed)+power-rival+quality};
    }
    const first=evaluate(outer,false),second=evaluate(inner,true);
    return second.score>first.score && second.count>n*.6 ? second : first;
  }
  window.euroMetal=(img,trace,legacy=false,dense=!legacy)=>{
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
      const rim=dense && rimProfile(img,o);
      if(rim){
        cuts=rim.confirmed;
        if(trace)Object.assign(trace,{dense:rim,edge:rim.edge,peaks:rim.peaks,innerLip:rim.inside});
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
        if(cuts && !rim) return empty;
        if(cuts && trace)trace.conflict=true;
        return gap>0 ? result('Биметалл · золотистый центр и светлое кольцо · вероятно, 2 евро',[200],.105)
                     : result('Биметалл · светлый центр и золотистое кольцо · вероятно, 1 евро',[100],.105);
      }
      if(rim && cuts){
        const gold=Math.min(inner,outer)>.075 && Math.abs(gap)<.085;
        const color=gold ? .042:0;
        const form=gold ? .126:.075;
        return {text:'Семь выемок по краю · вероятно, 20 центов',
          shape:unit=>Number(unit)===20?form:0,
          bonus:unit=>([10,20,50].includes(Number(unit))?color:0)+(Number(unit)===20?form:0)};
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

// Both comparisons and the public finder consume the same two measurements.
// Never pass labels, expected identifiers or the expected unit to this function.
window.euroJoint = img => {
  const coarse={},fine={};
  const a=window.euroMetal(img,coarse,false,false);
  const b=window.euroMetal(img,fine,false,true);
  const d=fine.dense;
  const gold=b.bonus(10)>0 || a.bonus(10)>0 ||
    (fine.inner>.08 && fine.outer>.08 && Math.abs(fine.gap)<.075 && !b.bonus(1));
  const lowColor=fine.valid<95;
  const agreed=coarse.cuts && d?.confirmed;
  const blocked=fine.bimetal || coarse.bimetal || fine.failed || coarse.failed ||
    (lowColor ? !agreed : !gold);
  const count=coarse.peaks?.length||0;
  let strength=0,reason='Нет согласованного признака семи выемок';
  if(blocked)reason='Цвет, биметалл или качество измерений не позволяют уточнить номинал';
  else if(lowColor){strength=.75;reason='Оба профиля согласны, цвет недостаточно надёжен';}
  else if(agreed){strength=1;reason='Оба профиля подтверждают семь выемок';}
  else if(d?.confirmed){strength=.88;reason='Плотный профиль подтверждает семь выемок';}
  else if(coarse.cuts && (!d || (d.peaks.length>=4 && d.power>d.rival))){
    strength=d && d.power>.25 ? .68 : .47;
    reason='Выемки лучше видны на исходном профиле';
  } else if(d && d.count>=1008 && d.peaks.length>=4 && count>=3 && d.power>=.18){
    strength=d.power>d.rival ? .44 : .22;
    reason='Частичное совпадение обоих профилей';
  }
  const cuts=strength>=.47;
  const shape=unit=>Number(unit)===20 ? .14*strength : 0;
  const bonus=unit=>blocked ? (fine.cuts && !fine.bimetal ? 0 : b.bonus(unit)) :
    (!lowColor && [10,20,50].includes(Number(unit)) ? .042 : 0)+shape(unit);
  const text=blocked ? (fine.cuts && !fine.bimetal ? reason : b.text) : cuts ? 'Форма края указывает на 20 центов' :
    'Золотистый оттенок · возможны 10, 20 или 50 центов';
  return {coarse,fine,a,b,bonus,shape,cuts,text,strength,reason};
};
