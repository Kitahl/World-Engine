from pathlib import Path
here=Path(__file__).resolve().parent
page=(here.parents[1]/'deliverables'/'World_Engine_Lantern_Study.html').read_text(encoding='utf8')
# A copy with assertions. No changes to the final file.
checks="""
let passed=[];
function expect(v,n){if(!v)throw new Error(n);passed.push(n)}
try{
 expect(phase()===1&&el('heading').innerText==='Modest Home','after');
 el('then').click();expect(phase()===0&&el('stamp').innerText.includes('9 parcels'),'before');
 el('atlas').click();expect(!el('base').hidden&&el('study').hidden,'glyphs');
 el('now').click();expect(phase()===1,'toggle original');
 el('idea').click();expect(el('base').hidden&&!el('study').hidden,'concept');
 dispatchEvent(new KeyboardEvent('keydown',{code:'KeyC'}));expect(phase()===0,'hold');
 dispatchEvent(new KeyboardEvent('keyup',{code:'KeyC'}));expect(phase()===1,'release');
 dispatchEvent(new KeyboardEvent('keydown',{code:'ArrowLeft'}));expect(phase()===0,'left');
 dispatchEvent(new KeyboardEvent('keydown',{code:'ArrowRight'}));expect(phase()===1,'right');
 el('rain').click();expect(rain&&el('hit').innerText==='Roof + ground','rain');
 el('rain').click();expect(!rain&&!frame,'paused');
 const saved=tap;let strikes=[],hard=0,soft=0;
 tap=(h,x)=>{strikes.push(x);if(h)hard++;else soft++;saved(h,x)};
 audio=new AudioContext();sound=true;rain=true;
 for(let n=0;n<2;n++){hard=soft=0;for(stamp=0;stamp<2000;stamp+=50)house(obs[n],stamp+50);
 expect(soft>0&&(n?hard>0:!hard),'contacts'+n+'_'+hard+'_'+soft)}
 sound=rain=false;audio.close();
 draw();expect(document.body.scrollWidth<=innerWidth,'page fits');
 document.title='PASS '+passed.join(' ');
}catch(err){document.title='FAIL '+err+' after '+passed.join(' ')}
"""
(here/'check.html').write_text(page.replace('</script>',checks+'</script>'),encoding='utf8')
