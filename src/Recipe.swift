import SwiftUI
import AppKit
import UniformTypeIdentifiers

// Voice and studio follow the channel. Each copy template owns a separate duration and outline.
struct RecipeSettings: Codable, Equatable {
    var world = "apple_white_lab"
    var aspect:String?
    var tts = "local"
    var voice = "Tingting"
    var elevenVoice = ""
    var rate = 210
    var presenter = ""
    var engine = "local"
    var service:String?
    var model = ""
    var motionEngine = ""
    var motionModel = ""
    var videoModel = ""
    var imageModel = ""
}

private struct RecipeCopy: Codable, Equatable {
    var referenceSeconds: Int
    var outline: String
}

private struct RecipeFile: Codable {
    var channel = "科技口播"
    var settings = RecipeSettings()
    var active = "tech"
    var copies: [String:RecipeCopy] = [:]
}

final class RecipeStore: ObservableObject {
    static let masters: [(id:String, name:String, seconds:Int, guide:String)] = [
        ("tech","科技深度",300,"用反常识细节开场，讲清原理、隐藏成本与反例，最后给出可验证的判断。"),
        ("business","商业博弈",240,"从一笔账切入，拆解成本、受益人和风险。用实际选择解释数字。"),
        ("product","产品实测",180,"先给选型建议，再交代测试条件、数据差异和不适合的人群。"),
        ("research","深度实证",420,"以一个疑问开场，对照原始记录，分清事实、推测和仍有争议之处。"),
        ("brief","短篇快讲",60,"前三秒抛出疑问，一句只讲一件事。用一个对比支撑结论。")
    ]
    static let engines = ["local","api","codex","agy","claude","gemini","opencode","mcode"]
    static let worlds = ["apple_white_lab","editorial_paper","cinema_set","dark_cinema"]

    private let location: URL
    private var saved = RecipeFile()
    private(set) var protectedFile = false

    @Published private(set) var persisted = false
    @Published var channel = "科技口播"
    @Published var draft = RecipeSettings()
    @Published var seconds = "300"
    @Published var outline = ""
    @Published private(set) var selected = "tech"
    @Published private(set) var pending: String?
    @Published private(set) var warning = ""

    init(root: URL) {
        location = root.appendingPathComponent("ChannelRecipes.json")
        if FileManager.default.fileExists(atPath:location.path) {
            do {
                guard WorkspacePath.resolved(location).path==location.path else{throw CocoaError(.fileReadNoPermission)}
                let file = try JSONDecoder().decode(RecipeFile.self,from:Data(contentsOf:location))
                guard Self.masters.contains(where:{$0.id == file.active}),
                      Self.worlds.contains(file.settings.world) else {throw CocoaError(.fileReadCorruptFile)}
                saved = file
                persisted = true
            } catch {
                protectedFile = true
                warning = "无法读取原配方，已保留文件。请检查工作区。"
            }
        }
        loadSelection()
    }

    private var previous: RecipeCopy {
        let m = Self.masters.first{$0.id == saved.active} ?? Self.masters[0]
        return saved.copies[m.id] ?? RecipeCopy(referenceSeconds:m.seconds,outline:m.guide)
    }

    private func loadSelection() {
        selected = saved.active
        channel = saved.channel
        draft = saved.settings
        seconds = String(previous.referenceSeconds)
        outline = previous.outline
    }

    var dirty: Bool {
        channel != saved.channel || draft != saved.settings ||
        seconds != String(previous.referenceSeconds) || outline != previous.outline
    }

    var validation: String? {
        if protectedFile {return "无法读取原配方，已保留文件。请检查工作区。"}
        if channel.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty {return "请输入频道名称。"}
        guard let value = Int(seconds), (4...7200).contains(value) else {return "参考时长需为 4 至 7200 的整数秒。"}
        if outline.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || outline.count > 1000 {return "请填写 1 至 1000 字的文案结构。"}
        if draft.engine=="api" || draft.motionEngine=="api" {
            if draft.service==nil || Direct.address(draft.service)==nil{return "请在设置中选择可用服务。"}
            if draft.engine=="api" && draft.model.clean.isEmpty{return "请填写写稿模型 ID。"}
            if draft.motionEngine=="api" && draft.motionModel.clean.isEmpty{return "请填写动效模型 ID。"}
        }
        if !["16:9","9:16"].contains(draft.aspect ?? "16:9"){return "请选择横屏或竖屏。"}
        if draft.tts == "eleven" && draft.elevenVoice.range(of:"^[A-Za-z0-9_-]{1,128}$",options:.regularExpression) == nil {
            return "请填写 ElevenLabs 声线 ID。"
        }
        return nil
    }

