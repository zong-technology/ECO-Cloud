import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

enum ECFailure: LocalizedError {
    case problem(String)
    var errorDescription: String? {
        switch self { case .problem(let reason): return reason }
    }
}

private final class ECNoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

struct ECRecord: Codable, Identifiable {
    struct Fields: Codable {
        let name, title, content, status: String?
        let completed: Bool?
    }
    let id: String
    let revision: Int
    let data: Fields
    var label: String { data.name ?? data.title ?? data.content ?? id }
    var done: Bool { data.completed == true || data.status == "done" }
}

struct ECModel: Decodable, Identifiable {
    let id, mode: String
    let capabilities: [String]
    let enabled: Bool
}

final class ECOCloudAPI {
    private let base: URL
    private let session: URLSession
    private var token: String?
    private struct Login: Decodable { let access_token: String }
    private struct Catalog: Decodable { let models: [ECModel] }
    private struct Page: Decodable { let items: [ECRecord] }
    private struct Receipt: Decodable { let item: ECRecord }
    private struct Packet: Decodable {
        let type: String
        let text, code, mode, model: String?
    }

    init(_ address: String) throws {
        guard let c = URLComponents(string: address.trimmingCharacters(in: .whitespacesAndNewlines)),
              c.scheme?.lowercased() == "https", let host = c.host, !host.isEmpty,
              c.user == nil, c.password == nil, c.query == nil, c.fragment == nil,
              c.path == "/" || c.path.isEmpty, (1...65535).contains(c.port ?? 443),
              let origin = c.url else { throw ECFailure.problem("请输入完整的 HTTPS 域名或 IP，可含端口") }
        base = origin
        #if os(Linux)
        session = Self.linuxSession
        #else
        session = Self.makeSession()
        #endif
    }

    #if os(Linux)
    // FoundationNetworking 6.1 的 curl multi 清理回调可能访问已销毁的会话。
    // 仅 Linux 探针复用无状态连接池，凭据仍逐请求传入。
    private static let linuxSession = makeSession()
    #endif

    private static func makeSession() -> URLSession {
        let config = URLSessionConfiguration.ephemeral
        config.urlCredentialStorage = nil
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.urlCache = nil
        config.timeoutIntervalForRequest = 30
        config.timeoutIntervalForResource = 130
        return URLSession(configuration: config, delegate: ECNoRedirect(), delegateQueue: nil)
    }

    #if !os(Linux)
    deinit { session.invalidateAndCancel() }
    #endif

