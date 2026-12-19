// Temporary: phone screenshots for the PR. Removed before merge. (v2)
const { chromium, devices } = require('playwright');
const [,, base, out] = process.argv;
const shots = [
  {name: "0_before_main_zoom12_atl", url: "http://localhost:8001/", c: [33.64, -84.43], z: 12, sat: null},
  {name: "1_street_zoom14_atl", c: [33.64, -84.43], z: 14, sat: false},
  {name: "2_satellite_us", c: [39, -97], z: 3, sat: true, key: "ovSat"},
  {name: "3_satellite_atl_runways", c: [33.637, -84.428], z: 14, sat: true},
  {name: "4_satellite_atl_surface_wind", c: [33.637, -84.428], z: 14, sat: true, winds: true, key: "qtWinds"},
  {name: "5_satellite_lhr_wind", c: [51.47, -0.4543], z: 14, sat: true, winds: true},
  {name: "6_satellite_zoom19_overzoom", c: [33.6400, -84.4180], z: 19, sat: true},
  {name: "8_satellite_den_wind_zoom12", c: [39.856, -104.676], z: 12, sat: true, winds: true},
  {name: "9_before_main_radar_zoom12", url: "http://localhost:8001/", c: [33.64, -84.43], z: 12, sat: null, radar: true},
  {name: "7_street_zoom18_atl", c: [33.6400, -84.4180], z: 18, sat: false},
];
(async () => {
  const b = await chromium.launch();
  for(const s of shots){
    const ctx = await b.newContext({...devices["iPhone 13"]});
    await ctx.addInitScript(s => {
      localStorage.setItem("seenHelp", "1");
      localStorage.setItem("windLvl", "sfc");
      localStorage.setItem("keyOpen", s.key || "");
      if(s.sat !== null) localStorage.setItem("base_sat", s.sat ? "1" : "0");
      localStorage.setItem("qt_winds", s.winds ? "1" : "0");
      localStorage.setItem("qt_radar", s.radar ? "1" : "0");
    }, s);
    const p = await ctx.newPage();
    p.on("pageerror", e => console.log(s.name, "ERROR", e.message));
    await p.goto(s.url || base, {waitUntil: "networkidle"}).catch(() => {});
    await p.waitForTimeout(1500);
    await p.evaluate(s => map.setView(s.c, s.z, {animate: false}), s);
    await p.waitForTimeout(5000);
    console.log(s.name, await p.evaluate(() => map.getZoom()));
    await p.screenshot({path: `${out}/${s.name}.png`});
    await ctx.close();
  }
  await b.close();
})();
