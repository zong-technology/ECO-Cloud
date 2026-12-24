import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif
@main struct Probe {
    static func main() async {
        do {
            let client = try ECOCloudAPI(CommandLine.arguments[1])
            let models = try await client.login(user:"tester",password:readLine()!)
            guard models.contains(where:{$0.id=="deepseek"}) else {throw ECFailure.problem("catalog")}
            print("PASS Swift TLS login")
            do {
                let projects = try await client.list(.projects)
                guard let project = projects.first(where:{$0.label=="interop"}) else { throw ECFailure.problem("project") }
                let tasks = try await client.list(.work,project:project.id)
                guard tasks.contains(where:{$0.label=="shared" && $0.done}) else { throw ECFailure.problem("work") }
                print("PASS Swift found shared")
                let task = try await client.create(.work,text:"swift-task",project:project.id,key:UUID())
                print("PASS Swift created task",task.revision)
                try await client.complete(task,project:project.id)
                print("PASS Swift updated task")
                let personal = try await client.list(.personal)
                guard let row = personal.first(where:{$0.label=="personal"}) else { throw ECFailure.problem("personal") }
                try await client.complete(row,project:nil)
                print("PASS Swift shared project, tasks, revisions")
                var result=""
                try await client.chat("fixture",model:"deepseek",allowExternal:true) { result += $0 }
                guard result=="cloud-stream" else { throw ECFailure.problem("text") }
                print("PASS Swift WSS")
                let notes=try await client.list(.memory)
                guard notes.contains(where:{$0.label=="client interop"}) else {throw ECFailure.problem("memory")}
                var input=0, output=0, message=""
                try await client.voice(asr:"local-test",text:"local-test",tts:"local-test",approved:[],
                    read:{
                        if input==8 { return nil }
                        input+=1
                        return Data(repeating:3,count:640)
                    },display:{message+=$0},play:{bytes,hz in
                        guard hz==16000 else { throw ECFailure.problem("rate") }
                        output+=bytes.count
                    })
                guard input==8, output==3840, message.contains("8 帧") else {throw ECFailure.problem("media")}
                print("PASS Swift memory + voice fixture 8 frames, 3840 bytes")
            } catch { try? await client.logout(); throw error }
            try await client.logout()
        } catch { print("FAIL Swift", (error as? ECFailure)?.errorDescription ?? "", (error as NSError).domain,(error as NSError).code); exit(1) }
    }
}
