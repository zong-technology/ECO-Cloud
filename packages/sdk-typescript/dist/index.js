export class APIError extends Error {
    status;
    code;
    requestId;
    constructor(status, code, message, requestId) {
        super(message);
        this.status = status;
        this.code = code;
        this.requestId = requestId;
    }
}
export class ECOClient {
    token;
    fetcher;
    origin;
    constructor(origin, token, fetcher = fetch) {
        this.token = token;
        this.fetcher = fetcher;
        const url = new URL(origin);
        const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
        if (url.username || url.password || url.search || url.hash || url.pathname !== "/" ||
            !(url.protocol === "https:" || (loopback && url.protocol === "http:"))) {
            throw new Error("使用 HTTPS 服务来源或本机环回 HTTP");
        }
        this.origin = url.origin;
    }
    async request(method, path, options = {}) {
        if (!/^\/api\/v1(?:\/[A-Za-z0-9_-]+)+$/.test(path))
            throw new Error("须提供本服务版本化业务路径");
        const url = new URL(this.origin + path);
        Object.entries(options.query ?? {}).forEach(([k, v]) => url.searchParams.set(k, String(v)));
        const headers = { "X-Request-ID": crypto.randomUUID() };
        if (this.token)
            headers.Authorization = "Bearer " + this.token;
        if (options.key)
            headers["Idempotency-Key"] = options.key;
        if (options.data !== undefined)
            headers["Content-Type"] = "application/json";
        const timeout = AbortSignal.timeout(15000);
        const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
        const res = await this.fetcher(url, { method, headers, body: JSON.stringify(options.data),
            signal, redirect: "error", cache: "no-store" });
        if (!res.ok) {
            const body = await res.json().catch(() => ({}));
            throw new APIError(res.status, body.code ?? "TRANSPORT_ERROR", body.message ?? "服务返回错误", res.headers.get("X-Request-ID"));
        }
        return res.json();
    }
    async login(username, password) {
        const reply = await this.request("POST", "/api/v1/auth", { data: { username, password } });
        this.token = reply.access_token;
        return reply.user;
    }
    memories(q = "", offset = 0, limit = 50) {
        return this.request("GET", "/api/v1/eco/memory", { query: { q, offset, limit } });
    }
    projects(offset = 0, limit = 50) {
        return this.request("GET", "/api/v1/eco/deskbox/projects", { query: { offset, limit } });
    }
    proposeIssue(projectId, title, description, key) {
        return this.request("POST", "/api/v1/eco/deskbox/proposals", { data: { project_id: projectId, kind: "events", title, description }, key });
    }
    confirmProposal(projectId, proposalId, revision, confirmed, key) {
        if (confirmed !== true)
            throw new Error("须在用户核对项目和内容后明确确认");
        return this.request("POST", `/api/v1/eco/deskbox/proposals/${proposalId}/confirm`, { data: { project_id: projectId, expected_revision: revision, confirmed }, key });
    }
}
