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
        browser.close()


if __name__ == '__main__':
    main()
