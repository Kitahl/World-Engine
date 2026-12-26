const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const raw=fs.readFileSync(__dirname+'/night.html','utf8').split('<script>')[1].split('</script>')[0];
const data=JSON.parse(fs.readFileSync(__dirname+'/after.json','utf8'));
const context=new Proxy({createRadialGradient(){return {addColorStop(){}}}},{get(o,k){return o[k]??(()=>{})}});
const ui={};function mock(){return {getContext:()=>context,setAttribute(){},click(){if(!this.disabled)this.onclick()},getBoundingClientRect:()=>({left:0,top:0,width:1536,height:864})}}
const box={data0:data,assert,console,document:{getElementById:k=>ui[k]??=mock(),createElement:mock},addEventListener(){},matchMedia(){return {matches:false}},setInterval(){}};
const tests=() => {
 let n=0;
 const hit=(x,y)=>anchors[at({clientX:(x*X-camera.x)*camera.z,clientY:(y*Y-camera.y)*camera.z})]?.name;
 const original=JSON.stringify(data);
 for(let s=0;s<12;s++){
  const [l,r]=crossing();
  for(let y=56;y<=67;y++){assert(l<banks(y)[0]);assert(r>banks(y)[1]);n++}
  for(let x=l;x<=r;x++){
   let k=(x-l)/(r-l),b=58+floor(3*(2*k-1)**2);
   for(let j=-3;j<=6;j++)assert.equal(mask[(b+j)*C+x],0)
  }
  assert(glints.every(([x,y])=>mask[y*C+x]));
  assert.equal(hit(154,64),'Traveller');
  assert.equal(hit(131,93),'Riverside mill');
  assert.equal(hit((l+r)/2,60),'Cedar crossing');
  for(let i=0;i<anchors.length;i++){
   let a=anchors[i];assert.equal(hit(a.fx,a.fy),a.name);
   choose(i);$('zoom').click();assert.equal(hit(a.fx,a.fy),a.name);$('zoom').click()
  }
  $('rain').click();$('lamps').click();$('season').click();$('seed').click();
 }
 const count=anchors.length;
 $('build').click();assert.equal(anchors[selected].name,'New workshop');
 assert.equal(anchors.length,count);assert($('build').disabled);assert.equal(hit(225,76),'New workshop');
 $('scene').click();assert.equal(anchors.length,1);assert.equal(anchors[0].name,'Modest Home');
 $('zoom').click();assert(near);$('scene').click();assert(!near);
 assert.equal(JSON.stringify(data),original);assert.equal(anchors.length,count);
 console.log('Passed',n,'bank cases, 12 variants x',count,'landmarks, zoom, mask, construction, read-only scene, no record mutation')
};
vm.runInNewContext(raw.replace('__SCENE__','data0').replace('__REF__','{}')+'\n('+tests.toString()+')()',box)
