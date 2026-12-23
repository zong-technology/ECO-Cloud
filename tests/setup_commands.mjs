import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import vm from 'node:vm';
const html=readFileSync(new URL('../deploy/RC2-setup.html',import.meta.url),'utf8');
const nodes={};
const document={
  addEventListener(){},
  getElementById(id){return nodes[id]??={value:'',addEventListener(){}}}
};
const context=vm.createContext({document});
vm.runInContext(html.split('<script>')[1].split('</script>')[0],context);
for(const [k,v] of Object.entries({ip:'192.0.2.3',ssh:'user',admin:'test',email:'user@example.org',host:'lab.example.org'})){
  document.getElementById(k).value=v;
}
for (const [mode,expected] of Object.entries({
  standalone:'standalone --bootstrap --username test',
  local:'cloud --domain lab.example.org --tls-email user@example.org --local-data --bootstrap --username test',
  remote:'cloud --domain lab.example.org --tls-email user@example.org --bootstrap --username test',
  nas:'nas --node-url wss://lab.example.org/ws/v1/home-node'
})){
  nodes.mode.value=mode;
  context.update();
  assert.equal(nodes.command.value,'sudo sh preflight-install.sh ECO-Cloud-Release-v1.0.0-rc.2.tar.gz candidate-public.pem '+expected);
  console.log('PASS wizard',mode);
}
nodes.host.value='lab.example.org; echo';
context.update();
assert.equal(nodes.command.value,'');
console.log('PASS invalid domain rejected');
