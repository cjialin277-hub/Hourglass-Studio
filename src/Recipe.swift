import SwiftUI
import AppKit
import UniformTypeIdentifiers

// Voice and studio follow the channel. Each copy template owns a separate duration and outline.
struct RecipeSettings: Codable, Equatable {
    var world = "apple_white_lab"
    var styleId:String?
    var feedbackMode:String?
    var topicOrder:String?
    var autoTarget:Int?
    var autoPullMonitor:Bool?
    var cruiseMode:Int?
    var aspect:String?
    var tts = "local"
    var voice = "Tingting"
    var elevenVoice = ""
    var elevenModel:String?
    var customApiBase:String?
    var rate = 210
    var presenter = ""
    var avatarModel:String?
    var engine = "local"
    var service:String?
    var model = ""
    var motionEngine = ""
    var motionModel = ""
    var videoModel = ""
    var imageModel = ""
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
    private var saved = ProfileBook()
    private(set) var protectedFile = false
    private var unlocked = false
    private var channelSwitch = false

    @Published private(set) var importingPresenter=false
    @Published private(set) var persisted = false
    var settingsFocus="direct"
    @Published var channel = "科技口播"
    @Published var draft = RecipeSettings()
    @Published private(set) var customTheme:JSON?
    @Published var seconds = "300"
    @Published var template = CopyTemplate()
    @Published private(set) var selected = "tech"
    @Published private(set) var pending: String?
    @Published private(set) var warning = ""
    @Published private(set) var importStatus = ""

    var channelId:String {saved.activeChannelId}
    var channels:[ChannelProfile] {saved.channels}
    var templates:[CopyTemplate] {profile.templates}
    var outline:String {
        get {template.outline}
        set {template.outline=newValue}
    }
    var root:URL {location.deletingLastPathComponent()}
    private var legacyURL:URL {root.appendingPathComponent("OrynArchive-132/ChannelRecipes-132.json")}
    var canImport:Bool { FileManager.default.fileExists(atPath:legacyURL.path) }
    private var profileIndex:Int {channels.firstIndex{$0.id==channelId}!}
    private var profile:ChannelProfile {channels[profileIndex]}
    private var previous:CopyTemplate {templates.first{$0.id==profile.activeTemplateId}!}

    init(root: URL) {
        location = root.appendingPathComponent("ChannelRecipes.json")
        if FileManager.default.fileExists(atPath:location.path) {
            do {
                saved = try ProfileBook.load(location)
                persisted = true
            } catch {
                protectedFile = true
                warning = "无法读取原配方，已保留文件。请检查工作区。"
            }
        }
        loadSelection()
    }
    private func loadSelection() {
        unlocked=false
        selected = profile.activeTemplateId
        channel = profile.name
        draft = profile.settings
        customTheme = readStyle(styleId)
        seconds = String(previous.referenceSeconds)
        template = previous
    }
    var styleId:String {
        guard let id=draft.styleId,!id.hasPrefix("builtin:") else{return "builtin:"+draft.world}
        return id
    }
    // Only the selected visual settings travel with a job. Reference media and
    // thumbnails live exclusively in the workspace's local Styles directory.
    func readStyle(_ id:String) -> JSON? {
        guard id.range(of:"^style_[a-zA-Z0-9_-]{1,80}\\z",options:.regularExpression) != nil else{return nil}
        let file=root.appendingPathComponent("Styles/"+id+".json")
        guard WorkspacePath.resolved(file).path==file.path,
              let size=try? file.resourceValues(forKeys:[.fileSizeKey]).fileSize,size<=512*1024,
              let data=try? ProfileBook.read(file),let raw=try? JSONSerialization.jsonObject(with:data) as? JSON,
              raw["id"] as? String==id,Self.worlds.contains(raw["baseWorld"] as? String ?? ""),
              let palette=raw["palette"] as? [String:String],
              ["base","ink","surfaceDark","accent","aux","warn","mint"].allSatisfy({
                  palette[$0]?.range(of:"^#[A-Fa-f0-9]{6}\\z",options:.regularExpression) != nil
              }) else{return nil}
        let keys=["id","name","baseWorld","palette","motion","typography","videoPromptPrefix","codeSceneHint","metrics","schemaVersion","revision","layout","pacing","director","exemplars","analysisMeta"]
        return raw.filter{keys.contains($0.key)}
    }
    func refreshStyle(_ id:String) {
        guard styleId==id else{return}
        customTheme=readStyle(id)
    }
    func useBuiltin(_ world:String) {
        guard Self.worlds.contains(world) else{return}
        draft.world=world
        draft.styleId="builtin:"+world
        customTheme=nil
    }
    // The worker already wrote an immutable style. A partial recipe stays
    // editable and cannot accidentally replace the channel's saved settings.
    @discardableResult func applyStyle(_ id:String)->Bool {
        guard !protectedFile else{return false}
        guard let theme=readStyle(id),let world=theme["baseWorld"] as? String else{
            warning="画风文件无法读取，请重新保存。"
            return false
        }
        draft.world=world
        draft.styleId=id
        customTheme=theme
        return save()
    }
    var dirty: Bool {
        channel != profile.name || draft != profile.settings ||
        seconds != String(previous.referenceSeconds) || template != previous
    }
    private var currentTemplate:CopyTemplate {
        var item=template
        item.referenceSeconds=Int(seconds) ?? previous.referenceSeconds
        return item
    }
    var templateProblem:String? {
        let item=currentTemplate
        if previous.locked && !unlocked && item != previous {return "请先解锁模板再修改。"}
        if item.id != selected || item.origin != previous.origin {return "模板标识异常，无法保存。"}
        guard let n=Int(seconds), (4...7200).contains(n) else{return "参考时长需为 4 至 7200 的整数秒。"}
        return item.problem
    }

