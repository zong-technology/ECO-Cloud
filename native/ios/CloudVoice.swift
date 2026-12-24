import SwiftUI
import AVFoundation

/// 仅显式录音，停止并确认后逐帧发送。离开页面或退后台即清理。
@MainActor final class ECVoiceTurn: ObservableObject {
    enum Phase { case idle, asking, recording, review, sending, playing }
    @Published private(set) var phase:Phase = .idle
    @Published private(set) var status="点按录音，最长 25 秒。停止后可丢弃或发送。"
    @Published private(set) var transcript=""
    private var recorder:AVAudioRecorder?
    private var file:AVAudioFile?
    private var path:URL?
    private var job:Task<Void,Never>?
    private var turn=UUID()
    private let player=AVAudioPlayerNode()
    private let engine=AVAudioEngine()
    private var pending=0
    private var format:AVAudioFormat?
    private var active=false

    init() { engine.attach(player) }

    func begin() {
        guard phase == .idle else { return }
        phase = .asking
        transcript=""
        status="正在请求麦克风权限"
        let id=turn
        job=Task {
            let permitted=await AVAudioApplication.requestRecordPermission()
            guard turn==id, !Task.isCancelled else { return }
            guard permitted else { reset("请在系统设置中允许麦克风权限"); return }
            do {
                let audio=AVAudioSession.sharedInstance()
                try audio.setCategory(.playAndRecord,mode:.default,options:[.defaultToSpeaker])
                try audio.setActive(true)
                active=true
                let target=FileManager.default.temporaryDirectory.appendingPathComponent("eco-\(id).wav")
                path=target
                let settings:[String:Any]=[AVFormatIDKey:kAudioFormatLinearPCM,AVSampleRateKey:16000.0,
                    AVNumberOfChannelsKey:1,AVLinearPCMBitDepthKey:16,AVLinearPCMIsFloatKey:false,
                    AVLinearPCMIsBigEndianKey:false]
                let capture=try AVAudioRecorder(url:target,settings:settings)
                recorder=capture
                guard capture.record(forDuration:25) else { throw ECFailure.problem("无法开始录音") }
                phase = .recording
                status="正在录音 · 尚未上传"
                try await Task.sleep(nanoseconds:25_000_000_000)
                if id==turn { finish() }
            } catch { if id==turn && !Task.isCancelled { reset("无法录音，请检查音频设备") } }
        }
    }

    func finish() {
        guard phase == .recording else { return }
        job?.cancel()
        job=nil
        recorder?.stop()
        recorder=nil
        phase = .review
        status="录音已停止。确认发送会将音频传至当前云端。"
    }

    private func read() throws -> Data? {
        guard let file, file.processingFormat.sampleRate==16000, file.processingFormat.channelCount==1,
              let b=AVAudioPCMBuffer(pcmFormat:file.processingFormat,frameCapacity:320)
        else { throw ECFailure.problem("采样率或声道不兼容") }
        if file.framePosition>=file.length { return nil }
        try file.read(into:b,frameCount:320)
        guard b.frameLength>0,let samples=b.int16ChannelData else { return nil }
        var data=Data(bytes:samples[0],count:Int(b.frameLength)*2)
        if data.count<640 { data.append(Data(count:640-data.count)) }
        return data
    }

    private func output(_ bytes:Data,rate:Int,id:UUID) async throws {
        try Task.checkCancellation()
        guard turn==id else { throw CancellationError() }
        if format==nil {
            guard let pcm=AVAudioFormat(standardFormatWithSampleRate:Double(rate),channels:1) else {
                throw ECFailure.problem("不支持返回的采样率")
            }
            format=pcm
            engine.connect(player,to:engine.mainMixerNode,format:pcm)
            try engine.start()
            player.volume=0.7
            player.play()
            phase = .playing
            status="正在播放"
        }
        try await drain(to:11)
        guard turn==id,let pcm=format,pcm.sampleRate==Double(rate),
              let b=AVAudioPCMBuffer(pcmFormat:pcm,frameCapacity:AVAudioFrameCount(bytes.count/2)),
              let samples=b.floatChannelData else { throw ECFailure.problem("音频格式异常") }
        b.frameLength=b.frameCapacity
        for i in 0..<Int(b.frameLength) {
            let value=UInt16(bytes[i*2]) | (UInt16(bytes[i*2+1])<<8)
            samples[0][i]=Float(Int16(bitPattern:value))/32768.0
        }
        pending+=1
        player.scheduleBuffer(b,completionCallbackType:.dataPlayedBack) { [weak self] _ in
            Task { @MainActor in
                guard let self,self.turn==id else { return }
                self.pending-=1
            }
        }
    }

