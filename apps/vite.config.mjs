import { defineConfig } from 'vite';
import { createHash } from 'node:crypto';
import { writeFileSync } from 'node:fs';

export default defineConfig({
  plugins: [{
    name: 'eco-public-shell',
    generateBundle(_options, bundle) {
      const assets = Object.keys(bundle).filter(path => path.startsWith('assets/')).map(path => '/' + path).sort();
      const id = createHash('sha256').update(assets.join('\n')).digest('hex').slice(0, 16);
      const files = [...assets, '/assets/icon.svg', '/assets/workspace-alpine.webp','/assets/pcm.js', '/assets/manifest.webmanifest'];
      const code = `const NAME = 'eco-shell-${id}';
const files = ${JSON.stringify(files)};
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
});`;
      this.emitFile({type:'asset',fileName:'sw.js',source:code});
    }
  }],
  server: {host:'127.0.0.1',proxy:{'/api':'http://127.0.0.1:8765','/ws':{target:'ws://127.0.0.1:8765',ws:true}}}
});
