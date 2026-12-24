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
            ([20], '#dbc465', None, 7), ([], '#bbbbbb', None, 0),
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
              const img=new Image();img.src=canvas.toDataURL();await img.decode();
              const trace={};const m=euroMetal(img,trace);
              return [m.text,[1,2,5,10,20,50,100,200].filter(n=>m.bonus(n)>0),Boolean(trace.cuts),trace.peaks?.length];
            }""", [color, center, cuts])
            print(result)
            assert result[1] == expected, expected
            assert result[2] == (cuts == 7)
            if cuts == 7:
                assert result[3] >= 5
        browser.close()


if __name__ == '__main__':
    main()