    var validation: String? {
        if importingPresenter{return "主持人照片正在处理，请稍候。"}
        if protectedFile {return "无法读取原配方，已保留文件。请检查工作区。"}
        if channel.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty {return "请输入频道名称。"}
        if let issue=templateProblem{return issue}
        if !styleId.hasPrefix("builtin:") && customTheme?["id"] as? String != styleId {
            return "原画风文件缺失或损坏。请重新选择画风。"
        }
        if draft.engine=="api" || draft.motionEngine=="api" {
            if draft.service==nil || Direct.address(draft.service,custom:draft.customApiBase)==nil{
                return draft.service=="Custom" ? "请在设置中检查自定义 HTTPS 服务地址。":"请在设置中选择可用服务。"
            }
            if draft.engine=="api" && draft.model.clean.isEmpty{return "请填写写稿模型 ID。"}
            if draft.motionEngine=="api" && draft.motionModel.clean.isEmpty{return "请填写动效模型 ID。"}
        }
        if !["16:9","9:16"].contains(draft.aspect ?? "16:9"){return "请选择横屏或竖屏。"}
        if let model=draft.avatarModel,!model.isEmpty,!Presenter.validModel(model){return "请填写有效的数字人模型 ID。"}
        if draft.tts == "eleven" && draft.elevenVoice.range(of:"^[A-Za-z0-9_-]{1,128}\\z",options:.regularExpression) == nil {
            return "请填写 ElevenLabs 声线 ID。"
        }
        if draft.tts=="eleven",let model=draft.elevenModel,!model.isEmpty,
           model.range(of:"^[A-Za-z0-9_.-]{1,80}\\z",options:.regularExpression)==nil{
            return "请填写有效的配音模型 ID。"
        }
        return nil
    }

    var recipe: [String:Any] {
        let voice = draft.tts == "eleven" ? draft.elevenVoice : draft.voice
        var fields: [String:Any] = [
            "avatarModel":draft.avatarModel.flatMap{$0.isEmpty ? nil:$0} ?? Presenter.defaultModel,
            "voiceModel":draft.elevenModel.flatMap{$0.isEmpty ? nil:$0} ?? Direct.defaultElevenModel,
            "styleId":styleId,
            "feedbackMode":draft.feedbackMode ?? "auto","topicOrder":draft.topicOrder ?? "feedback_first",
            "channelId":channelId, "copyId":selected, "copyTemplate":currentTemplate.snapshot,
            "channel":channel, "aspect":draft.aspect ?? "16:9", "world":draft.world, "voice":voice, "tts":draft.tts, "rate":draft.rate,
            "apiBase":Direct.address(draft.service,custom:draft.customApiBase) ?? "", "presenter":draft.presenter, "engine":draft.engine, "model":draft.model,
            "motionEngine":draft.motionEngine, "motionModel":draft.motionModel,
            "videoModel":draft.videoModel, "imageModel":draft.imageModel,
            "style":"频道「\(channel)」。\(outline)", "seconds":Int(seconds) ?? previous.referenceSeconds
        ]
        if let theme=customTheme,theme["id"] as? String==styleId {
            fields["customTheme"]=theme
            fields["world"]=theme["baseWorld"]
        }
        return fields
    }

