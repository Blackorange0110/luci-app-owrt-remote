// Render real Hub pages with isolated APIs. Never connect to a router or VPS.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {execFileSync}=require('node:child_process'),{chromium,webkit}=require('playwright');
const out=path.resolve('.test-output/shared-palette');fs.mkdirSync(out,{recursive:true});
execFileSync(process.env.TEST_PYTHON||'python',['tests/test_hub_design_global.py','--export-preview',path.join(out,'pages.json')],{env:{...process.env,PYTHONIOENCODING:'utf-8'}});
const brand=JSON.parse(fs.readFileSync('branding/tokens.json','utf8')).colors;
const pages=JSON.parse(fs.readFileSync(path.join(out,'pages.json'),'utf8'));
(async()=>{for(const engine of (process.env.BRAND_CHROMIUM_ONLY?[chromium]:[chromium,webkit])){const browser=await engine.launch({headless:true,...(engine===chromium?{channel:'chrome'}:{})});try{
 for(const width of engine===webkit?[390]:[390,1366]){
  const context=await browser.newContext({viewport:{width,height:900},isMobile:width<681,hasTouch:width<681});
  await context.addInitScript(()=>{Object.defineProperty(navigator,'standalone',{value:true});localStorage.setItem('owrtRemote:hubDesign','default');localStorage.setItem('owrtRemote:seasonEffectMode','off');localStorage.setItem('hub.owner-password.remember','1');localStorage.setItem('hub.owner-password.value','test-only-owner-password');});
  await context.route('**/*',route=>{const u=new URL(route.request().url());
   if(pages[u.pathname])return route.fulfill({contentType:'text/html; charset=utf-8',body:pages[u.pathname]});
   if(u.pathname==='/api/notifications/wait')return route.fulfill({status:429,headers:{'Retry-After':'5'},json:{busy:true}});
   if(u.hostname!=='hub.test')return route.abort();
   if(route.request().resourceType()==='script'){
    const source=path.resolve('vps',path.basename(u.pathname));
    if(fs.existsSync(source))return route.fulfill({contentType:'application/javascript',body:fs.readFileSync(source,'utf8')});
    return route.fulfill({contentType:'application/javascript',body:''});
   }
   return route.fulfill({json:{ok:true,routers:[],commands:[],groups:[],notes:[],auth:{is_owner:true},job:null}});
  });
  const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(page.url()+': '+e.message));
  for(const route of Object.keys(pages)){
   await page.goto('http://hub.test'+route);
   await page.waitForFunction(()=>hubAppearanceInitialized);
   const palette=await page.evaluate(()=>{
    const root=getComputedStyle(document.documentElement),body=getComputedStyle(document.body);
    return {bg:root.getPropertyValue('--bg').trim(),panel:root.getPropertyValue('--panel').trim(),panel2:root.getPropertyValue('--panel2').trim(),code:root.getPropertyValue('--code').trim(),body:body.backgroundColor==='rgba(0, 0, 0, 0)'?root.backgroundColor:body.backgroundColor};
   });
   const expected={bg:brand.background,panel:brand.surface,panel2:brand.surface,code:brand.surface};
   if(engine===chromium)expected.body='rgb(11, 13, 16)';else delete palette.body;
   assert.deepEqual(palette,expected,route+' uses brand tokens');
   for(const design of ['default','winter','lite']){
    const red=await page.evaluate(design=>{document.documentElement.dataset.hubDesign=design;return getComputedStyle(document.documentElement).getPropertyValue('--red').trim();},design);
    assert.equal(red,brand.offline,route+' bright red in '+design);
   }
   await page.evaluate(()=>document.documentElement.dataset.hubDesign='default');
   if(route==='/'){
    assert.equal(await page.locator('.hubNetworkHub .hubNetworkBrandMark svg').count(),1);
    const ownerFields = await page.evaluate(() => {
      const initiallyEmpty = ownerPasswordInputs().every(field=>!field.value);
      showAuthMenu();
      const restored = ownerPasswordInputs().some(field=>field.value==='test-only-owner-password');
      closeAuthMenu();
      return {initiallyEmpty, restored, cleared:ownerPasswordInputs().every(field=>!field.value)};
    });
    assert.deepEqual(ownerFields, {initiallyEmpty:true, restored:true, cleared:true});
    const wolFields = await page.evaluate(() => {
      const router = {id: 'wol-autofill-fixture'};
      localStorage.setItem(wolPasswordKey(router.id), 'test-only-ssh-password');
      const closed = renderWolPanelResponsive(router);
      setWolState(router.id, {open: true});
      const content = document.createElement('template');
      content.innerHTML = renderWolPanelResponsive(router);
      const field = content.content.querySelector('[data-wol-password]');
      localStorage.removeItem(wolPasswordKey(router.id));
      return {closed, value: field?.value, autocomplete: field?.autocomplete};
    });
    assert.deepEqual(wolFields, {closed: '', value: 'test-only-ssh-password', autocomplete: 'off'});
    const header=page.locator(width>680?'.desktopHeader':'.hubShellControlsRow').first();
    assert.match(await header.evaluate(el=>getComputedStyle(el).backgroundImage),/data:image\/svg\+xml/,'normal mode uses a local wave');
    await page.evaluate(()=>document.documentElement.dataset.hubDesign='lite');
    const lite=await header.evaluate(el=>getComputedStyle(el).backgroundImage);
    assert.equal(lite,'none','lite has no banner wave');
   }
   await page.evaluate(()=>document.documentElement.dataset.hubDesign='default');
   // Existing surface/terminal checks below target Chromium. WebKit is added
   // here to verify the shared red across every page and all three designs.
   if(engine===webkit)continue;
   if(route!=='/'){
    assert.equal(await page.evaluate(()=>getComputedStyle(document.body).backgroundImage),'none',route+' has no legacy background');
    assert.equal(await page.evaluate(()=>getComputedStyle(document.body,'::before').backgroundImage),'none',route+' has no legacy aura');
   }
   if(route.includes('terminal')||route.startsWith('/ssh/')){
    assert.equal(await page.locator('#terminal').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(21, 24, 29)');
    const theme=await page.evaluate(()=>terminalTheme());assert.equal(theme.background,brand.surface);assert.equal(theme.foreground,brand.textPrimary);
   }
   await page.screenshot({path:path.join(out,engine.name()+'-'+route.replace(/\W+/g,'_')+'-'+width+'.png'),fullPage:false});
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),route+' has no overflow');
  }
  assert.deepEqual(errors,[]);console.log('SHARED_PALETTE_OK',engine.name(),width,Object.keys(pages).length,'pages');await context.close();
 }
}finally{await browser.close();}}})().catch(e=>{console.error(e);process.exitCode=1;});
