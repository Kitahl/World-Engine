// Count distinct roofs competing for a single stored rain contact per column.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const read=f=>fs.readFileSync(__dirname+'/prototype/'+f,'utf8');
const draws=new Proxy({createRadialGradient(){return {addColorStop(){}}}},{get:(o,k)=>o[k]??(()=>{})});
const mock=()=>({getContext:()=>draws,setAttribute(){}});
const context={document:{getElementById:mock,createElement:mock},addEventListener(){},matchMedia(){return {matches:false}},setInterval(){},console,assert};
let js=read('night.html').split('<script>')[1].split('</script>')[0];
const mark='cover[x+i]=min(cover[x+i],peak+j);';
assert.equal(js.split(mark).length,2);
js=js.replace('__SCENE__',read('after.json')).replace('__REF__','{}')
     .replace(mark,'{'+mark+' surfaces[x+i].add(y); }');
const audit=()=>{
 let extra=0,total=0,stacked=0,wet=0;
 for(let x=0;x<C;x++){
   const n=surfaces[x].size;if(!n)continue;
   total+=n;if(n>1)stacked++;
   extra+=n-1;
   for(let y=cover[x]+1;y<R;y++)if(mask[y*C+x])wet++;
 }
 console.log(JSON.stringify({built,roofColumnPairs:total,stackedColumns:stacked,additionalRoofColumnPairs:extra,waterMaskCellsBelowFirstRoof:wet}));
 assert(stacked>0 && extra>0);
};
vm.runInNewContext('let surfaces=Array.from({length:256},()=>new Set());\n'+js+
 '\nconst audit='+audit.toString()+';audit();built=true;surfaces.forEach(s=>s.clear());rebuild();audit();',context);
