"""Offline registration test with a known angle, scale and decoy."""
from pathlib import Path
from playwright.sync_api import sync_playwright


def main():
    js = Path(__file__).resolve().parents[1] / 'apps/products/static/products/js'
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        page.add_script_tag(path=str(js / 'euro-register.js'))
        result = page.evaluate("""async ()=>{
          function picture(seed,angle,scale){
            const canvas=document.createElement('canvas');
            canvas.width=canvas.height=420;
            const c=canvas.getContext('2d');
            c.translate(210,210);c.rotate(angle*Math.PI/180);c.scale(scale,scale);
            c.fillStyle='#beab7a';c.fillRect(-210,-210,420,420);
            for(let i=0;i<80;i++){
              c.beginPath();c.arc(138*Math.sin(i*seed),122*Math.cos(i*seed*.9),4+i%8,0,Math.PI*2);
              c.strokeStyle=i%2?'#664412':'#f6ead5';c.lineWidth=3;c.stroke();
            }
            return canvas.toDataURL();
          }
          const urls=[picture(17,0,1),picture(8,0,1)];
          const img=new Image();img.src=picture(8,73.25,.97);await img.decode();
          const e={x:210,y:210,angle:0,r:210,minor:210};
          const items=()=>[{row:{id:0},rank:.47},{row:{id:1},rank:.26}];
          const scores=items(),matches=await euroRegister(img,e,scores,r=>urls[r.id],true);
          const partial=items();
          await euroRegister(img,e,partial,r=>r.id?urls[r.id]:'data:,');
          return [scores[0].row.id,matches[0].angle,matches[0].similarity,
            partial[0].rank,partial[1].rank,!!matches[0].map];
        }""")
        print(result)
        assert result[0] == 1 and abs(result[1]-286.75)<=.5 and result[2]>.75
        assert result[3:] == [.47,.26,True]
        # Two leading correlations from the Vatican example, six weaker alternatives.
        group = [dict(id=1,place=1,base=.5134,similarity=.6987),
                 dict(id=2,place=4,base=.3643,similarity=.9678)]
        group.extend(dict(id=i+10,place=i,base=.2,similarity=.3) for i in (2,3,5,6,7,8))
        def compare():
            return page.evaluate('matches=>window.euroRank376(matches)', group)
        ranking = compare()
        assert ranking['orders']['original'][0] == 1
        assert all(ranking['orders'][key][0] == 2 for key in ('uncapped','adaptive','margin'))
        assert abs(ranking['rows'][1]['points']['margin']-.877275) < 1e-8
        group[0]['similarity'] = .9678
        assert compare()['effective'] == 0
        group[-1]['unavailable'] = True
        fallback = compare()
        assert not fallback['valid'] and all(ids[0] == 1 for ids in fallback['orders'].values())
        # Exercise all 64 positions with controlled registration results.
        source = (js / 'euro-match.js').read_text('utf8')
        search = source[source.index('  async function expand377'):source.index('  function confidence')]
        page.add_script_tag(content=search)
        checks = page.evaluate("""async ()=>{
          window.refine=p=>{p.score=p.rank;};
          window.rankDenominations=()=>{};
          const run=async(winner,audit,missing=-1)=>{
            const calls=new Set();
            const all=Array.from({length:80},(_,id)=>({row:{id},rank:.35-id*.001}));
            window.euroRegister=async(img,e,batch)=>batch.map(({row},i)=>{
              if(calls.has(row.id))throw Error('repeated fit');
              calls.add(row.id);
              return {place:i+1,similarity:row.id===winner ? .96 : .45,unavailable:row.id===missing};
            });
            const {selected,stages}=await expand377(null,{},all.slice(0,32),all,null,null,audit);
            return [selected.limit,selected.items[0].row.id,calls.size,stages.length];
          };
          return [await run(7,false),await run(12,false),await run(24,false),
            await run(62,false),await run(7,true),await run(12,true,11),await run(75,true)];
        }""")
        assert checks == [[8,7,8,1],[16,12,16,2],[32,24,32,3],[64,62,64,4],
                          [8,7,64,4],[8,0,64,4],[64,0,64,4]], checks
        browser.close()


if __name__ == '__main__':
    main()
