// Isolated JavaScript control-logic test. This is not a browser/layout test.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const payload=JSON.parse(fs.readFileSync(0,'utf8'));
const elements=new Map();
function element(id){if(!elements.has(id)){let value='';elements.set(id,{get value(){return value;},set value(v){value=String(v);},checked:false,disabled:false,hidden:false,innerHTML:'',textContent:'',classList:{toggle(){},add(){},remove(){},contains(){return false;}},style:{},setAttribute(){},toggleAttribute(){},append(){},click(){}});}return elements.get(id);}
const sensors=[0,1,2,3].map(i=>({...element('sensor'+i),value:String(i),checked:false}));
const context={structuredClone,console,JSON,Number,Math,Array,Object,String,Error,Promise,Map,Set,
 document:{getElementById:element,querySelectorAll:selector=>selector==='.sensor'?sensors:selector==='.sensor:checked'?sensors.filter(s=>s.checked):[],body:element('body'),createElement:()=>element('created')},
 window:{addEventListener(){}},localStorage:{getItem(){return null;},setItem(){}},requestAnimationFrame(){},setTimeout(){return 0;},clearTimeout(){},location:{protocol:'http:',host:'127.0.0.1:8000'}};
vm.createContext(context);
let code=fs.readFileSync('tanksim/web/app.js','utf8');code=code.slice(0,code.lastIndexOf('(async()=>{try{const [c,p,s]'));
vm.runInContext(code,context);
context.fixtures=payload;
vm.runInContext(`
for (const fixture of fixtures) {
  activeConfig=structuredClone(fixture); showConfig(fixture);
  const output=panelConfig();
  globalThis.results ??= []; results.push(JSON.stringify(output));
}
`,context);
payload.forEach((fixture,i)=>assert.deepStrictEqual(JSON.parse(context.results[i]),fixture,'Untouched preset must retain every per-channel setting'));
context.custom=structuredClone(payload[0]);context.custom.observation.fine_sigma=[.01,.02,.03,.04];context.custom.process.target_sigma=[.1,.2,.3,.4];context.custom.source.mismatch.a=[.1,-.05];
vm.runInContext('activeConfig=structuredClone(custom); showConfig(custom); globalThis.customResult=JSON.stringify(panelConfig());',context);
assert.deepStrictEqual(JSON.parse(context.customResult),context.custom,'Unedited channel arrays must survive unrelated panel apply');
vm.runInContext(`
activeConfig=structuredClone(fixtures[0]);showConfig(fixtures[1]);
globalThis.actualReset=null;reset=async c=>{actualReset=structuredClone(c);};
`,context);
(async()=>{await context.document.getElementById('reset').onclick();assert.deepStrictEqual(JSON.parse(JSON.stringify(context.actualReset)),payload[0],'Reset uses active configuration, not pending preset');console.log('Frontend control logic: 4 presets, channel arrays, active/draft reset passed.');})().catch(e=>{console.error(e);process.exitCode=1;});
