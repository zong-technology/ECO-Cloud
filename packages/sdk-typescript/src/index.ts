export class APIError extends Error {
  constructor(readonly status: number, readonly code: string, message: string, readonly requestId: string | null) {
    super(message)
  }
}

interface Options {
  data?: unknown
  query?: Record<string, string | number>
  key?: string
  signal?: AbortSignal
}

export interface Row<T> {
  id: string
  kind: string
  revision: number
  data: T
  user_id: string
  created_at: string
  updated_at: string
}

export interface Page<T> {
  items: Row<T>[]
  limit: number
  offset: number
  total: number
}

export class ECOClient {
  private readonly origin: string
  constructor(origin: string, private token?: string, private fetcher: typeof fetch = fetch) {
    const url = new URL(origin)
    const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
    if (url.username || url.password || url.search || url.hash || url.pathname !== "/" ||
        !(url.protocol === "https:" || (loopback && url.protocol === "http:"))) {
      throw new Error("使用 HTTPS 服务来源或本机环回 HTTP")
    }
    this.origin = url.origin
  }

  async request<T>(method: string, path: string, options: Options = {}): Promise<T> {
    if (!/^\/api\/v1(?:\/[A-Za-z0-9_-]+)+$/.test(path)) throw new Error("须提供本服务版本化业务路径")
    const url = new URL(this.origin + path)
    Object.entries(options.query ?? {}).forEach(([k, v]) => url.searchParams.set(k, String(v)))
    const headers: Record<string, string> = {"X-Request-ID": crypto.randomUUID()}
    if (this.token) headers.Authorization = "Bearer " + this.token
    if (options.key) headers["Idempotency-Key"] = options.key
    if (options.data !== undefined) headers["Content-Type"] = "application/json"
    const timeout = AbortSignal.timeout(15000)
    const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout
    const res = await this.fetcher(url, {method, headers, body: JSON.stringify(options.data),
                                        signal, redirect: "error", cache: "no-store"})
    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      throw new APIError(res.status, body.code ?? "TRANSPORT_ERROR", body.message ?? "服务返回错误",
                         res.headers.get("X-Request-ID"))
    }
    return res.json() as Promise<T>
  }

  async login(username: string, password: string) {
    const reply = await this.request<{user: {id: string, username: string}, access_token: string}>(
      "POST", "/api/v1/auth", {data: {username, password}})
    this.token = reply.access_token
    return reply.user
  }

  memories(q = "", offset = 0, limit = 50) {
    return this.request<Page<{content: string, type: string}>>("GET", "/api/v1/eco/memory", {query: {q, offset, limit}})
  }

  projects(offset = 0, limit = 50) {
    return this.request<Page<{name: string}>>("GET", "/api/v1/eco/deskbox/projects", {query: {offset, limit}})
  }

  proposeIssue(projectId: string, title: string, description: string, key: string) {
    return this.request<{item: Row<{title: string}>}>("POST", "/api/v1/eco/deskbox/proposals",
      {data: {project_id: projectId, kind: "events", title, description}, key})
  }

  confirmProposal(projectId: string, proposalId: string, revision: number, confirmed: true, key: string) {
    if (confirmed !== true) throw new Error("须在用户核对项目和内容后明确确认")
    return this.request<{status: string, item: Row<{title: string}>}>("POST",
      `/api/v1/eco/deskbox/proposals/${proposalId}/confirm`,
      {data: {project_id: projectId, expected_revision: revision, confirmed}, key})
  }

  tasks() {
    return this.request<Page<{title:string}>>("GET","/api/v1/eco/tasks")
  }

  engineeringProjects() {
    return this.request<Page<{name:string}>>("GET","/api/v1/deskbox/projects")
  }

  records(project_id:string,kind:"tasks"|"events"|"files"|"tags",q="") {
    if (!project_id || !["tasks","events","files","tags"].includes(kind)) throw new Error("工程类别或项目无效")
    return this.request<Page<Record<string,unknown>>>("GET","/api/v1/deskbox/"+kind,{query:{project_id,q}})
  }

  streamChat(text:string, onDelta:(text:string)=>void, model="local-test", consent=false, signal?:AbortSignal) {
    if (!this.token) throw new Error("请先登录")
    const url=new URL("/ws/v1/chat",this.origin)
    url.protocol=url.protocol==="https:"?"wss:":"ws:"
    const token=this.token
    return new Promise<string>((resolve,reject)=>{
      signal?.throwIfAborted()
      const socket=new WebSocket(url,["eco.v1","bearer."+token])
      const finish=(failure?:Error,value="")=>{
        clearTimeout(timer)
        signal?.removeEventListener("abort",abort)
        socket.onclose=null
        socket.close()
        if(failure) reject(failure)
        else resolve(value)
      }
      const abort=()=>finish(new DOMException("已中断","AbortError"))
      const timer=setTimeout(()=>finish(new Error("等待模型响应超时")),125000)
      signal?.addEventListener("abort",abort,{once:true})
      socket.onclose=()=>finish(new Error("连接断开，未收到完整回执"))
      socket.onmessage=e=>{
        try{
          const m=JSON.parse(e.data)
          if(m.type==="ready")socket.send(JSON.stringify({protocol:"1.0",type:"chat",text,model,authorized_models:consent?[model]:[]}))
          if(m.type==="delta")onDelta(m.text)
          if(m.type==="done")finish(undefined,m.text)
          if(m.type==="error")finish(new APIError(0,m.code,m.message,m.request_id))
        }catch{finish(new Error("对话响应处理失败"))}
      }
    })
  }
}
