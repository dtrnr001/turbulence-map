const {chromium,devices}=require('playwright');
(async()=>{const b=await chromium.launch();
 async function go(name,{desk,ls={},hash='',act}){
  const c=await b.newContext({...(desk?{viewport:{width:1280,height:800},deviceScaleFactor:2}:devices['iPhone 13']),timezoneId:'America/New_York',locale:'en-US'});
  const p=await c.newPage();p.on('pageerror',e=>console.log(name,'ERR',e.message));
  await p.addInitScript(o=>{for(const k in o)if(localStorage.getItem(k)===null)localStorage.setItem(k,o[k])},{seenHelp:'1',...ls});
  await p.goto('http://localhost:8800/'+hash);await p.waitForTimeout(5000);if(act)await act(p);
  await p.screenshot({path:'tmp-shots/'+name+'.png'});
  console.log(name,JSON.stringify(await p.evaluate(()=>({src:$('profSrc').textContent,sum:$('profSum').textContent,note:$('profNote').textContent,info:$('turbInfo').innerText,on:map.hasLayer(turbLayer),n:reports.length}))));
  await c.close();}
 const T={ov_turb:'1',keyOpen:'ovTurb'},prof=async p=>{await p.click('#tlProf');await p.waitForTimeout(4000)};
 const us=async p=>{await p.evaluate(()=>map.setView([38,-93],3));await p.waitForTimeout(3000)};
 await go('1_side_view',{hash:'#route=ATL-DFW',act:prof});
 await go('2_side_view_tapped',{hash:'#route=ATL-DFW',act:async p=>{await prof(p);await p.click('#profCv',{position:{x:60,y:90}});await p.waitForTimeout(800)}});
 await go('3_map_35000ft',{ls:T,act:us});
 await go('4_map_8000ft',{ls:{...T,turbAlt:'8000'},act:us});
 await go('5_map_no_reports',{ls:{...T,ov_pireps:'0'},act:us});
 await go('6_desktop',{desk:1,ls:T,hash:'#route=ATL-DEN',act:prof});
 await b.close();})();
