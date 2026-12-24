import {test} from 'node:test'
import assert from 'node:assert/strict'
import {ECOClient, APIError} from './dist/index.js'

test("工程提议与人工确认使用授权、修订和同一重试键", async () => {
  const calls = []
  const client = new ECOClient('https://example.invalid', 'fixture', async (url, opts) => {
    calls.push([url.pathname, opts.headers, JSON.parse(opts.body)])
    return Response.json({item: {id: '42', revision: 1}, status: 'confirmed'})
  })
  const {item} = await client.proposeIssue('project', '流量表校验', '合成用例', 'proposal1')
  await client.confirmProposal('project', item.id, item.revision, true, 'key1')
  assert.equal(calls[0][0], '/api/v1/eco/deskbox/proposals')
  assert.equal(calls[1][2].expected_revision, 1)
  assert.equal(calls[1][1]['Idempotency-Key'], 'key1')
  assert.equal(calls[1][1].Authorization, 'Bearer fixture')
  assert.throws(() => client.confirmProposal('project', item.id, 1, false, 'key1'))
})

test("权限失败、超时边界与来源检查", async () => {
  assert.throws(() => new ECOClient('http://example.invalid', 'fixture'))
  const client = new ECOClient('http://localhost:1234', 'fixture', async (_url, opts) => {
    assert.ok(opts.signal instanceof AbortSignal)
    return Response.json({code: 'PROJECT_SCOPE_DENIED', message: '需要授权'}, {status: 403})
  })
  await assert.rejects(() => client.projects(), e => e instanceof APIError && e.status === 403)
  await assert.rejects(() => client.request('GET', '//example.invalid'))
})

test("任务与工程查询保持项目过滤，不向无关地址发送凭据", async () => {
  const client=new ECOClient("https://api.example.invalid","fixture",async(url,opts)=>{
    assert.equal(url.origin,"https://api.example.invalid")
    assert.equal(opts.headers.Authorization,"Bearer fixture")
    if(url.pathname.endsWith("/events"))assert.equal(url.searchParams.get("project_id"),"P1")
    return Response.json({items:[]})
  })
  await client.tasks()
  await client.engineeringProjects()
  await client.records("P1","events")
  assert.throws(()=>client.records("","tasks"))
  assert.throws(()=>client.records("P1","../users"))
})