    private func request(_ method: String, _ path: String, query: [String:String] = [:],
                         body: [String:Any]? = nil, key: UUID? = nil) async throws -> Data {
        guard var parts = URLComponents(url: base.appendingPathComponent("api/v1/" + path),
                                        resolvingAgainstBaseURL: false) else { throw URLError(.badURL) }
        if !query.isEmpty { parts.queryItems = query.map { URLQueryItem(name: $0.key, value: $0.value) } }
        guard let url = parts.url else { throw URLError(.badURL) }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.setValue(UUID().uuidString, forHTTPHeaderField: "X-Request-ID")
        if let key { req.setValue(key.uuidString, forHTTPHeaderField: "Idempotency-Key") }
        if let token { req.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await session.data(for: req)
        guard let http = response as? HTTPURLResponse, response.url == url else { throw URLError(.badServerResponse) }
        switch http.statusCode {
        case 200, 201, 204: return data
        case 401: throw ECFailure.problem("凭据无效或已过期，请重新登录")
        case 403: throw ECFailure.problem("账号没有这项权限")
        case 409:
            struct Conflict: Decodable { let code: String }
            let code = (try? JSONDecoder().decode(Conflict.self, from:data).code) ?? "CONFLICT"
            throw ECFailure.problem("云端冲突，请刷新核对 · " + code)
        case 429: throw ECFailure.problem("达到限额，请检查预算或稍后重试")
        default: throw ECFailure.problem("操作未确认，请刷新核对。HTTP \(http.statusCode)")
        }
    }

    func login(user: String, password: String) async throws -> [ECModel] {
        let data = try await request("POST", "auth", body: ["username":user, "password":password])
        token = try JSONDecoder().decode(Login.self, from:data).access_token
        do {
            let catalog = try await request("GET", "models")
            return try JSONDecoder().decode(Catalog.self, from:catalog).models.filter {
                $0.enabled && $0.capabilities.contains("text") && $0.capabilities.contains("streaming")
            }
        } catch { try? await logout(); throw error }
    }

    func logout() async throws {
        defer { token = nil }
        _ = try await request("POST", "auth/logout", body: [:])
    }

    enum Resource: String {
        case projects = "deskbox/projects", work = "deskbox/tasks", events = "deskbox/events"
        case files = "deskbox/files", personal = "eco/tasks", memory = "eco/memory"
        var scoped: Bool { self == .work || self == .events || self == .files }
        var label: String {
            switch self {
            case .projects: return "项目"
            case .work: return "工程任务"
            case .events: return "事件"
            case .files: return "文件"
            case .personal: return "生活任务"
            case .memory: return "记忆"
            }
        }
    }

    func list(_ resource: Resource, project: String = "") async throws -> [ECRecord] {
        if resource.scoped && project.isEmpty { throw ECFailure.problem("请先选择云端项目") }
        let data = try await request("GET",resource.rawValue,query:resource.scoped ? ["project_id":project] : [:])
        return try JSONDecoder().decode(Page.self,from:data).items
    }

    func create(_ resource: Resource, text: String, project: String = "", key: UUID) async throws -> ECRecord {
        var body: [String:Any]
        switch resource {
        case .projects: body = ["name":text]
        case .memory: body = ["content":text,"confirmed":true]
        case .personal: body = ["title":text]
        case .files: throw ECFailure.problem("资料索引仅供读取")
        case .work, .events:
            guard !project.isEmpty else { throw ECFailure.problem("项目未选定") }
            body = ["title":text,"project_id":project]
        }
        let data = try await request("POST",resource.rawValue,body:body,key:key)
        return try JSONDecoder().decode(Receipt.self,from:data).item
    }

    func complete(_ item: ECRecord, project: String?) async throws {
        if let project {
            guard !project.isEmpty else { throw ECFailure.problem("项目未选定") }
            _ = try await request("PATCH","deskbox/tasks/"+item.id,query:["project_id":project],
                                  body:["expected_revision":item.revision,"data":["title":item.label,"status":"done"]],key:UUID())
        } else {
            _ = try await request("PATCH","eco/tasks/"+item.id,
                                  body:["revision":item.revision,"completed":true],key:UUID())
        }
    }

    private func connected(_ channel: String,
                           operation: (URLSessionWebSocketTask) async throws -> Void) async throws {
        guard let token, var parts = URLComponents(url:base,resolvingAgainstBaseURL:false) else {
            throw ECFailure.problem("请登录")
        }
        parts.scheme = "wss"
        parts.path = "/ws/v1/" + channel
        guard let url = parts.url else { throw URLError(.badURL) }
        var request = URLRequest(url:url,timeoutInterval:15)
        request.setValue("Bearer "+token,forHTTPHeaderField:"Authorization")
        #if os(Linux)
        request.setValue("Upgrade",forHTTPHeaderField:"Connection")
        #endif
        for attempt in 0...1 {
            try Task.checkCancellation()
            let ws = session.webSocketTask(with:request)
            ws.maximumMessageSize = 262144
            ws.resume()
            let deadline = Task {
                try await Task.sleep(nanoseconds:125_000_000_000)
                ws.cancel(with:.goingAway,reason:nil)
            }
            defer { deadline.cancel(); ws.cancel(with:.normalClosure,reason:nil) }
            do {
                let hello = try await withTaskCancellationHandler(operation: {
                    let limit = Task {
                        try await Task.sleep(nanoseconds:12_000_000_000)
                        ws.cancel(with:.goingAway,reason:nil)
                    }
                    defer { limit.cancel() }
                    return try await ws.receive()
                },onCancel:{ ws.cancel(with:.goingAway,reason:nil) })
                guard case .string(let raw) = hello,
                      try JSONDecoder().decode(Packet.self,from:Data(raw.utf8)).type=="ready"
                else { throw ECFailure.problem("网关握手不兼容") }
            } catch {
                try Task.checkCancellation()
                let transient: Set<URLError.Code> = [.networkConnectionLost,.cannotConnectToHost,.timedOut,.notConnectedToInternet]
                let closed = [1001,1012,1013].contains(ws.closeCode.rawValue)
                guard attempt==0 && (closed || transient.contains((error as? URLError)?.code ?? .unknown))
                else { throw error }
                try await Task.sleep(nanoseconds:400_000_000)
                continue
            }
            // ready 之后的请求可能已计费。业务消息不进入重试分支。
            try Task.checkCancellation()
            try await withTaskCancellationHandler(operation:{try await operation(ws)},
                                                 onCancel:{ws.cancel(with:.goingAway,reason:nil)})
            return
        }
    }

    private func send(_ ws: URLSessionWebSocketTask, _ message:[String:Any]) async throws {
        let encoded=try JSONSerialization.data(withJSONObject:message)
        try await ws.send(.string(String(decoding:encoded,as:UTF8.self)))
    }

    func chat(_ text: String, model: String, allowExternal: Bool,
              onText: @escaping @MainActor (String) -> Void) async throws {
        guard model=="local-test" || allowExternal else { throw ECFailure.problem("需要外发确认") }
        try await connected("chat") { ws in
            try await send(ws,["type":"chat","protocol":"1.0","text":text,"model":model,
                               "authorized_models":allowExternal ? [model] : []])
            var output=""
            while !Task.isCancelled {
                guard case .string(let raw) = try await ws.receive() else { throw URLError(.cannotDecodeRawData) }
                let p = try JSONDecoder().decode(Packet.self,from:Data(raw.utf8))
                switch p.type {
                case "delta":
                    output += p.text ?? ""
                    await onText(p.text ?? "")
                case "done":
                    guard p.text==output, p.model==model, p.mode==(model=="local-test" ? "test":"external")
                    else { throw ECFailure.problem("模型回执不一致") }
                    return
                case "error": throw ECFailure.problem("模型调用未完成 · " + (p.code ?? "ERROR"))
                default: continue
                }
            }
            throw CancellationError()
        }
    }
}