    var recipe: [String:Any] {
        let voice = draft.tts == "eleven" ? draft.elevenVoice : draft.voice
        let fields: [String:Any] = [
            "channel":channel, "aspect":draft.aspect ?? "16:9", "world":draft.world, "voice":voice, "tts":draft.tts, "rate":draft.rate,
            "apiBase":Direct.address(draft.service) ?? "", "presenter":draft.presenter, "engine":draft.engine, "model":draft.model,
            "motionEngine":draft.motionEngine, "motionModel":draft.motionModel,
            "videoModel":draft.videoModel, "imageModel":draft.imageModel,
            "style":"频道「\(channel)」。\(outline)", "seconds":Int(seconds) ?? previous.referenceSeconds
        ]
        return fields
    }

    // Saving the edits and selecting a new template use the same atomic write.
    // An invalid duration, full disk or read-only directory keeps the draft visible.
    @discardableResult private func commit(next:String, includeEdits:Bool) -> Bool {
        if protectedFile {return false}
        var file = saved
        if includeEdits {
            if validation != nil {warning = ""; return false}
            guard let value = Int(seconds) else {return false}
            file.settings = draft
            file.channel = channel.trimmingCharacters(in:.whitespacesAndNewlines)
            file.copies[selected] = RecipeCopy(referenceSeconds:value,outline:outline)
        }
        file.active = next
        do {
            try FileManager.default.createDirectory(at:location.deletingLastPathComponent(),withIntermediateDirectories:true)
            try JSONEncoder().encode(file).write(to:location,options:.atomic)
        } catch {
            warning = "配方没有写入。请检查可用空间与目录权限。"
            return false
        }
        saved = file
        persisted = true
        loadSelection()
        warning = ""
        return true
    }

    @discardableResult func save() -> Bool {commit(next:selected, includeEdits:true)}

    func requestSwitch(_ id:String) {
        guard id != selected, Self.masters.contains(where:{$0.id == id}) else {return}
        if dirty {pending = id}
        else {commit(next:id,includeEdits:false)}
    }

    func resolveSwitch(saveEdits:Bool) {
        guard let target = pending else {return}
        pending = nil
        commit(next:target,includeEdits:saveEdits)
    }
    func cancelSwitch() {pending = nil}

    func choosePresenter() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.jpeg]
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.prompt = "使用这张照片"
        if panel.runModal() == .OK, let file = panel.url {draft.presenter = file.path}
    }
}

private let recipeIndigo = Color(red:74.0/255,green:85.0/255,blue:215.0/255)
private let recipeInk = Color(red:0.10,green:0.13,blue:0.21)
private let recipePaper = Color(red:0.955,green:0.961,blue:0.978)
private let recipeMuted = Color(red:0.36,green:0.40,blue:0.48)

private struct RecipeInput: ViewModifier {
    func body(content:Content) -> some View {
        content.textFieldStyle(.plain).font(.system(size:13)).padding(.horizontal,10)
            .frame(minHeight:32).background(recipePaper,in:RoundedRectangle(cornerRadius:8))
    }
}

struct RecipePanel: View {
    @ObservedObject var store: RecipeStore
    var onVoiceChange:()->Void = {}

    private let names = ["苹果白棚","编辑纸本","电影片场","深蓝影院"]
    private let bases: [UInt32] = [0xeef2f7,0xf4ede0,0x24292e,0x06111c]
    private let inks: [UInt32] = [0x1a66e0,0xb85328,0xf0a64b,0x8ad8f8]