    // Every mutation commits the entire book once. A failed write leaves the
    // current draft, selected channel and template untouched.
    @discardableResult private func commit(includeEdits:Bool=true,_ change:(inout ProfileBook)->Void) -> Bool {
        guard !protectedFile else{return false}
        var book=saved
        if includeEdits {
            guard validation==nil,let i=templates.firstIndex(where:{$0.id==selected}) else{return false}
            book.channels[profileIndex].name=channel.clean
            book.channels[profileIndex].settings=draft
            book.channels[profileIndex].settings.styleId=styleId
            book.channels[profileIndex].templates[i]=currentTemplate
        }
        change(&book)
        let changed=channelId != book.activeChannelId
        guard write(book) else{return false}
        loadSelection()
        if changed {NotificationCenter.default.post(name:Notification.Name("OrynChannelChanged"),object:self)}
        return true
    }
    private func write(_ book:ProfileBook)->Bool {
        guard !protectedFile else{return false}
        do {
            guard book.valid, WorkspacePath.resolved(location).path==location.path else{throw CocoaError(.fileWriteNoPermission)}
            try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
            try JSONEncoder().encode(book).write(to:location,options:.atomic)
        } catch {
            warning = "配方没有写入。请检查可用空间与目录权限。"
            return false
        }
        saved=book
        persisted=true
        warning=""
        return true
    }

    // The strategy bar commits only its three channel settings. Other fields
    // may be incomplete while the user is adjusting a voice or a template.
    func strategy(_ edit:(inout RecipeSettings)->Void) {
        var book=saved
        edit(&book.channels[profileIndex].settings)
        guard write(book) else{return}
        let selected=profile.settings
        draft.autoTarget=selected.autoTarget
        draft.autoPullMonitor=selected.autoPullMonitor
        draft.cruiseMode=selected.cruiseMode
    }

    @discardableResult func save() -> Bool {commit{_ in}}
    func requestSwitch(_ id:String) {
        guard id != selected,templates.contains(where:{$0.id==id}) else{return}
        channelSwitch=false
        if dirty {pending=id}
        else {commit(includeEdits:false){$0.channels[profileIndex].activeTemplateId=id}}
    }
    func requestChannel(_ id:String) {
        guard id != channelId,channels.contains(where:{$0.id==id}) else{return}
        channelSwitch=true
        if dirty {pending=id}
        else {commit(includeEdits:false){$0.activeChannelId=id}}
    }
    func resolveSwitch(saveEdits:Bool) {
        guard let target=pending else{return}
        pending=nil
        commit(includeEdits:saveEdits) {book in
            if channelSwitch {book.activeChannelId=target}
            else {book.channels[profileIndex].activeTemplateId=target}
        }
    }
    func cancelSwitch() {pending=nil}

    private func unique(_ proposal:String,among names:[String])->String {
        let taken=Set(names)
        var name=proposal, n=1
        while taken.contains(name) {n+=1;name=proposal+" "+String(n)}
        return name
    }
    @discardableResult func createChannel(clone:Bool=false)->Bool {
        commit { book in
            var copy=clone ? book.channels[profileIndex]:ChannelProfile()
            copy.id="ch_"+UUID().uuidString
            copy.name=unique(clone ? copy.name+" 副本":"新频道",among:book.channels.map(\.name))
            copy.legacyProject=nil
            book.channels.append(copy)
            book.activeChannelId=copy.id
        }
    }
    @discardableResult func createTemplate(clone:Bool=false)->Bool {
        commit { book in
            var item=clone ? currentTemplate:CopyTemplate()
            item.name=unique(clone ? item.name+" 副本":item.name,among:templates.map(\.name))
            item.origin="custom";item.id="tpl_"+UUID().uuidString;item.locked=false
            book.channels[profileIndex].templates.append(item)
            book.channels[profileIndex].activeTemplateId=item.id
        }
    }
    @discardableResult func deleteTemplate()->Bool {
        guard previous.origin=="custom", !previous.locked, !template.locked else{return false}
        return commit { book in
            book.channels[profileIndex].templates.removeAll{$0.id==selected}
            book.channels[profileIndex].activeTemplateId="tech"
        }
    }
    func toggleLock() {
        if template.locked {unlocked=true;template.locked=false}
        else if templateProblem==nil {template.locked=true}
    }

