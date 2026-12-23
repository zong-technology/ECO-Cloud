import SwiftUI

struct CloudWorkspace: View {
    typealias Resource = ECOCloudAPI.Resource
    let engineering: Bool
    @AppStorage("eco.v1.origin") private var savedOrigin = "https://"
    @State private var origin = ""
    @State private var user = ""
    @State private var password = ""
    @State private var service: ECOCloudAPI?
    @State private var models: [ECModel] = []
    @State private var model = "local-test"
    @State private var resource: Resource = .personal
    @State private var projects: [ECRecord] = []
    @State private var project = ""
    @State private var rows: [ECRecord] = []
    @State private var input = ""
    @State private var question = ""
    @State private var answer = ""
    @State private var status = "凭据仅用于当前会话"
    @State private var busy = false
    @State private var showingVoice = false
    private var chatModels:[ECModel] {
        models.filter { $0.capabilities.contains("text") && $0.capabilities.contains("streaming") }
    }
    @State private var prompt = ""
    @State private var confirming = false
    @State private var action: (() -> Void)?
    @State private var job: Task<Void, Never>?

    private var sections: [Resource] { engineering ? [.projects,.work,.events,.files] : [.personal,.memory] }
    private var projectName: String { projects.first(where: { $0.id == project })?.label ?? "未选择" }

    var body: some View {
        Form {
            Section {
                Text(status).font(.footnote).accessibilityLabel("状态 " + status)
                if busy { ProgressView() }
            } header: { Text(engineering ? "DeskBox · 工程云" : "ECO · 个人云") }
            Group {
                if let api = service {
                    Section {
                        Text(origin).font(.footnote)
                        Button("退出 \(user)", role: .destructive) { leave(api) }
                    }
                    records(api)
                    conversation(api)
                    Section("语音") {
                        Button("进入语音对话") { showingVoice=true }
                    }
                } else {
                    Section("连接服务器") {
                        TextField("https://域名或 IP",text:$origin).keyboardType(.URL)
                            .textInputAutocapitalization(.never).autocorrectionDisabled()
                        TextField("账号",text:$user).textContentType(.username)
                            .textInputAutocapitalization(.never).autocorrectionDisabled()
                        SecureField("密码",text:$password).textContentType(.password)
                        Button("登录",action:login).disabled(user.isEmpty || password.isEmpty)
                    }
                }
            }.disabled(busy)
            if busy { Button("停止当前操作") { job?.cancel() } }
        }
        .navigationTitle(engineering ? "工程云端" : "ECO")
        .onAppear { if origin.isEmpty { origin = savedOrigin; resource = sections[0] } }
        .sheet(isPresented:$showingVoice) {
            if let api=service { ECCloudVoiceView(api:api,models:models) }
        }
        .onDisappear {
            if showingVoice { return }
            job?.cancel()
            if let api = service { service = nil; Task { try? await api.logout() } }
            erase()
        }
        .confirmationDialog(prompt,isPresented:$confirming,titleVisibility:.visible) {
            Button("确认继续") { action?(); action = nil }
            Button("取消",role:.cancel) { action = nil }
        }
    }

    @ViewBuilder private func records(_ api: ECOCloudAPI) -> some View {
        Section("云端记录") {
            Picker("类别",selection:$resource) {
                ForEach(sections,id:\.self) { Text($0.label).tag($0) }
            }.pickerStyle(.segmented)
            .onChange(of:resource) { _,_ in rows=[]; input=""; refresh(api) }
            if resource.scoped {
                Picker("工程项目",selection:$project) {
                    Text("请选择").tag("")
                    ForEach(projects) { Text($0.label+" · "+String($0.id.prefix(8))).tag($0.id) }
                }.pickerStyle(.menu).onChange(of:project) { _,_ in rows=[]; input=""; refresh(api) }
            }
            Button("刷新云端记录") { refresh(api) }
            if resource != .files {
                TextField("新增"+resource.label,text:$input,axis:.vertical)
                Button("保存到云端") {
                    let value = input, selected = project, kind = resource, key = UUID()
                    confirm((kind.scoped ? projectName+" · "+selected+"\n" : "")+value) {
                        run {
                            _ = try await api.create(kind,text:value,project:selected,key:key)
                            input = ""
                            try await reload(api)
                        }
                    }
                }.disabled(input.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || (resource.scoped && project.isEmpty))
            }
            ForEach(rows) { item in
                HStack {
                    Text(item.label).strikethrough(item.done)
                    if !item.done && (resource == .personal || resource == .work) {
                        Spacer()
                        Button("完成") {
                            let selected = resource == .work ? project : nil
                            confirm("完成 " + (selected == nil ? "" : projectName+" · ") + item.label) {
                                run { try await api.complete(item,project:selected); try await reload(api) }
                            }
                        }.buttonStyle(.borderless)
                    }
                }
            }
        }
    }

    @ViewBuilder private func conversation(_ api: ECOCloudAPI) -> some View {
        Section("对话 · 仅发送本次输入") {
            Picker("模型",selection:$model) {
                ForEach(chatModels) { m in Text(m.id+(m.mode=="test" ? " · 测试" : " · 外部")).tag(m.id) }
            }.pickerStyle(.menu)
            TextField("输入问题",text:$question,axis:.vertical)
            Button("发送") {
                let selected=model, text=question
                let send: () -> Void = {
                    run {
                        answer = ""
                        try await api.chat(text,model:selected,allowExternal:selected != "local-test") { part in answer += part }
                        question=""
                    }
                }
                if selected=="local-test" { send() }
                else { confirm("向 \(selected) 发送这条消息，可能计费。",send) }
            }.disabled(question.isEmpty || !chatModels.contains(where:{$0.id==model}))
            if !answer.isEmpty { Text(answer).textSelection(.enabled) }
        }
    }

    private func confirm(_ label:String,_ perform:@escaping () -> Void) {
        action=perform; prompt=label; confirming=true
    }
    private func run(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        busy=true; status="正在请求…"
        job=Task { @MainActor in
            defer { busy=false; job=nil }
            do { try await operation(); status="已收到云端回执" }
            catch let error as ECFailure { status=error.localizedDescription }
            catch { status="请求中断，请检查连接或证书，刷新后核对写入结果" }
        }
    }
    private func login() {
        let secret=password
        password=""
        run {
            let api=try ECOCloudAPI(origin)
            let choices=try await api.login(user:user,password:secret)
            if Task.isCancelled { try? await api.logout(); return }
            savedOrigin=origin; models=choices; service=api
            try await reload(api)
        }
    }
    private func refresh(_ api:ECOCloudAPI) { run { try await reload(api) } }
    @MainActor private func reload(_ api:ECOCloudAPI) async throws {
        if engineering {
            let list=try await api.list(.projects)
            try Task.checkCancellation()
            projects=list
            if !list.contains(where:{$0.id==project}) { project="" }
            if resource == .projects { rows=list; return }
            if project.isEmpty { rows=[]; return }
        }
        let list=try await api.list(resource,project:project)
        try Task.checkCancellation()
        rows=list
    }
    private func erase() {
        projects=[]; project=""; rows=[]; password=""; question=""; answer=""; input=""
        action=nil; confirming=false; prompt=""; model="local-test"; models=[]
    }
    private func leave(_ api:ECOCloudAPI) {
        service=nil; erase()
        run { try await api.logout() }
    }
}