    private func color(_ rgb:UInt32) -> Color {
        Color(red:Double(rgb >> 16)/255,green:Double((rgb >> 8)&255)/255,blue:Double(rgb&255)/255)
    }
    private func section(_ title:String, _ icon:String) -> some View {
        HStack(spacing:7) {
            Image(systemName:icon).foregroundStyle(recipeIndigo)
            Text(title).font(.system(size:13,weight:.semibold))
        }
    }
    private var scenes: some View {
        HStack(spacing:9) {
            ForEach(0..<4,id:\.self) { i in
                let selected = store.draft.world == RecipeStore.worlds[i]
                Button {
                    store.draft.world = RecipeStore.worlds[i]
                } label: {
                    VStack(spacing:5) {
                        ZStack {
                            RoundedRectangle(cornerRadius:9).fill(color(bases[i]))
                            HStack(alignment:.bottom,spacing:4) {
                                Circle().fill(color(inks[i])).frame(width:20,height:20)
                                RoundedRectangle(cornerRadius:3).fill(color(inks[i]).opacity(0.46))
                                    .frame(width:11,height:29)
                                RoundedRectangle(cornerRadius:3).fill(color(inks[i]).opacity(0.24))
                                    .frame(width:9,height:13)
                            }
                            if selected {
                                Image(systemName:"checkmark.circle.fill")
                                    .symbolRenderingMode(.palette).foregroundStyle(.white,recipeIndigo)
                                    .frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topTrailing).padding(4)
                            }
                        }.frame(height:49)
                         .overlay(RoundedRectangle(cornerRadius:9).stroke(selected ? recipeIndigo : Color.black.opacity(0.06),lineWidth:selected ? 2:1))
                        Text(names[i]).font(.system(size:11,weight:selected ? .semibold:.regular))
                            .foregroundStyle(selected ? recipeIndigo:recipeMuted)
                    }
                }.buttonStyle(.plain).accessibilityLabel(names[i]).accessibilityValue(selected ? "已选中":"")
            }
        }
    }
    private var copy: some View {
        VStack(alignment:.leading,spacing:9) {
            section("文案结构","text.alignleft")
            HStack(spacing:9) {
                Picker("切换母版",selection:Binding(get:{store.selected},set:{store.requestSwitch($0)})) {
                    ForEach(RecipeStore.masters,id:\.id) { master in Text(master.name).tag(master.id) }
                }.labelsHidden().accessibilityLabel("切换母版")
                Spacer()
                Text("参考时长").font(.caption).foregroundStyle(recipeMuted)
                TextField("秒数",text:$store.seconds).modifier(RecipeInput()).frame(width:65)
                    .multilineTextAlignment(.center).accessibilityLabel("参考时长")
                Text("秒").font(.caption).foregroundStyle(recipeMuted)
            }
            TextField("说明开场、论证和收尾",text:$store.outline,axis:.vertical)
                .lineLimit(2...5).padding(.vertical,5).modifier(RecipeInput()).accessibilityLabel("文案结构")
        }
    }
    private var voice: some View {
        VStack(alignment:.leading,spacing:8) {
            section("音色与主持人","waveform")
            HStack(spacing:8) {
                Picker("语音来源",selection:$store.draft.tts) {
                    Text("系统语音").tag("local")
                    Text("ElevenLabs").tag("eleven")
                }.labelsHidden().frame(width:128).accessibilityLabel("语音来源")
                if store.draft.tts == "local" {
                    Picker("音色",selection:$store.draft.voice) {
                        if !["Tingting","Meijia","Sinji","Samantha"].contains(store.draft.voice){
                            Text(store.draft.voice).tag(store.draft.voice)
                        }
                        Text("婷婷 · 普通话").tag("Tingting")
                        Text("美佳 · 台湾").tag("Meijia")
                        Text("善怡 · 粤语").tag("Sinji")
                        Text("Samantha · 英语").tag("Samantha")
                    }.labelsHidden().accessibilityLabel("音色")
                    Stepper("\(store.draft.rate)",value:$store.draft.rate,in:80...360,step:5)
                        .monospacedDigit().fixedSize().help("系统朗读语速")
                } else {
                    TextField("声线 ID",text:$store.draft.elevenVoice).modifier(RecipeInput())
                }
            }
            HStack {
                Button {store.choosePresenter()} label: {
                    Label(store.draft.presenter.isEmpty ? "选择主持人照片":"更换照片",systemImage:"person.crop.square")
                }.buttonStyle(.plain).foregroundStyle(recipeIndigo)
                if store.draft.presenter.isEmpty {
                    Text("可选，数字人使用云端服务").foregroundStyle(recipeMuted).font(.caption)
                } else {
                    Text(URL(fileURLWithPath:store.draft.presenter).lastPathComponent)
                        .lineLimit(1).truncationMode(.middle).font(.caption)
                    Button {store.draft.presenter = ""} label:{Image(systemName:"xmark.circle.fill")}
                        .buttonStyle(.plain).accessibilityLabel("移除主持人照片")
                }
            }
        }
    }

    private func engine(_ label:String, _ id:Binding<String>, _ model:Binding<String>, motion:Bool) -> some View {
        HStack(spacing:8) {
            Text(label).font(.caption).foregroundStyle(recipeMuted)
            Picker(label,selection:id) {
                if motion {Text("跟随写稿").tag("")}
                Text(motion ? "本地模板":"直接用原稿").tag("local")
                Text("API 直连").tag("api")
                Text("Codex").tag("codex")
                Text("Antigravity").tag("agy")
                Text("Claude").tag("claude")
                Text("Gemini").tag("gemini")
                Text("OpenCode").tag("opencode")
                Text("MiniMax").tag("mcode")
            }.labelsHidden().frame(width:134).accessibilityLabel(label+"引擎")
            if id.wrappedValue == "local" || id.wrappedValue.isEmpty {
                Text(id.wrappedValue.isEmpty ? "使用同一模型" : (motion ? "本机渲染":"按原文分镜朗读"))
                    .font(.caption).foregroundStyle(recipeMuted)
                Spacer()
            } else {
                TextField(id.wrappedValue=="api" ? "模型 ID · 在设置中存密钥":"模型 ID，留空跟随默认",text:model).modifier(RecipeInput()).accessibilityLabel(label+"模型")
            }
        }
    }

    private var header: some View {
        let ready = store.dirty || !store.persisted
        return HStack(spacing:9) {
            TextField("频道名称",text:$store.channel).modifier(RecipeInput())
            Button {store.save()} label: {
                Label(ready ? "保存配方":"已保存",systemImage:ready ? "square.and.arrow.down":"checkmark")
                    .font(.system(size:12,weight:.medium)).padding(.horizontal,13).frame(height:32)
                    .foregroundStyle(ready ? .white:recipeIndigo)
                    .background(ready ? recipeIndigo:recipeIndigo.opacity(0.09),in:RoundedRectangle(cornerRadius:8))
            }.buttonStyle(.plain).disabled(!ready || store.validation != nil)
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:10) {
            header
            if let text = store.validation ?? (store.warning.isEmpty ? nil : store.warning) {
                Text(text).font(.caption).foregroundStyle(.red)
            }
            ScrollView {
                VStack(alignment:.leading,spacing:15) {
                    VStack(alignment:.leading,spacing:8) {
                        section("视觉空间","cube")
                        scenes
                        Picker("画幅",selection:Binding(get:{store.draft.aspect ?? "16:9"},set:{store.draft.aspect=$0})){
                            Text("横屏 16:9").tag("16:9")
                            Text("竖屏 9:16").tag("9:16")
                        }.pickerStyle(.segmented).accessibilityLabel("成片画幅")
                    }
                    copy
                    voice
                    VStack(alignment:.leading,spacing:7) {
                        section("创作模型","sparkles")
                        engine("写稿",$store.draft.engine,$store.draft.model,motion:false)
                        engine("动效",$store.draft.motionEngine,$store.draft.motionModel,motion:true)
                        HStack {
                            TextField("视频模型 · 可选",text:$store.draft.videoModel).modifier(RecipeInput())
                            TextField("首帧模型 · 可选",text:$store.draft.imageModel).modifier(RecipeInput())
                        }
                    }
                }.padding(.vertical,4).padding(.trailing,4)
            }
        }
        .font(.system(size:13)).foregroundStyle(recipeInk).tint(recipeIndigo)
        .padding(18).background(.white,in:RoundedRectangle(cornerRadius:16))
        .environment(\.colorScheme,.light)
        .onChange(of:store.draft.voice){onVoiceChange()}
        .onChange(of:store.draft.tts){onVoiceChange()}
        .alert("保存当前母版的修改？",isPresented:Binding(
            get:{store.pending != nil},set:{_ in})) {
            Button("保存并切换"){store.resolveSwitch(saveEdits:true)}
            Button("放弃修改并切换",role:.destructive){store.resolveSwitch(saveEdits:false)}
            Button("继续编辑",role:.cancel){store.cancelSwitch()}
        } message: {
            Text("还有未保存的配方或参考时长。切换后将载入所选母版。")
        }
    }
}