    @discardableResult func importLegacy()->Bool {
        do {
            let old=try JSONDecoder().decode([String:LegacyProfile].self,from:ProfileBook.read(legacyURL))
            var additions=[ChannelProfile]()
            for key in old.keys.sorted() {
                if channels.contains(where:{$0.legacyProject==key}) {continue}
                var entry=try old[key]!.upgraded()
                if profile.legacyProject==nil && profile.name==entry.name && profile.settings==entry.settings &&
                    profile.templates==entry.templates && profile.activeTemplateId==entry.activeTemplateId {continue}
                entry.id="ch_"+UUID().uuidString
                entry.name=unique(entry.name,among:(channels+additions).map(\.name))
                entry.legacyProject=key
                additions.append(entry)
            }
            if !additions.isEmpty && !commit({$0.channels.append(contentsOf:additions)}) {return false}
            importStatus=additions.isEmpty ? "已核对旧频道，无新增。":"已导入 \(additions.count) 个频道。"
            return true
        } catch {
            importStatus="旧频道目录无法读取，现有配方已保留。"
            return false
        }
    }

    func choosePresenter() {
        let panel = NSOpenPanel()
        guard !protectedFile,!importingPresenter else{return}
        panel.allowedContentTypes = [.jpeg,.png,.webP]
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.prompt = "使用这张照片"
        guard panel.runModal() == .OK,let file=panel.url else{return}
        let owner=channelId,workspace=root
        importingPresenter=true
        DispatchQueue.global(qos:.userInitiated).async { [weak self] in
            let result=Result{try Presenter.persist(file,root:workspace,channel:owner)}
            DispatchQueue.main.async { [weak self] in
                guard let self else{return}
                self.importingPresenter=false
                guard self.channelId==owner else{return}
                switch result{
                case .success(let url):self.draft.presenter=url.path;self.warning=""
                case .failure(let error):self.warning=error.localizedDescription
                }
            }
        }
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

private final class RecipeDialogs:ObservableObject {
    @Published var editingTemplate=false
    @Published var editingStyle=false
    @Published var confirmingDelete=false
}

struct RecipePanel: View {
    @ObservedObject var store: RecipeStore
    var onVoiceChange:()->Void = {}
    var configure:(String)->Void = {_ in}
    var localReady=false
    @ObservedObject private var cloud=ElevenConnection.shared
    private var voiceBadge:String{
        if store.draft.tts=="local" {return localReady ? "系统语音就绪":"检查系统语音"}
        if cloud.linked {return "ElevenLabs MCP 已授权"}
        return Direct.hasElevenCredential() ? "密钥已保存":"未配密钥"
    }
    private func shortcut(_ text:String,_ target:String)->some View {
        Button(text){configure(target)}.buttonStyle(.plain).font(.caption).foregroundStyle(recipeIndigo).fixedSize()
    }

    @StateObject private var dialogs=RecipeDialogs()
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
                let selected = store.styleId == "builtin:"+RecipeStore.worlds[i]
                Button {
                    store.useBuiltin(RecipeStore.worlds[i])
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
            HStack {
                section("文案结构","text.alignleft")
                Spacer()
                TemplateLock(store:store)
                Menu {
                    Button("新建模板"){if store.createTemplate(){dialogs.editingTemplate=true}}
                    Button("克隆为自定义"){if store.createTemplate(clone:true){dialogs.editingTemplate=true}}
                    Divider()
                    Button("删除模板",role:.destructive){dialogs.confirmingDelete=true}
                        .disabled(store.template.origin != "custom" || store.template.locked)
                } label:{Label("模板",systemImage:"plus")}.fixedSize()
            }
            HStack(spacing:9) {
                Picker("切换母版",selection:Binding(get:{store.selected},set:{store.requestSwitch($0)})) {
                    ForEach(store.templates) { master in Text(master.name).tag(master.id) }
                }.labelsHidden().frame(maxWidth:180,alignment:.leading).accessibilityLabel("切换母版")
                Spacer()
                Text("参考时长").font(.caption).foregroundStyle(recipeMuted)
                TextField("秒数",text:$store.seconds).modifier(RecipeInput()).frame(width:65)
                    .multilineTextAlignment(.center).accessibilityLabel("参考时长").disabled(store.template.locked)
                Text("秒").font(.caption).foregroundStyle(recipeMuted)
            }
            TextField("说明开场、论证和收尾",text:$store.outline,axis:.vertical)
                .lineLimit(2...5).padding(.vertical,5).modifier(RecipeInput()).accessibilityLabel("文案结构").disabled(store.template.locked)
            HStack {
                Button {dialogs.editingTemplate=true} label:{Label("编辑段落积木与禁词",systemImage:"square.stack.3d.up")}
                    .buttonStyle(.plain).foregroundStyle(recipeIndigo)
                Spacer()
                Text("\(store.template.blocks.filter(\.enabled).count) 段 · \(store.template.forbiddenWords.count) 个禁词")
                    .font(.caption).foregroundStyle(recipeMuted)
            }
            .sheet(isPresented:$dialogs.editingTemplate){TemplateSheet(store:store)}
            .alert("删除当前自定义模板？",isPresented:$dialogs.confirmingDelete){
                Button("取消",role:.cancel){}
                Button("删除",role:.destructive){store.deleteTemplate()}
            }message:{Text("删除后将切换回科技深度。已有成片不受影响。")}
        }
    }
    private var voice: some View {
        VStack(alignment:.leading,spacing:8) {
            HStack(spacing:6){
                section("音色与主持人","waveform")
                Text(voiceBadge).lineLimit(1).font(.system(size:10.5,weight:.medium))
                    .padding(.vertical,3).padding(.horizontal,6).foregroundStyle(recipeIndigo).background(recipePaper,in:Capsule())
                Spacer(minLength:0)
                shortcut("配置 ElevenLabs…","eleven")
            }.onAppear{if store.draft.tts=="eleven" {cloud.reload()}}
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
                    Text("声线和模型可手动填写").font(.caption).foregroundStyle(recipeMuted)
                }
            }
            if store.draft.tts=="eleven" {
                ElevenSelection(voice:$store.draft.elevenVoice,
                    model:Binding(get:{store.draft.elevenModel ?? ""},set:{store.draft.elevenModel=$0.isEmpty ? nil:$0}))
            }
            HStack {
                if store.importingPresenter {ProgressView().controlSize(.small)}
                else if !store.draft.presenter.isEmpty {PresenterPreview(path:store.draft.presenter)}
                Button {store.choosePresenter()} label: {
                    Label(store.draft.presenter.isEmpty ? "选择主持人照片":"更换照片",systemImage:"person.crop.square")
                }.buttonStyle(.plain).foregroundStyle(recipeIndigo)
                if store.draft.presenter.isEmpty {
                    Text("可选，数字人使用云端服务").foregroundStyle(recipeMuted).font(.caption)
                } else {
                    Text(URL(fileURLWithPath:store.draft.presenter).lastPathComponent)
                        .lineLimit(1).truncationMode(.middle).font(.caption)
                    Button {
                        store.draft.presenter=""
                        if !Presenter.validModel(store.draft.avatarModel ?? "") {store.draft.avatarModel=nil}
                    } label:{Image(systemName:"xmark.circle.fill")}
                        .buttonStyle(.plain).accessibilityLabel("移除主持人照片")
                }
            }.disabled(store.importingPresenter)
            if !store.draft.presenter.isEmpty {
                AvatarSelection(model:Binding(get:{store.draft.avatarModel ?? ""},set:{store.draft.avatarModel=$0.isEmpty ? nil:$0}))
            }
        }
    }

    private func engine(_ label:String, _ id:Binding<String>, _ model:Binding<String>, motion:Bool) -> some View {
        HStack(spacing:8) {
            Text(label).font(.caption).foregroundStyle(recipeMuted).fixedSize()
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
            }.labelsHidden().frame(width:122).accessibilityLabel(label+"引擎")
            if id.wrappedValue == "local" || id.wrappedValue.isEmpty {
                Text(id.wrappedValue.isEmpty ? "使用同一模型" : (motion ? "本机渲染":"按原文分镜朗读"))
                    .font(.caption).foregroundStyle(recipeMuted)
                Spacer()
            } else {
                TextField(id.wrappedValue=="api" ? "模型 ID":"模型 ID · 默认可留空",text:model)
                    .modifier(RecipeInput()).accessibilityLabel(label+" ID")
                TextModelChoices(model:model,engine:id.wrappedValue,service:store.draft.service)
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
            HStack(spacing:8){
                Picker("频道",selection:Binding(get:{store.channelId},set:{store.requestChannel($0)})){
                    ForEach(store.channels){item in Text(item.name).tag(item.id)}
                }
                Menu {
                    Button("新建频道"){store.createChannel()}
                    Button("克隆频道"){store.createChannel(clone:true)}
                    if store.canImport {
                        Divider()
                        Button("从 132 备份导入全部频道"){store.importLegacy()}
                    }
                } label:{Label("频道",systemImage:"plus")}.fixedSize()
            }
            if !store.importStatus.isEmpty {Text(store.importStatus).font(.caption).foregroundStyle(recipeMuted)}
            header
            if let text = store.validation ?? (store.warning.isEmpty ? nil : store.warning) {
                Text(text).font(.caption).foregroundStyle(.red)
            }
            ScrollView {
                VStack(alignment:.leading,spacing:15) {
                    VStack(alignment:.leading,spacing:8) {
                        HStack {
                            section("视觉空间","cube")
                            Spacer()
                            Button { dialogs.editingStyle=true } label:{Label("复刻与创作",systemImage:"plus")}
                                .disabled(store.protectedFile)
                        }.sheet(isPresented:$dialogs.editingStyle){StyleCloneSheet(store:store)}
                        scenes
                        if let theme=store.customTheme {
                            Button {dialogs.editingStyle=true} label:{
                                HStack {
                                    Label(theme["name"] as? String ?? "复刻画风", systemImage:"checkmark.circle.fill")
                                        .lineLimit(1)
                                    Spacer()
                                    StylePaletteStrip(theme:theme)
                                    Image(systemName:"chevron.right")
                                }.padding(8).background(recipeIndigo.opacity(0.08),in:RoundedRectangle(cornerRadius:8))
                            }.buttonStyle(.plain).foregroundStyle(recipeIndigo)
                        }
                        Picker("画幅",selection:Binding(get:{store.draft.aspect ?? "16:9"},set:{store.draft.aspect=$0})){
                            Text("横屏 16:9").tag("16:9")
                            Text("竖屏 9:16").tag("9:16")
                        }.pickerStyle(.segmented).accessibilityLabel("成片画幅")
                    }
                    copy
                    VStack(alignment:.leading,spacing:8){
                        section("数据回流","chart.bar")
                        Picker("模式",selection:Binding(get:{store.draft.feedbackMode ?? "auto"},set:{store.draft.feedbackMode=$0})){
                            Text("关闭").tag("off")
                            Text("仅看板").tag("dashboard")
                            Text("自动反哺").tag("auto")
                        }.pickerStyle(.segmented).labelsHidden().help("自动反哺会把回流数据用于选题和写稿")
                        if (store.draft.feedbackMode ?? "auto")=="auto" {
                            Picker("取题顺序",selection:Binding(get:{store.draft.topicOrder ?? "feedback_first"},set:{store.draft.topicOrder=$0})){
                                Text("回流热度优先").tag("feedback_first")
                                Text("入池顺序").tag("fifo")
                            }.pickerStyle(.menu)
                        }
                    }
                    voice
                    VStack(alignment:.leading,spacing:7) {
                        HStack{
                            section("创作模型","sparkles")
                            Spacer()
                            shortcut("配置密钥与登录…","direct")
                        }
                        engine("写稿模型",$store.draft.engine,$store.draft.model,motion:false)
                        engine("动效模型",$store.draft.motionEngine,$store.draft.motionModel,motion:true)
                        VidMuseSelection(model:$store.draft.videoModel,video:true)
                        VidMuseSelection(model:$store.draft.imageModel,video:false)
                    }
                }.padding(.vertical,4).padding(.trailing,4)
            }
        }
        .font(.system(size:13)).foregroundStyle(recipeInk).tint(recipeIndigo)
        .padding(.vertical,12).padding(.horizontal,8).background(.white,in:RoundedRectangle(cornerRadius:16))
        .environment(\.colorScheme,.light)
        .onChange(of:store.draft.voice){onVoiceChange()}
        .onChange(of:store.draft.tts){if store.draft.tts=="eleven" {cloud.reload()};onVoiceChange()}
        .alert("保存当前配方的修改？",isPresented:Binding(
            get:{store.pending != nil},set:{_ in})) {
            Button("保存并切换"){store.resolveSwitch(saveEdits:true)}
            Button("放弃修改并切换",role:.destructive){store.resolveSwitch(saveEdits:false)}
            Button("继续编辑",role:.cancel){store.cancelSwitch()}
        } message: {
            Text("切换频道或母版前，请选择如何处理当前草稿。")
        }
    }
}
