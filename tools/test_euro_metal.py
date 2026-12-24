"""Offline geometry and colour regression tests. Run on the training PC."""
from pathlib import Path
from playwright.sync_api import sync_playwright


def main():
    js = Path(__file__).resolve().parents[1] / 'apps/products/static/products/js'
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        for script in ('euro-capture.js', 'euro-metal.js'):
            page.add_script_tag(path=str(js / script))
        for expected, color, center, cuts in [
            ([200], '#bbbbbb', '#dabb69', 0), ([100], '#dabb69', '#bbbbbb', 0),
            ([1, 2, 5], '#c57441', None, 0), ([10, 20, 50], '#dbc465', None, 0),
            ([20], '#dbc465', None, 7), ([20], '#dbc465', None, -7), ([], '#bbbbbb', None, 0),
            ([10, 20, 50], '#dbc465', None, 6)
        ]:
            result = page.evaluate("""async ([color,center,cuts])=>{
              const canvas=document.createElement('canvas');
              canvas.width=canvas.height=600;
              const ctx=canvas.getContext('2d');
              ctx.fillStyle='#252525';ctx.fillRect(0,0,600,600);
              ctx.translate(300,300);ctx.rotate(.31);ctx.scale(1,.86);
              function disk(x,y,r,fill){
                ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fillStyle=fill;ctx.fill();
              }
              disk(0,0,225,color);
              if(center) disk(0,0,160,center);
              for(let i=0;i<cuts;i++){
                const a=i*2*Math.PI/cuts;
                disk(243*Math.cos(a),243*Math.sin(a),30,'#252525');
              }
              if(cuts===-7){
                ctx.beginPath();
                for(let i=0;i<=720;i++){
                  const t=i*Math.PI/360;
                  const radius=216-8*Math.max(0,Math.cos(7*t))**2;
                  ctx.lineTo(radius*Math.cos(t),radius*Math.sin(t));
                }
                ctx.strokeStyle='#352715';ctx.lineWidth=4;ctx.stroke();
              }
              const img=new Image();img.src=canvas.toDataURL();await img.decode();
              const fit=euroRefined(img);
              if(!fit || Math.abs(fit.minor/fit.r-.86)>.025 || Math.abs(fit.r-225)>6)throw Error("Ellipse");
              const joint=euroJoint(img);
              if(joint.cuts!==(Math.abs(cuts)===7))throw Error("Combined profile");
              if(joint.cuts && !(joint.bonus(20)>joint.bonus(10)))throw Error("No joint bonus");
              const trace={};const m=euroMetal(img,trace);
              if(trace.dense?.profile.length!==1440)throw Error("Missing edge profile");
              if(Math.abs(cuts)===7 && !(m.bonus(20)>m.bonus(10) && m.bonus(20)>m.bonus(50)))throw Error("Denomination");
              return [m.text,[1,2,5,10,20,50,100,200].filter(n=>m.bonus(n)>0 && m.bonus(n)===Math.max(...[1,2,5,10,20,50,100,200].map(k=>m.bonus(k)))),Boolean(trace.cuts),trace.peaks?.length,Boolean(trace.innerLip)];
            }""", [color, center, cuts])
            print(result)
            assert result[1] == expected, expected
            assert result[2] == (abs(cuts) == 7)
            if cuts == -7:
                assert result[4]
            if abs(cuts) == 7:
                assert result[3] >= 5
        matcher = (js / 'euro-match.js').read_text('utf8')
        page.add_script_tag(content=matcher[matcher.index('  function rankDenominations'):matcher.index('  function confidence')])
        checks = page.evaluate("""()=>{
          function item(unit,country,title,score){
            return {row:{country,title:unit+' центов · '+title,unit},score,adjustment:0,material:0};
          }
          const items=[item(10,'A','Портрет',.47),item(20,'A','Портрет',.27),
                       item(20,'B','Портрет',.27),item(20,'A','Герб',.27)];
          rankDenominations(items,{strength:.88});
          return items.map(x=>x.family);
        }""")
        assert checks[1]>0 and checks[0]==checks[2]==checks[3]==0
        browser.close()


if __name__ == '__main__':
    main()
