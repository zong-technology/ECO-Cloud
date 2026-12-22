const NAME = 'eco-shell-ce9f5704039762dc';
const files = ["/assets/Admin-CYmimAUG.css","/assets/Admin-DogUXB6H.js","/assets/Desk-BbXTQKAt.js","/assets/Desk-Bul7SF5W.css","/assets/Eco-CNuUWgAZ.js","/assets/Models-D8tC9ocW.js","/assets/index-CwNz4jIH.js","/assets/index-rUVOm264.css","/assets/plus-BnNzfujO.js","/assets/scan-line-Brx-Iq9D.js","/assets/icon.svg","/assets/workspace-alpine.webp","/assets/pcm.js","/assets/manifest.webmanifest"];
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