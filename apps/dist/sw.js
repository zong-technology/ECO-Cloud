const NAME = 'eco-shell-58085031c9c37c2f';
const files = ["/assets/Admin-CPjf9tw-.css","/assets/Admin-DWWJNLuG.js","/assets/Desk-Bul7SF5W.css","/assets/Desk-D9L8Ek6i.js","/assets/Eco-DfmwVs-S.js","/assets/Models-Cvkk6q3k.js","/assets/index-hZpDrFVN.js","/assets/index-rUVOm264.css","/assets/plus-TwwmKpIw.js","/assets/scan-line-DgLMnPgn.js","/assets/icon.svg","/assets/workspace-alpine.webp","/assets/pcm.js","/assets/manifest.webmanifest"];
const scopePaths = new Set(['/', '/eco', '/deskbox', '/admin']);
self.addEventListener('install', event => event.waitUntil((async () => {
  const cache = await caches.open(NAME);
  await cache.addAll(['/eco', ...files]);
  await self.skipWaiting();
})()));
self.addEventListener('activate',event=>event.waitUntil((async()=>{
  for(const key of await caches.keys()) if(key.startsWith('eco-shell-') && key !== NAME) await caches.delete(key);
  await self.clients.claim();
})()));
self.addEventListener('fetch', event => {
  const req=event.request, url=new URL(req.url);
  if(req.method !== 'GET' || url.origin !== location.origin || req.headers.has('Authorization') || url.search) return;
  if(req.mode === 'navigate' && scopePaths.has(url.pathname)) {
    event.respondWith(fetch(req).catch(()=>caches.open(NAME).then(cache=>cache.match('/eco'))));
  } else if(files.includes(url.pathname)) {
    event.respondWith(caches.open(NAME).then(async cache => (await cache.match(req)) || fetch(req)));
  }
});