    private func drain(to count:Int) async throws {
        let deadline=ContinuousClock.now.advanced(by:.seconds(5))
        while pending>count {
            guard ContinuousClock.now<deadline else { throw ECFailure.problem("音频设备播放超时") }
            try await Task.sleep(nanoseconds:10_000_000)
        }
    }

    func submit(_ api:ECOCloudAPI,asr:String,text:String,tts:String) {
        guard phase == .review,let path else { return }
        let id=turn
        phase = .sending
        status="正在传输与识别"
        job=Task {
            do {
                file=try AVAudioFile(forReading:path,commonFormat:.pcmFormatInt16,interleaved:false)
                let approved=Set([asr,text,tts]).subtracting(["local-test"])
                try await api.voice(asr:asr,text:text,tts:tts,approved:approved,
                    read:{ guard id==self.turn else { throw CancellationError() }; return try self.read() },
                    display:{ if id==self.turn { self.transcript+=$0 } },
                    play:{ try await self.output($0,rate:$1,id:id) })
                try await drain(to:0)
                if id==turn { reset(approved.isEmpty ? "协议测试完成 · 返回测试音" : "本轮语音完成") }
            } catch {
                if id==turn { reset((error as? ECFailure)?.errorDescription ?? "语音中断，请核对网络、证书和模型设置") }
            }
        }
    }

    func reset(_ message:String="已取消") {
        turn=UUID()
        job?.cancel()
        job=nil
        recorder?.stop()
        recorder=nil
        file=nil
        player.stop()
        engine.stop()
        engine.disconnectNodeOutput(player)
        format=nil
        pending=0
        if active { try? AVAudioSession.sharedInstance().setActive(false,options:.notifyOthersOnDeactivation) }
        active=false
        phase = .idle
        status=message
        if let path,FileManager.default.fileExists(atPath:path.path) {
            do { try FileManager.default.removeItem(at:path) }
            catch { status="临时录音清理失败，请检查应用存储" }
        }
        path=nil
    }
}

struct ECCloudVoiceView: View {
    let api:ECOCloudAPI
    let models:[ECModel]
    @StateObject private var audio=ECVoiceTurn()
    @State private var asr="local-test"
    @State private var text="local-test"
    @State private var tts="local-test"
    @State private var consent=false
    @Environment(\.scenePhase) private var scene
    @Environment(\.dismiss) private var dismiss

    private func choice(_ name:String,_ capability:String,_ selection:Binding<String>) -> some View {
        Picker(name,selection:selection) {
            ForEach(models.filter{$0.capabilities.contains(capability)}) { m in
                Text(m.id + (m.mode=="test" ? " · 测试":" · 外部")).tag(m.id)
            }
        }.pickerStyle(.menu)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("本轮模型") {
                    choice("语音识别","audio_input",$asr)
                    choice("回答","text",$text)
                    choice("语音合成","audio_output",$tts)
                    Text("local-test 仅测试协议，无法识别实际语音。").font(.footnote)
                }.disabled(audio.phase != .idle)
                Section {
                    Text(audio.status)
                    switch audio.phase {
                    case .idle: Button("开始录音") { audio.begin() }
                    case .recording: Button("停止录音") { audio.finish() }
                    case .review: Button("发送这段录音") { consent=true }
                    default: ProgressView()
                    }
                    if audio.phase != .idle { Button("取消并清除录音",role:.destructive) { audio.reset() } }
                }
                if !audio.transcript.isEmpty { Section("本次对话") { Text(audio.transcript).textSelection(.enabled) } }
            }
            .navigationTitle("半双工语音")
            .toolbar { Button("关闭") { audio.reset(); dismiss() } }
            .confirmationDialog("识别 \(asr) · 回答 \(text) · 合成 \(tts)\n选择外部模型会发送本轮音频或文字，并可能计费。",isPresented:$consent,titleVisibility:.visible) {
                Button("确认发送") { audio.submit(api,asr:asr,text:text,tts:tts) }
            }
            .onChange(of:scene) { _,phase in
                if phase == .background || (phase != .active && audio.phase == .recording) { audio.reset() }
            }
            .onDisappear { audio.reset() }
        }
    }
}
